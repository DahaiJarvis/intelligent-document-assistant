"""
音频转写服务 - 支持音频文件的语音识别转文字

技术方案：
    1. 中文音频优先使用Paraformer（阿里达摩院FunASR）进行本地转写
    2. 非中文音频或Paraformer不可用时，使用Whisper API（OpenAI兼容接口）
    3. 最终回退方案使用SpeechRecognition库

转写引擎优先级：
    - 中文音频：Paraformer > Whisper API > SpeechRecognition
    - 非中文音频：Whisper API > SpeechRecognition

Paraformer优势：
    - 中文识别WER<10%，远超Whisper的中文识别精度
    - 本地推理，无需网络，数据不出域
    - 支持标点恢复和语音端点检测（VAD）
    - 支持说话人分离

转写流程：
    音频文件 -> 格式校验 -> 音频预处理 -> 调用ASR服务 -> 返回文本

使用场景：
    - 会议录音转文字
    - 语音消息转文字
    - 音频文档内容提取
"""

import os
import tempfile
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


class ParaformerTranscriber:
    """
    Paraformer语音识别引擎

    基于阿里达摩院FunASR框架的Paraformer模型，专为中文语音识别优化。

    特性：
    - 中文识别WER<10%
    - 支持流式和非流式识别
    - 支持标点恢复（CT-Transformer）
    - 支持语音端点检测（FSMN-VAD）
    - 支持说话人分离（CAM++）

    安装方式：pip install funasr modelscope torch torchaudio
    """

    _model = None
    _vad_model = None
    _punc_model = None
    _spk_model = None
    _initialized = False

    @classmethod
    def is_available(cls) -> bool:
        """检查Paraformer是否可用"""
        try:
            import funasr
            return True
        except ImportError:
            return False

    @classmethod
    def _ensure_initialized(cls):
        """延迟初始化Paraformer模型"""
        if cls._initialized:
            return

        try:
            from funasr import AutoModel

            cls._model = AutoModel(
                model="paraformer-zh",
                vad_model="fsmn-vad",
                punc_model="ct-punc",
                disable_update=True,
            )

            cls._initialized = True
            logger.info("Paraformer models initialized successfully")
        except Exception as e:
            logger.error("Failed to initialize Paraformer models: %s", str(e))
            raise

    @classmethod
    def transcribe(
        cls,
        file_path: str,
        language: Optional[str] = None,
        enable_speaker_diarization: bool = False,
    ) -> Dict[str, Any]:
        """
        使用Paraformer进行音频转写

        Args:
            file_path: 音频文件路径
            language: 语言代码（Paraformer主要支持zh）
            enable_speaker_diarization: 是否启用说话人分离

        Returns:
            转写结果字典
        """
        try:
            cls._ensure_initialized()

            wav_path = file_path
            temp_wav = None

            if not file_path.lower().endswith(".wav"):
                temp_wav = AudioTranscriptionService._convert_to_wav(file_path)
                if temp_wav:
                    wav_path = temp_wav
                else:
                    return {
                        "success": False,
                        "error": "音频格式转换失败，Paraformer需要WAV格式",
                        "text": "",
                    }

            try:
                result = cls._model.generate(
                    input=wav_path,
                    batch_size_s=300,
                )

                text_parts = []
                segments = []

                if result and len(result) > 0:
                    for res in result:
                        if isinstance(res, dict) and "text" in res:
                            text_parts.append(res["text"])
                            timestamp = res.get("timestamp", [])
                            if timestamp:
                                for ts in timestamp:
                                    segments.append({
                                        "start": ts[0] / 1000.0 if len(ts) > 0 else 0,
                                        "end": ts[1] / 1000.0 if len(ts) > 1 else 0,
                                        "text": ts[2] if len(ts) > 2 else "",
                                    })
                        elif isinstance(res, str):
                            text_parts.append(res)

                full_text = "".join(text_parts)

                if enable_speaker_diarization:
                    spk_result = cls._diarize(wav_path)
                    if spk_result.get("success"):
                        return {
                            "success": True,
                            "text": full_text,
                            "language": "zh",
                            "duration": 0,
                            "segments": segments,
                            "speakers": spk_result.get("speakers", []),
                            "model": "paraformer-zh",
                        }

                return {
                    "success": True,
                    "text": full_text,
                    "language": "zh",
                    "duration": 0,
                    "segments": segments,
                    "model": "paraformer-zh",
                }

            finally:
                if temp_wav and os.path.exists(temp_wav):
                    os.unlink(temp_wav)

        except Exception as e:
            logger.error("Paraformer transcription failed: %s", str(e))
            return {
                "success": False,
                "error": f"Paraformer转写失败: {str(e)}",
                "text": "",
            }

    @classmethod
    def _diarize(cls, wav_path: str) -> Dict[str, Any]:
        """
        说话人分离

        使用CAM++模型识别不同说话人。
        """
        try:
            from funasr import AutoModel

            if cls._spk_model is None:
                cls._spk_model = AutoModel(model="cam++")

            result = cls._spk_model.generate(input=wav_path)

            speakers = []
            if result:
                for res in result:
                    if isinstance(res, dict):
                        speakers.append({
                            "speaker": res.get("spk", "unknown"),
                            "start": res.get("start", 0),
                            "end": res.get("end", 0),
                        })

            return {"success": True, "speakers": speakers}

        except Exception as e:
            logger.warning("Speaker diarization failed: %s", str(e))
            return {"success": False, "speakers": []}


class AudioTranscriptionService(SingletonService):
    """
    音频转写服务

    支持的音频格式及限制：
    - mp3/wav/m4a/flac/ogg/webm
    - 最大文件大小：25MB
    - 最大音频时长：60分钟

    转写引擎优先级：
    - 中文音频：Paraformer > Whisper API > SpeechRecognition
    - 非中文音频：Whisper API > SpeechRecognition
    """

    SUPPORTED_FORMATS = frozenset({"mp3", "wav", "m4a", "flac", "ogg", "webm"})
    MAX_FILE_SIZE = 25 * 1024 * 1024
    MAX_DURATION_SECONDS = 3600

    CHINESE_LANGUAGE_CODES = frozenset({"zh", "zh-CN", "zh-TW", "zh-HK", "chinese", "cmn"})

    def initialize(self):
        self._whisper_model = os.environ.get("WHISPER_MODEL", "whisper-1")
        self._prefer_paraformer = os.environ.get("PREFER_PARAFORMER", "true").lower() == "true"
        logger.info(
            "AudioTranscriptionService initialized with model: %s, prefer_paraformer: %s",
            self._whisper_model,
            self._prefer_paraformer,
        )

    def transcribe(
        self,
        file_path: str,
        language: Optional[str] = None,
        prompt: Optional[str] = None,
        enable_speaker_diarization: bool = False,
    ) -> Dict[str, Any]:
        """
        转写音频文件为文本

        Args:
            file_path: 音频文件路径
            language: 语言代码（zh/en/ja等），None自动检测
            prompt: 提示词，帮助模型识别专业术语
            enable_speaker_diarization: 是否启用说话人分离

        Returns:
            {
                "success": True/False,
                "text": "转写文本",
                "language": "检测到的语言",
                "duration": 音频时长(秒),
                "segments": [{"start": 0.0, "end": 2.5, "text": "..."}],
                "speakers": [{"speaker": "spk1", "start": 0.0, "end": 5.0}],
                "model": "使用的模型名称",
            }
        """
        if not os.path.exists(file_path):
            return {"success": False, "error": "文件不存在", "text": ""}

        file_ext = os.path.splitext(file_path)[1].lower().lstrip(".")
        if file_ext not in self.SUPPORTED_FORMATS:
            return {
                "success": False,
                "error": f"不支持的音频格式: {file_ext}，支持: {', '.join(self.SUPPORTED_FORMATS)}",
                "text": "",
            }

        file_size = os.path.getsize(file_path)
        if file_size > self.MAX_FILE_SIZE:
            return {
                "success": False,
                "error": f"文件大小超过限制（最大{self.MAX_FILE_SIZE // 1024 // 1024}MB）",
                "text": "",
            }

        is_chinese = language is None or language in self.CHINESE_LANGUAGE_CODES

        if is_chinese and self._prefer_paraformer and ParaformerTranscriber.is_available():
            try:
                result = ParaformerTranscriber.transcribe(
                    file_path, language=language,
                    enable_speaker_diarization=enable_speaker_diarization,
                )
                if result.get("success"):
                    return result
                logger.warning(
                    "Paraformer transcription failed, falling back to Whisper API: %s",
                    result.get("error", ""),
                )
            except Exception as e:
                logger.warning("Paraformer transcription exception: %s, falling back", str(e))

        try:
            result = self._transcribe_with_whisper_api(file_path, language, prompt)
            if result.get("success"):
                return result
        except Exception as e:
            logger.warning("Whisper API transcription failed: %s, trying local fallback", str(e))

        try:
            result = self._transcribe_with_speech_recognition(file_path, language)
            return result
        except Exception as e:
            logger.error("All transcription methods failed: %s", str(e))
            return {
                "success": False,
                "error": f"音频转写失败: {str(e)}",
                "text": "",
            }

    def _transcribe_with_whisper_api(
        self,
        file_path: str,
        language: Optional[str] = None,
        prompt: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        使用Whisper API进行音频转写

        通过OpenAI兼容接口调用Whisper模型，支持DashScope等国内API。
        """
        import openai

        api_key = os.environ.get("OPENAI_API_KEY", "")
        api_base = os.environ.get("OPENAI_API_BASE", "https://api.openai.com/v1")

        if not api_key:
            raise RuntimeError("OpenAI API key not configured for Whisper")

        client = openai.OpenAI(api_key=api_key, base_url=api_base)

        with open(file_path, "rb") as audio_file:
            kwargs = {
                "model": self._whisper_model,
                "file": audio_file,
                "response_format": "verbose_json",
            }
            if language:
                kwargs["language"] = language
            if prompt:
                kwargs["prompt"] = prompt

            response = client.audio.transcriptions.create(**kwargs)

        segments = []
        if hasattr(response, "segments") and response.segments:
            for seg in response.segments:
                segments.append({
                    "start": seg.get("start", 0) if isinstance(seg, dict) else getattr(seg, "start", 0),
                    "end": seg.get("end", 0) if isinstance(seg, dict) else getattr(seg, "end", 0),
                    "text": seg.get("text", "") if isinstance(seg, dict) else getattr(seg, "text", ""),
                })

        return {
            "success": True,
            "text": response.text if hasattr(response, "text") else str(response),
            "language": getattr(response, "language", language or "unknown"),
            "duration": getattr(response, "duration", 0),
            "segments": segments,
            "model": self._whisper_model,
        }

    def _transcribe_with_speech_recognition(
        self,
        file_path: str,
        language: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        使用SpeechRecognition库进行本地音频转写

        作为Whisper API不可用时的回退方案。
        支持Google Speech Recognition（免费但有限制）。
        """
        try:
            import speech_recognition as sr
        except ImportError:
            return {
                "success": False,
                "error": "SpeechRecognition库未安装，请运行: pip install SpeechRecognition",
                "text": "",
            }

        recognizer = sr.Recognizer()

        wav_path = file_path
        temp_wav = None

        if not file_path.lower().endswith(".wav"):
            temp_wav = self._convert_to_wav(file_path)
            if temp_wav:
                wav_path = temp_wav
            else:
                return {
                    "success": False,
                    "error": "音频格式转换失败，请提供WAV格式文件",
                    "text": "",
                }

        try:
            with sr.AudioFile(wav_path) as source:
                recognizer.adjust_for_ambient_noise(source)
                audio_data = recognizer.record(source)

            lang = language or "zh-CN"
            text = recognizer.recognize_google(audio_data, language=lang)

            return {
                "success": True,
                "text": text,
                "language": lang,
                "duration": len(audio_data.frame_data) / (
                    audio_data.sample_rate * audio_data.sample_width
                ) if audio_data.frame_data else 0,
                "segments": [],
                "model": "google-speech-api",
            }

        except sr.UnknownValueError:
            return {"success": False, "error": "无法识别音频内容", "text": ""}
        except sr.RequestError as e:
            return {"success": False, "error": f"语音识别服务请求失败: {str(e)}", "text": ""}
        finally:
            if temp_wav and os.path.exists(temp_wav):
                os.unlink(temp_wav)

    @staticmethod
    def _convert_to_wav(file_path: str) -> Optional[str]:
        """
        将音频文件转换为WAV格式

        使用pydub进行格式转换，需要安装ffmpeg。
        """
        try:
            from pydub import AudioSegment

            audio = AudioSegment.from_file(file_path)
            temp_fd, temp_path = tempfile.mkstemp(suffix=".wav")
            os.close(temp_fd)

            audio.export(temp_path, format="wav")
            return temp_path

        except ImportError:
            logger.warning("pydub not installed, cannot convert audio format")
            return None
        except Exception as e:
            logger.error("Audio conversion failed: %s", str(e))
            return None

    @staticmethod
    def get_audio_format(filename: str) -> str:
        ext = os.path.splitext(filename)[1].lower().lstrip(".")
        return ext if ext in AudioTranscriptionService.SUPPORTED_FORMATS else ""

    def get_available_engines(self) -> List[Dict[str, Any]]:
        """获取所有可用的转写引擎信息"""
        engines = []

        if ParaformerTranscriber.is_available():
            engines.append({
                "name": "paraformer",
                "available": True,
                "language": "zh",
                "features": ["标点恢复", "语音端点检测", "说话人分离"],
            })
        else:
            engines.append({
                "name": "paraformer",
                "available": False,
                "language": "zh",
                "features": ["标点恢复", "语音端点检测", "说话人分离"],
                "install_hint": "pip install funasr modelscope torch torchaudio",
            })

        whisper_api_key = os.environ.get("OPENAI_API_KEY", "")
        engines.append({
            "name": "whisper-api",
            "available": bool(whisper_api_key),
            "language": "multi",
            "features": ["多语言", "时间戳"],
        })

        try:
            import speech_recognition
            engines.append({
                "name": "google-speech",
                "available": True,
                "language": "multi",
                "features": ["多语言"],
            })
        except ImportError:
            engines.append({
                "name": "google-speech",
                "available": False,
                "language": "multi",
                "features": ["多语言"],
                "install_hint": "pip install SpeechRecognition",
            })

        return engines
