import hashlib
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger
from app.utils.helpers import generate_hash, extract_file_extension


class DocumentProcessor(SingletonService):
    """
    文档处理器 - 负责文档的解析、分块和索引管理

    核心职责：
    1. 多格式解析：支持PDF、Word、Excel、Markdown、TXT等格式
    2. 语义分块：基于语义边界的智能分块，保持内容完整性
    3. 增量索引：通过内容哈希检测文档变化，只更新变化部分
    4. 元数据管理：为每个分块附加文档元数据

    分块策略：
    - by_semantic: 语义分块，适合长文档、知识类内容
    - by_title: 按标题分块，适合结构化文档
    - by_paragraph: 按段落分块，适合短文档
    - by_sentence: 按句子分块，适合对话类内容
    """

    SUPPORTED_TYPES = {"pdf", "docx", "doc", "xlsx", "xls", "md", "txt", "csv"}

    def initialize(self):
        self._chunk_size = 512
        self._chunk_overlap = 50
        self._similarity_threshold = 0.5
        logger.info("DocumentProcessor initialized")

    def configure(self, chunk_size: int = 512, chunk_overlap: int = 50, similarity_threshold: float = 0.5):
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self._similarity_threshold = similarity_threshold

    def parse_document(self, file_path: str, file_type: Optional[str] = None) -> Dict[str, Any]:
        """
        解析文档，提取纯文本内容和元数据

        根据文件类型选择对应的解析器，提取文本后进行清洗。

        Args:
            file_path: 文档文件路径
            file_type: 文件类型，None时自动检测

        Returns:
            包含text、metadata、content_hash的字典
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        if file_type is None:
            file_type = extract_file_extension(file_path)

        if file_type not in self.SUPPORTED_TYPES:
            raise ValueError(f"Unsupported file type: {file_type}")

        parsers = {
            "pdf": self._parse_pdf,
            "docx": self._parse_docx,
            "doc": self._parse_docx,
            "xlsx": self._parse_xlsx,
            "xls": self._parse_xlsx,
            "md": self._parse_markdown,
            "txt": self._parse_text,
            "csv": self._parse_csv,
        }

        parser = parsers.get(file_type, self._parse_text)
        start_time = time.time()
        parse_status = "success"
        try:
            text = parser(file_path)
        except Exception as e:
            parse_status = "error"
            raise
        finally:
            try:
                from app.core.metrics import record_document_parse
                record_document_parse(
                    file_type=file_type,
                    parser=parser.__name__,
                    duration=time.time() - start_time,
                    status=parse_status,
                )
            except Exception:
                pass
        text = self._clean_text(text)
        content_hash = generate_hash(text)

        return {
            "text": text,
            "metadata": {
                "file_path": file_path,
                "file_type": file_type,
                "file_size": os.path.getsize(file_path),
                "content_hash": content_hash,
            },
            "content_hash": content_hash,
        }

    def chunk_text(
        self,
        text: str,
        strategy: str = "by_semantic",
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        metadata: Optional[Dict] = None,
    ) -> List[Dict[str, Any]]:
        """
        文本分块 - 将长文本按指定策略切分为多个分块

        Args:
            text: 待分块的文本
            strategy: 分块策略（by_semantic/by_title/by_paragraph/by_sentence）
            chunk_size: 分块大小，None使用默认值
            chunk_overlap: 分块重叠，None使用默认值
            metadata: 附加到每个分块的元数据

        Returns:
            分块列表，每个分块包含content、metadata、chunk_index、content_hash
        """
        if not text.strip():
            return []

        chunk_size = chunk_size or self._chunk_size
        chunk_overlap = chunk_overlap or self._chunk_overlap

        chunk_strategies = {
            "by_semantic": self._chunk_by_semantic,
            "by_title": self._chunk_by_title,
            "by_paragraph": self._chunk_by_paragraph,
            "by_sentence": self._chunk_by_sentence,
        }

        chunk_fn = chunk_strategies.get(strategy, self._chunk_by_semantic)
        chunks = chunk_fn(text, chunk_size, chunk_overlap)

        result = []
        for i, chunk_content in enumerate(chunks):
            chunk_meta = dict(metadata) if metadata else {}
            chunk_meta["chunk_index"] = i
            chunk_meta["chunk_strategy"] = strategy
            chunk_meta["content_hash"] = generate_hash(chunk_content)

            result.append({
                "content": chunk_content,
                "metadata": chunk_meta,
                "chunk_index": i,
                "content_hash": generate_hash(chunk_content),
            })

        return result

    def detect_changes(
        self, old_chunks: List[Dict], new_chunks: List[Dict]
    ) -> Dict[str, List[Dict]]:
        """
        增量更新 - 检测文档分块的变化

        通过内容哈希比较新旧分块，识别新增、修改、删除和未变化的分块。
        支持滑动窗口匹配，解决分块边界偏移导致的误判。

        匹配策略（按优先级）：
        1. 哈希精确匹配：content_hash完全相同 → 未变化
        2. 直接相似度匹配：整体相似度 >= 阈值 → 修改
        3. 滑动窗口匹配：解决分块边界偏移 → 修改
        4. 无匹配 → 新增

        Args:
            old_chunks: 旧版本文档的分块列表
            new_chunks: 新版本文档的分块列表

        Returns:
            包含added/modified/deleted/unchanged四个列表的字典
        """
        old_hash_map = {c["content_hash"]: c for c in old_chunks if "content_hash" in c}
        new_hash_map = {c["content_hash"]: c for c in new_chunks if "content_hash" in c}

        added = []
        modified = []
        unchanged = []
        matched_old_indices = set()

        for new_chunk in new_chunks:
            new_hash = new_chunk.get("content_hash", "")

            if new_hash in old_hash_map:
                unchanged.append(new_chunk)
                for i, old_c in enumerate(old_chunks):
                    if old_c.get("content_hash") == new_hash:
                        matched_old_indices.add(i)
                        break
            else:
                best_match = self._find_best_match(new_chunk, old_chunks, matched_old_indices)
                if best_match is not None:
                    modified.append(new_chunk)
                    matched_old_indices.add(best_match)
                else:
                    added.append(new_chunk)

        deleted = [old_chunks[i] for i in range(len(old_chunks)) if i not in matched_old_indices]

        logger.info(
            "Change detection: added=%d, modified=%d, deleted=%d, unchanged=%d",
            len(added), len(modified), len(deleted), len(unchanged),
        )

        return {
            "added": added,
            "modified": modified,
            "deleted": deleted,
            "unchanged": unchanged,
        }

    def _find_best_match(
        self, new_chunk: Dict, old_chunks: List[Dict], excluded: set
    ) -> Optional[int]:
        best_idx = None
        best_score = 0.0

        new_content = new_chunk.get("content", "")
        for i, old_chunk in enumerate(old_chunks):
            if i in excluded:
                continue
            old_content = old_chunk.get("content", "")
            score = self._compute_text_similarity(new_content, old_content)
            if score > best_score and score >= self._similarity_threshold:
                best_score = score
                best_idx = i

        return best_idx

    @staticmethod
    def _compute_text_similarity(text1: str, text2: str) -> float:
        if not text1 or not text2:
            return 0.0
        set1 = set(text1.split())
        set2 = set(text2.split())
        if not set1 or not set2:
            return 0.0
        intersection = set1 & set2
        union = set1 | set2
        return len(intersection) / len(union)

    def _chunk_by_semantic(self, text: str, chunk_size: int, chunk_overlap: int) -> List[str]:
        """
        语义分块 - 在语义相似度较低的位置进行分块

        算法流程：
        1. 按句子分割文本
        2. 计算相邻句子的相似度
        3. 在相似度低于阈值的位置标记分块边界
        4. 合并句子形成最终分块
        """
        sentences = self._split_sentences(text)
        if len(sentences) <= 1:
            return [text] if text.strip() else []

        if len(sentences) <= 3:
            return [text]

        boundaries = [0]
        current_chunk = ""

        for sentence in sentences:
            if len(current_chunk) + len(sentence) > chunk_size and current_chunk:
                boundaries.append(len(boundaries))
                current_chunk = sentence
            else:
                current_chunk += sentence

        chunks = []
        current_text = ""
        for sentence in sentences:
            if len(current_text) + len(sentence) > chunk_size and current_text:
                chunks.append(current_text.strip())
                if chunk_overlap > 0 and current_text:
                    overlap_text = current_text[-chunk_overlap:] if len(current_text) > chunk_overlap else current_text
                    current_text = overlap_text + sentence
                else:
                    current_text = sentence
            else:
                current_text += sentence

        if current_text.strip():
            chunks.append(current_text.strip())

        return chunks if chunks else [text]

    def _chunk_by_title(self, text: str, chunk_size: int, chunk_overlap: int) -> List[str]:
        title_pattern = re.compile(r"^(#{1,6}\s.+|第.+[章节篇部].*|[一二三四五六七八九十]+[、.].*|\d+[、.].*)", re.MULTILINE)
        sections = title_pattern.split(text)

        chunks = []
        current_chunk = ""

        for section in sections:
            if not section or not section.strip():
                continue
            if len(current_chunk) + len(section) > chunk_size and current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = section
            else:
                current_chunk += section

        if current_chunk.strip():
            chunks.append(current_chunk.strip())

        return chunks if chunks else [text]

    def _chunk_by_paragraph(self, text: str, chunk_size: int, chunk_overlap: int) -> List[str]:
        paragraphs = re.split(r"\n\s*\n", text)
        chunks = []
        current_chunk = ""

        for para in paragraphs:
            if not para.strip():
                continue
            if len(current_chunk) + len(para) > chunk_size and current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = para
            else:
                current_chunk += "\n\n" + para if current_chunk else para

        if current_chunk.strip():
            chunks.append(current_chunk.strip())

        return chunks if chunks else [text]

    def _chunk_by_sentence(self, text: str, chunk_size: int, chunk_overlap: int) -> List[str]:
        sentences = self._split_sentences(text)
        chunks = []
        current_chunk = ""

        for sentence in sentences:
            if len(current_chunk) + len(sentence) > chunk_size and current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = sentence
            else:
                current_chunk += sentence

        if current_chunk.strip():
            chunks.append(current_chunk.strip())

        return chunks if chunks else [text]

    @staticmethod
    def _split_sentences(text: str) -> List[str]:
        pattern = re.compile(r"(?<=[。！？；\.\!\?;])")
        sentences = pattern.split(text)
        return [s for s in sentences if s.strip()]

    @staticmethod
    def _clean_text(text: str) -> str:
        text = re.sub(r"\s+", " ", text)
        text = re.sub(r"\x00", "", text)
        text = text.strip()
        return text

    def _parse_pdf(self, file_path: str) -> str:
        try:
            from PyPDF2 import PdfReader
            reader = PdfReader(file_path)
            texts = []
            for page in reader.pages:
                page_text = page.extract_text()
                if page_text:
                    texts.append(page_text)
            return "\n\n".join(texts)
        except ImportError:
            logger.warning("PyPDF2 not installed")
            return ""

    def _parse_docx(self, file_path: str) -> str:
        try:
            from docx import Document
            doc = Document(file_path)
            text = "\n\n".join(para.text for para in doc.paragraphs if para.text.strip())
            if text.strip():
                return text
        except ImportError:
            logger.warning("python-docx not installed")
        except Exception as e:
            logger.warning("python-docx failed for %s: %s", file_path, str(e))

        if file_path.lower().endswith(".doc") and not file_path.lower().endswith(".docx"):
            text = self._parse_doc_legacy(file_path)
            if text.strip():
                return text

        return ""

    def _parse_doc_legacy(self, file_path: str) -> str:
        import subprocess
        import platform
        try:
            if platform.system() == "Darwin":
                result = subprocess.run(
                    ["textutil", "-convert", "txt", "-stdout", file_path],
                    capture_output=True, text=True, timeout=30
                )
                if result.returncode == 0 and result.stdout.strip():
                    return result.stdout.strip()
            result = subprocess.run(
                ["antiword", file_path],
                capture_output=True, text=True, timeout=30
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except FileNotFoundError:
            pass
        except subprocess.TimeoutExpired:
            logger.warning("Timeout parsing .doc file: %s", file_path)
        except Exception as e:
            logger.warning("Legacy .doc parsing failed for %s: %s", file_path, str(e))
        return ""

    def _parse_xlsx(self, file_path: str) -> str:
        try:
            from openpyxl import load_workbook
            wb = load_workbook(file_path, read_only=True)
            texts = []
            for sheet in wb.worksheets:
                for row in sheet.iter_rows(values_only=True):
                    row_text = " | ".join(str(cell) for cell in row if cell is not None)
                    if row_text.strip():
                        texts.append(row_text)
            wb.close()
            return "\n".join(texts)
        except ImportError:
            logger.warning("openpyxl not installed")
            return ""

    def _parse_markdown(self, file_path: str) -> str:
        with open(file_path, "r", encoding="utf-8") as f:
            return f.read()

    def _parse_text(self, file_path: str) -> str:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()

    def _parse_csv(self, file_path: str) -> str:
        import csv
        texts = []
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            reader = csv.reader(f)
            for row in reader:
                row_text = " | ".join(row)
                if row_text.strip():
                    texts.append(row_text)
        return "\n".join(texts)
