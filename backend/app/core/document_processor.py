"""
文档处理器模块

本模块负责文档的解析、分块和索引管理，是文档入库的核心组件。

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
- by_hierarchical: 层级化分块，章节-段落-句子三级结构

支持的文档格式：
- PDF: pdfplumber/pdfminer提取文本
- Word: python-docx提取文本和表格
- Excel: openpyxl提取表格数据
- Markdown: 正则解析标题和段落
- TXT: 纯文本直接读取
- CSV: pandas读取表格数据
"""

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
    - by_hierarchical: 层级化分块，章节-段落-句子三级结构，保持文档结构完整性
    """

    SUPPORTED_TYPES = {"pdf", "docx", "doc", "xlsx", "xls", "md", "txt", "csv"}

    TITLE_PATTERNS = re.compile(
        r"^(#{1,6}\s.+|第[一二三四五六七八九十百千\d]+[章节篇部].*"
        r"|[一二三四五六七八九十]+[、.].*"
        r"|\d+[、.]\s.*"
        r"|(?:附[录件]|附录|附件)\s*\d*.*"
        r"|(?:摘要|引言|前言|绪论|结论|参考文献|致谢)\s*$)",
        re.MULTILINE,
    )

    def initialize(self):
        self._chunk_size = 512
        self._chunk_overlap = 50
        self._similarity_threshold = 0.5
        self._advanced_parser = None
        self._init_advanced_parser()
        logger.info("DocumentProcessor initialized")

    def _init_advanced_parser(self) -> None:
        """初始化高级文档解析器(MinerU/Unstructured)"""
        try:
            from app.core.advanced_parser import AdvancedDocumentParser
            self._advanced_parser = AdvancedDocumentParser()
            available_engines = [
                e["name"] for e in self._advanced_parser.get_available_engines()
                if e["available"] and e["name"] != "builtin"
            ]
            if available_engines:
                logger.info("Advanced parser available, engines: %s", available_engines)
            else:
                logger.info(
                    "No advanced parser engine available, using builtin parser. "
                    "For better PDF parsing, install MinerU: pip install magic-pdf[full] "
                    "or Unstructured: pip install 'unstructured[all-docs]'"
                )
        except Exception as e:
            logger.warning(
                "Advanced parser init failed: %s. Using builtin parser. "
                "For better PDF parsing, install MinerU: pip install magic-pdf[full]",
                str(e),
            )
            self._advanced_parser = None

    def configure(self, chunk_size: int = 512, chunk_overlap: int = 50, similarity_threshold: float = 0.5):
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self._similarity_threshold = similarity_threshold

    def parse_document(self, file_path: str, file_type: Optional[str] = None) -> Dict[str, Any]:
        """
        解析文档，提取纯文本内容和元数据

        优先使用高级解析器(MinerU/Unstructured)，支持表格结构化、公式识别、OCR等。
        高级解析器不可用时回退到内置基础解析器。

        Args:
            file_path: 文档文件路径
            file_type: 文件类型，None时自动检测

        Returns:
            包含text、metadata、content_hash、sections的字典
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        if file_type is None:
            file_type = extract_file_extension(file_path)

        if file_type not in self.SUPPORTED_TYPES:
            raise ValueError(f"Unsupported file type: {file_type}")

        start_time = time.time()
        parse_status = "success"
        parser_name = "builtin"
        sections = None

        advanced_result = self._try_advanced_parse(file_path, file_type)
        if advanced_result is not None:
            text = advanced_result["text"]
            sections = advanced_result.get("sections")
            parser_name = advanced_result.get("metadata", {}).get("parser", "advanced")
        else:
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
            try:
                text = parser(file_path)
                parser_name = parser.__name__
            except Exception as e:
                parse_status = "error"
                raise
            finally:
                try:
                    from app.core.metrics import record_document_parse
                    record_document_parse(
                        file_type=file_type,
                        parser=parser_name,
                        duration=time.time() - start_time,
                        status=parse_status,
                    )
                except Exception:
                    pass

        text = self._clean_text(text)
        content_hash = generate_hash(text)

        result = {
            "text": text,
            "metadata": {
                "file_path": file_path,
                "file_type": file_type,
                "file_size": os.path.getsize(file_path),
                "content_hash": content_hash,
                "parser": parser_name,
            },
            "content_hash": content_hash,
        }

        if sections:
            result["sections"] = sections

        return result

    def _try_advanced_parse(self, file_path: str, file_type: str) -> Optional[Dict[str, Any]]:
        """
        尝试使用高级解析器(MinerU/Unstructured)解析文档

        高级解析器提供：
        - 表格结构化提取(行列解析、合并单元格、跨页合并)
        - 公式识别(LaTeX提取)
        - OCR支持(扫描版PDF)
        - 文档结构化sections(标题/正文/表格/列表/公式)

        Returns:
            高级解析结果，失败返回None
        """
        if self._advanced_parser is None:
            return None

        try:
            result = self._advanced_parser.parse(file_path, file_type)
            if result and result.get("text", "").strip():
                logger.info(
                    "Advanced parser succeeded for %s (engine: %s)",
                    os.path.basename(file_path),
                    result.get("metadata", {}).get("parser", "unknown"),
                )
                return result
        except Exception as e:
            logger.warning(
                "Advanced parser failed for %s: %s, falling back to builtin",
                os.path.basename(file_path), str(e),
            )

        return None

    def chunk_text(
        self,
        text: str,
        strategy: str = "by_semantic",
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        metadata: Optional[Dict] = None,
        sections: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """
        文本分块 - 将长文本按指定策略切分为多个分块

        Args:
            text: 待分块的文本
            strategy: 分块策略（by_semantic/by_title/by_paragraph/by_sentence/by_hierarchical）
            chunk_size: 分块大小，None使用默认值
            chunk_overlap: 分块重叠，None使用默认值
            metadata: 附加到每个分块的元数据
            sections: 文档结构化节列表（用于by_hierarchical策略），由高级解析器提供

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
            "by_hierarchical": self._chunk_by_hierarchical,
        }

        chunk_fn = chunk_strategies.get(strategy, self._chunk_by_semantic)

        if strategy == "by_hierarchical":
            chunks = chunk_fn(text, chunk_size, chunk_overlap, sections)
        else:
            chunks = chunk_fn(text, chunk_size, chunk_overlap)

        enriched_metadata = self._enrich_chunk_metadata(text, metadata, full_text=text)

        result = []
        for i, chunk_data in enumerate(chunks):
            if isinstance(chunk_data, dict):
                chunk_content = chunk_data["content"]
                content_hash = generate_hash(chunk_content)
                chunk_meta = dict(enriched_metadata)
                chunk_meta["chunk_index"] = i
                chunk_meta["chunk_strategy"] = strategy
                chunk_meta["content_hash"] = content_hash
                for key in ("level", "chapter_title", "paragraph_index", "parent_chunk_index"):
                    if key in chunk_data:
                        chunk_meta[key] = chunk_data[key]
                if "chapter_title" not in chunk_meta and "chapter_title" in chunk_data:
                    chunk_meta["chapter_title"] = chunk_data["chapter_title"]

                result.append({
                    "content": chunk_content,
                    "metadata": chunk_meta,
                    "chunk_index": i,
                    "content_hash": content_hash,
                })
            else:
                chunk_content = chunk_data
                content_hash = generate_hash(chunk_content)
                chunk_meta = dict(enriched_metadata)
                chunk_meta["chunk_index"] = i
                chunk_meta["chunk_strategy"] = strategy
                chunk_meta["content_hash"] = content_hash

                result.append({
                    "content": chunk_content,
                    "metadata": chunk_meta,
                    "chunk_index": i,
                    "content_hash": content_hash,
                })

        return result

    def _enrich_chunk_metadata(
        self,
        text: str,
        base_metadata: Optional[Dict] = None,
        full_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        为分块注入结构化元数据

        增强字段：
        - chapter_title: 所属章节标题（从文本结构推断）
        - document_type: 文档类型标签（基于完整文档推断，所有分块共享）
        - key_entities: 关键实体列表（基于规则提取）
        - timestamp: 处理时间戳
        """
        from datetime import datetime, timezone

        metadata = dict(base_metadata) if base_metadata else {}

        metadata["timestamp"] = datetime.now(timezone.utc).isoformat()

        if "document_type" not in metadata:
            doc_type_source = full_text if full_text else text
            metadata["document_type"] = self._infer_document_type(doc_type_source)

        if "chapter_title" not in metadata:
            chapter = self._extract_chapter_title(text)
            if chapter:
                metadata["chapter_title"] = chapter

        if "key_entities" not in metadata:
            entities = self._extract_key_entities(text)
            if entities:
                metadata["key_entities"] = ",".join(entities[:10])

        return metadata

    @staticmethod
    def _infer_document_type(text: str) -> str:
        """推断文档类型标签"""
        text_lower = text[:2000].lower()

        type_indicators = {
            "api_doc": ["api", "endpoint", "request", "response", "http", "rest"],
            "tutorial": ["tutorial", "getting started", "quickstart", "how to", "guide"],
            "reference": ["reference", "parameter", "return value", "description", "class "],
            "specification": ["specification", "spec", "requirement", "shall", "must"],
            "changelog": ["changelog", "release note", "version", "fixed", "added", "changed"],
            "faq": ["faq", "frequently asked", "question", "answer"],
            "research": ["abstract", "introduction", "conclusion", "references", "methodology"],
        }

        best_type = "general"
        best_score = 0
        for doc_type, keywords in type_indicators.items():
            score = sum(1 for kw in keywords if kw in text_lower)
            if score > best_score:
                best_score = score
                best_type = doc_type

        return best_type

    @staticmethod
    def _extract_chapter_title(text: str) -> str:
        """从文本开头提取章节标题"""
        import re

        lines = text.strip().split("\n")
        for line in lines[:5]:
            line = line.strip()
            if not line:
                continue

            heading_match = re.match(r"^(#{1,6}\s+)(.+)$", line)
            if heading_match:
                return heading_match.group(2).strip()

            chapter_match = re.match(r"^(第[一二三四五六七八九十百千\d]+[章节篇部].*)", line)
            if chapter_match:
                return chapter_match.group(1).strip()

            numbered_match = re.match(r"^(\d+\.[\d.]*\s+.+)", line)
            if numbered_match:
                return numbered_match.group(1).strip()

            if len(line) < 80 and not line.endswith(("。", ".", "，", ",", "；", ";")):
                return line

        return ""

    @staticmethod
    def _extract_key_entities(text: str) -> List[str]:
        """基于规则提取关键实体"""
        import re

        entities = []

        capitalized = re.findall(r"\b[A-Z][a-zA-Z]+(?:[A-Z][a-zA-Z]+)*\b", text)
        seen = set()
        for word in capitalized:
            if word.lower() not in seen and len(word) > 2:
                seen.add(word.lower())
                entities.append(word)
            if len(entities) >= 10:
                break

        chinese_entities = re.findall(r"[\u4e00-\u9fff]{2,6}(?:系统|平台|框架|模块|服务|组件|引擎|模型|算法|协议|接口)", text)
        for entity in chinese_entities:
            if entity not in entities:
                entities.append(entity)
            if len(entities) >= 10:
                break

        return entities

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
        语义分块 - 基于嵌入相似度在语义断裂点进行分块

        算法流程：
        1. 按句子分割文本
        2. 计算相邻句子的语义相似度（使用嵌入向量余弦相似度）
        3. 在相似度低于阈值的位置进行分块
        4. 合并过小的分块，拆分过大的分块

        与固定大小分块的区别：
        - 固定大小分块不考虑语义边界，可能切断完整语义
        - 语义分块在语义断裂点切分，保持每个分块的语义完整性
        """
        sentences = self._split_sentences(text)
        if len(sentences) <= 1:
            return [text] if text.strip() else []

        if len(sentences) <= 3:
            return [text]

        similarity_scores = self._compute_sentence_similarities(sentences)

        if similarity_scores:
            chunks = self._split_by_semantic_breaks(
                sentences, similarity_scores, chunk_size, chunk_overlap,
            )
            if chunks:
                return chunks

        return self._chunk_by_fixed_size(text, chunk_size, chunk_overlap)

    def _compute_sentence_similarities(self, sentences: List[str]) -> List[float]:
        """
        计算相邻句子的语义相似度

        使用EmbeddingManager生成句子向量，计算余弦相似度。
        相似度低的位置表示语义断裂点，适合作为分块边界。
        """
        try:
            from app.core.embedding_manager import EmbeddingManager
            em = EmbeddingManager.get_instance()

            embeddings = em.get_embeddings(sentences)

            try:
                import numpy as np
                mat = np.array(embeddings)
                norms = np.linalg.norm(mat, axis=1, keepdims=True)
                norms = np.where(norms == 0, 1, norms)
                normalized = mat / norms
                similarities = (normalized[:-1] * normalized[1:]).sum(axis=1).tolist()
            except ImportError:
                similarities = []
                for i in range(len(embeddings) - 1):
                    sim = self._cosine_similarity(embeddings[i], embeddings[i + 1])
                    similarities.append(sim)
            return similarities
        except Exception as e:
            logger.debug("Semantic similarity computation failed: %s", str(e))
            return []

    @staticmethod
    def _cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
        """计算两个向量的余弦相似度，复用公共工具函数"""
        from app.utils.helpers import cosine_similarity
        return cosine_similarity(vec1, vec2)

    def _split_by_semantic_breaks(
        self,
        sentences: List[str],
        similarities: List[float],
        chunk_size: int,
        chunk_overlap: int,
    ) -> List[str]:
        """
        根据语义断裂点分割文本

        断裂点判定：相似度低于均值减一个标准差的位置
        """
        if not similarities:
            return []

        mean_sim = sum(similarities) / len(similarities)
        std_sim = (sum((s - mean_sim) ** 2 for s in similarities) / len(similarities)) ** 0.5
        threshold = mean_sim - std_sim

        break_points = []
        for i, sim in enumerate(similarities):
            if sim < threshold:
                break_points.append(i + 1)

        chunks = []
        current_sentences = []
        current_len = 0

        for i, sentence in enumerate(sentences):
            is_break = i in break_points
            sentence_len = len(sentence)

            if is_break and current_sentences and current_len + sentence_len > chunk_size * 0.3:
                chunk_text = "".join(current_sentences)
                if chunk_text.strip():
                    chunks.append(chunk_text.strip())
                if chunk_overlap > 0 and current_sentences:
                    overlap_text = chunk_text[-chunk_overlap:] if len(chunk_text) > chunk_overlap else chunk_text
                    current_sentences = [overlap_text, sentence]
                    current_len = len(overlap_text) + sentence_len
                else:
                    current_sentences = [sentence]
                    current_len = sentence_len
            elif current_len + sentence_len > chunk_size and current_sentences:
                chunk_text = "".join(current_sentences)
                if chunk_text.strip():
                    chunks.append(chunk_text.strip())
                if chunk_overlap > 0 and current_sentences:
                    overlap_text = chunk_text[-chunk_overlap:] if len(chunk_text) > chunk_overlap else chunk_text
                    current_sentences = [overlap_text, sentence]
                    current_len = len(overlap_text) + sentence_len
                else:
                    current_sentences = [sentence]
                    current_len = sentence_len
            else:
                current_sentences.append(sentence)
                current_len += sentence_len

        if current_sentences:
            chunk_text = "".join(current_sentences)
            if chunk_text.strip():
                chunks.append(chunk_text.strip())

        return self._merge_small_chunks(chunks, chunk_size)

    def _merge_small_chunks(self, chunks: List[str], chunk_size: int) -> List[str]:
        """合并过小的分块（小于chunk_size的20%）"""
        if not chunks:
            return chunks

        min_size = chunk_size * 0.2
        merged = []
        i = 0

        while i < len(chunks):
            current = chunks[i]
            while (
                i + 1 < len(chunks)
                and len(current) < min_size
                and len(current) + len(chunks[i + 1]) <= chunk_size * 1.5
            ):
                i += 1
                current = current + "\n" + chunks[i]
            merged.append(current)
            i += 1

        return merged

    def _chunk_by_fixed_size(self, text: str, chunk_size: int, chunk_overlap: int) -> List[str]:
        """固定大小分块 - 作为语义分块的降级方案"""
        sentences = self._split_sentences(text)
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

    def _chunk_by_hierarchical(
        self,
        text: str,
        chunk_size: int,
        chunk_overlap: int,
        sections: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """
        层级化分块 - 章节-段落-句子三级分块策略

        算法流程：
        1. 第一级（章节级）：按标题将文档拆分为章节
        2. 第二级（段落级）：在每个章节内按段落拆分
        3. 第三级（句子级）：对超长段落按句子拆分
        4. 合并优化：短段落向上合并，保持上下文完整性

        如果提供了sections（来自高级解析器），则基于结构化sections进行分块；
        否则基于文本模式匹配自动识别章节结构。

        Args:
            text: 待分块的文本
            chunk_size: 分块大小上限
            chunk_overlap: 分块重叠大小
            sections: 可选的结构化节列表

        Returns:
            层级化分块列表，每个分块包含content、level、chapter_title等元数据
        """
        if sections and len(sections) > 0:
            return self._hierarchical_from_sections(text, chunk_size, chunk_overlap, sections)

        return self._hierarchical_from_text(text, chunk_size, chunk_overlap)

    def _hierarchical_from_sections(
        self,
        text: str,
        chunk_size: int,
        chunk_overlap: int,
        sections: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        基于结构化sections的层级化分块

        利用高级解析器（MinerU/Unstructured）提供的结构化信息，
        按章节-段落-句子三级进行分块，保留完整的文档结构层级。
        """
        chapters = self._group_sections_into_chapters(sections)

        chunks = []
        parent_chunk_idx = 0

        for chapter in chapters:
            chapter_title = chapter["title"]
            chapter_level = chapter["level"]
            chapter_content_parts = []

            for section in chapter["sections"]:
                section_type = section.get("type", "text")
                section_content = section.get("content", "")

                if not section_content.strip():
                    continue

                if section_type == "title":
                    if chapter_content_parts:
                        chapter_content_parts.append("\n\n")
                    chapter_content_parts.append(section_content)
                    chapter_content_parts.append("\n")
                elif section_type == "table":
                    chapter_content_parts.append("\n")
                    chapter_content_parts.append(section_content)
                    chapter_content_parts.append("\n")
                elif section_type == "equation":
                    chapter_content_parts.append("\n")
                    chapter_content_parts.append(section_content)
                    chapter_content_parts.append("\n")
                else:
                    chapter_content_parts.append(section_content)

            chapter_text = "".join(chapter_content_parts).strip()

            if not chapter_text:
                continue

            if len(chapter_text) <= chunk_size:
                chunks.append({
                    "content": chapter_text,
                    "level": chapter_level,
                    "chapter_title": chapter_title,
                    "parent_chunk_index": -1,
                })
                parent_chunk_idx += 1
            else:
                paragraph_chunks = self._split_chapter_into_paragraphs(
                    chapter_text, chapter_title, chapter_level,
                    chunk_size, chunk_overlap, parent_chunk_idx,
                )
                chunks.extend(paragraph_chunks)
                parent_chunk_idx += len(paragraph_chunks)

        return chunks if chunks else [{"content": text, "level": 0, "chapter_title": "", "parent_chunk_index": -1}]

    def _group_sections_into_chapters(
        self, sections: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        将sections按标题分组为章节

        每个章节包含一个标题和其下所有内容节。
        """
        chapters = []
        current_chapter = {
            "title": "",
            "level": 0,
            "sections": [],
        }

        for section in sections:
            section_type = section.get("type", "text")

            if section_type == "title":
                if current_chapter["sections"]:
                    chapters.append(current_chapter)

                title_content = section.get("content", "").strip()
                title_level = section.get("level", 1)

                current_chapter = {
                    "title": title_content,
                    "level": title_level,
                    "sections": [section],
                }
            else:
                current_chapter["sections"].append(section)

        if current_chapter["sections"]:
            chapters.append(current_chapter)

        if not chapters:
            chapters.append({
                "title": "",
                "level": 0,
                "sections": sections,
            })

        return chapters

    def _split_chapter_into_paragraphs(
        self,
        chapter_text: str,
        chapter_title: str,
        chapter_level: int,
        chunk_size: int,
        chunk_overlap: int,
        parent_start_idx: int,
    ) -> List[Dict[str, Any]]:
        """
        将超长章节按段落拆分为多个分块

        拆分策略：
        1. 按段落边界拆分
        2. 短段落合并到同一分块
        3. 超长段落按句子拆分
        """
        paragraphs = re.split(r"\n\s*\n", chapter_text)
        paragraphs = [p.strip() for p in paragraphs if p.strip()]

        if not paragraphs:
            return [{"content": chapter_text, "level": chapter_level, "chapter_title": chapter_title, "parent_chunk_index": -1}]

        chunks = []
        current_content = ""
        para_index = 0

        for para in paragraphs:
            if len(current_content) + len(para) + 2 > chunk_size and current_content:
                chunks.append({
                    "content": current_content.strip(),
                    "level": chapter_level,
                    "chapter_title": chapter_title,
                    "paragraph_index": para_index,
                    "parent_chunk_index": parent_start_idx,
                })
                para_index += 1

                if chunk_overlap > 0 and len(current_content) > chunk_overlap:
                    overlap_text = current_content[-chunk_overlap:]
                    current_content = overlap_text + "\n\n" + para
                else:
                    current_content = para
            else:
                if current_content:
                    current_content += "\n\n" + para
                else:
                    current_content = para

        if current_content.strip():
            chunks.append({
                "content": current_content.strip(),
                "level": chapter_level,
                "chapter_title": chapter_title,
                "paragraph_index": para_index,
                "parent_chunk_index": parent_start_idx,
            })

        return chunks

    def _hierarchical_from_text(
        self,
        text: str,
        chunk_size: int,
        chunk_overlap: int,
    ) -> List[Dict[str, Any]]:
        """
        基于文本模式匹配的层级化分块

        当没有结构化sections时，通过正则模式识别标题，
        构建章节-段落-句子三级分块结构。
        """
        chapters = self._split_text_into_chapters(text)

        chunks = []
        parent_chunk_idx = 0

        for chapter in chapters:
            chapter_title = chapter["title"]
            chapter_level = chapter["level"]
            chapter_content = chapter["content"].strip()

            if not chapter_content:
                continue

            if len(chapter_content) <= chunk_size:
                chunks.append({
                    "content": chapter_content,
                    "level": chapter_level,
                    "chapter_title": chapter_title,
                    "parent_chunk_index": -1,
                })
                parent_chunk_idx += 1
            else:
                paragraph_chunks = self._split_chapter_into_paragraphs(
                    chapter_content, chapter_title, chapter_level,
                    chunk_size, chunk_overlap, parent_chunk_idx,
                )
                chunks.extend(paragraph_chunks)
                parent_chunk_idx += len(paragraph_chunks)

        return chunks if chunks else [{"content": text, "level": 0, "chapter_title": "", "parent_chunk_index": -1}]

    def _split_text_into_chapters(self, text: str) -> List[Dict[str, Any]]:
        """
        将纯文本按标题模式拆分为章节

        识别Markdown标题、中文章节标题、数字编号标题等模式。
        """
        lines = text.split("\n")
        chapters = []
        current_title = ""
        current_level = 0
        current_lines = []

        for line in lines:
            if self.TITLE_PATTERNS.match(line.strip()):
                if current_lines:
                    chapters.append({
                        "title": current_title,
                        "level": current_level,
                        "content": "\n".join(current_lines),
                    })

                current_title = line.strip()
                current_level = self._detect_title_level(line.strip())
                current_lines = [line]
            else:
                current_lines.append(line)

        if current_lines:
            chapters.append({
                "title": current_title,
                "level": current_level,
                "content": "\n".join(current_lines),
            })

        if not chapters:
            chapters.append({
                "title": "",
                "level": 0,
                "content": text,
            })

        return chapters

    @staticmethod
    def _detect_title_level(title: str) -> int:
        """
        检测标题层级

        层级规则：
        - Markdown # 标题：#号数量决定层级
        - 第X章：1级
        - 第X节：2级
        - 一、二、三：2级
        - 1. 2. 3.：3级
        """
        if title.startswith("#"):
            level = len(title) - len(title.lstrip("#"))
            return min(level, 6)

        if re.match(r"^第[一二三四五六七八九十百千\d]+章", title):
            return 1

        if re.match(r"^第[一二三四五六七八九十百千\d]+节", title):
            return 2

        if re.match(r"^[一二三四五六七八九十]+[、.]", title):
            return 2

        if re.match(r"^\d+[、.]\s", title):
            return 3

        if re.match(r"^(?:摘要|引言|前言|绪论|结论|参考文献|致谢)", title):
            return 1

        return 1

    @staticmethod
    def _split_sentences(text: str) -> List[str]:
        pattern = re.compile(r"(?<=[。！？；\.\!\?;])")
        sentences = pattern.split(text)
        return [s for s in sentences if s.strip()]

    @staticmethod
    def _clean_text(text: str) -> str:
        """
        文本清洗 - 去除控制字符、零宽字符、多余空白、页眉页脚、乱码

        清洗步骤：
        1. 去除控制字符和零宽字符
        2. 去除页眉页脚（重复出现的短行）
        3. 修复PDF常见乱码模式
        4. 合并多余空白
        """
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
        text = re.sub(r"\ufeff", "", text)
        text = re.sub(r"[\u200b-\u200f\u2028-\u202f\u2060\u2066-\u2069]", "", text)

        text = DocumentProcessor._remove_headers_footers(text)
        text = DocumentProcessor._fix_pdf_garbled(text)

        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()
        return text

    @staticmethod
    def _remove_headers_footers(text: str) -> str:
        """
        去除页眉页脚

        检测逻辑：
        1. 按空行分割页面
        2. 统计每页首行和末行的出现频率
        3. 出现频率超过50%的短行（<80字符）判定为页眉/页脚
        """
        pages = re.split(r"\n\s*\n\s*\n", text)
        if len(pages) < 3:
            return text

        header_counter = {}
        footer_counter = {}
        for page in pages:
            lines = page.strip().split("\n")
            if len(lines) < 3:
                continue
            first_line = lines[0].strip()
            last_line = lines[-1].strip()
            if first_line and len(first_line) < 80:
                header_counter[first_line] = header_counter.get(first_line, 0) + 1
            if last_line and len(last_line) < 80:
                footer_counter[last_line] = footer_counter.get(last_line, 0) + 1

        threshold = len(pages) * 0.5
        headers_to_remove = {
            h for h, count in header_counter.items() if count >= threshold
        }
        footers_to_remove = {
            f for f, count in footer_counter.items() if count >= threshold
        }

        if not headers_to_remove and not footers_to_remove:
            return text

        cleaned_pages = []
        for page in pages:
            lines = page.strip().split("\n")
            if len(lines) < 3:
                cleaned_pages.append(page)
                continue
            if lines[0].strip() in headers_to_remove:
                lines = lines[1:]
            if lines and lines[-1].strip() in footers_to_remove:
                lines = lines[:-1]
            cleaned_pages.append("\n".join(lines))

        return "\n\n\n".join(cleaned_pages)

    @staticmethod
    def _fix_pdf_garbled(text: str) -> str:
        """
        修复PDF常见乱码模式

        常见乱码模式：
        1. 连续乱码字符（如\ufffd\ufffd\ufffd）
        2. 字符间多余空格（如"中 国 人" → "中国人"）
        3. PDF编码异常（如CMap映射错误产生的乱码片段）
        4. PyPDF2不支持/UniGB-UTF16-H等编码产生的Latin-1乱码
        """
        text = re.sub(r"\ufffd{2,}", "", text)

        text = re.sub(
            r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])",
            "",
            text,
        )

        text = re.sub(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f]", "", text)

        text = DocumentProcessor._fix_pypdf2_latin1_garbled(text)

        return text

    @staticmethod
    def _fix_pypdf2_latin1_garbled(text: str) -> str:
        """
        修复PyPDF2因不支持CJK字体编码（如/UniGB-UTF16-H）产生的Latin-1乱码

        原理：PyPDF2将GBK编码的字节以Latin-1方式读取，
        导致中文字符变成Latin-1范围内的字符组合。
        例如："知乎知学堂" → "ÖªºõÖªÑ§ÌÃ"

        修复策略：
        1. 检测文本中是否存在典型的Latin-1乱码模式（连续的Latin-1扩展字符）
        2. 将疑似乱码片段尝试从Latin-1编码回字节，再用GBK解码
        3. 如果GBK解码成功且结果为合法中文，则替换

        注意：此方法仅能修复纯Latin-1乱码（如Öªºõ），无法修复混合ASCII的乱码（如wåNNwå[fX）。
        根本解决方案是安装pymupdf: pip install pymupdf
        """
        latin1_garbled_pattern = re.compile(
            r'[\u00a0-\u00ff]{2,}',
        )

        if not latin1_garbled_pattern.search(text):
            return text

        def try_fix_segment(match):
            segment = match.group(0)
            try:
                raw_bytes = segment.encode("latin-1")
                decoded = raw_bytes.decode("gbk")
                chinese_chars = sum(
                    1 for c in decoded
                    if '\u4e00' <= c <= '\u9fff' or '\u3000' <= c <= '\u303f'
                )
                if chinese_chars / max(len(decoded), 1) > 0.5:
                    return decoded
                return segment
            except (UnicodeDecodeError, UnicodeEncodeError):
                return segment

        result = latin1_garbled_pattern.sub(try_fix_segment, text)
        return result

    def _parse_pdf(self, file_path: str) -> str:
        try:
            import pymupdf
            doc = pymupdf.open(file_path)
            texts = []
            for page in doc:
                page_text = page.get_text("text")
                if page_text:
                    texts.append(page_text)
            doc.close()
            return "\n\n".join(texts)
        except ImportError:
            logger.warning("pymupdf not installed, fallback to PyPDF2 (may produce garbled text for CJK fonts)")
            try:
                from PyPDF2 import PdfReader
                reader = PdfReader(file_path)
                texts = []
                for page in reader.pages:
                    page_text = page.extract_text()
                    if page_text:
                        texts.append(page_text)
                result = "\n\n".join(texts)
                if DocumentProcessor._has_latin1_garbled(result):
                    logger.warning(
                        "PyPDF2 produced garbled text for %s (CJK font encoding not supported). "
                        "Install pymupdf for correct CJK text extraction: pip install pymupdf",
                        file_path,
                    )
                return result
            except ImportError:
                logger.warning("pymupdf and PyPDF2 both not installed")
                return ""

    @staticmethod
    def _has_latin1_garbled(text: str) -> bool:
        """检测文本中是否存在PyPDF2产生的Latin-1乱码模式"""
        latin1_extended_count = sum(1 for c in text if '\u00c0' <= c <= '\u00ff')
        total_chars = len(text)
        if total_chars == 0:
            return False
        ratio = latin1_extended_count / total_chars
        return ratio > 0.05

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
            try:
                texts = []
                for sheet in wb.worksheets:
                    for row in sheet.iter_rows(values_only=True):
                        row_text = " | ".join(str(cell) for cell in row if cell is not None)
                        if row_text.strip():
                            texts.append(row_text)
                return "\n".join(texts)
            finally:
                wb.close()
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
