"""
高级文档解析引擎 - 集成MinerU和Unstructured.io

解析引擎架构：
    AdvancedDocumentParser作为统一入口，根据配置选择解析引擎。
    每个引擎实现DocumentParserInterface接口，确保可替换性。

引擎优先级策略：
    1. 优先使用MinerU（对中文PDF和复杂排版效果最佳）
    2. 其次使用Unstructured.io（对多格式支持最全面）
    3. 最后回退到内置基础解析器

MinerU优势：
    - 基于PaddleOCR，中文识别精度高
    - 支持表格、公式、图片的精确提取
    - 保留文档原始排版结构

Unstructured.io优势：
    - 支持20+文档格式
    - 自动检测文档分区（标题、正文、列表、表格等）
    - 提供多种分块策略
"""

import os
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from app.utils.logger import logger
from app.utils.helpers import generate_hash


class DocumentParserInterface(ABC):
    """文档解析器接口 - 所有解析引擎必须实现此接口"""

    @abstractmethod
    def is_available(self) -> bool:
        """检查解析引擎是否可用（依赖是否已安装）"""
        pass

    @abstractmethod
    def parse(self, file_path: str, file_type: Optional[str] = None) -> Dict[str, Any]:
        """
        解析文档

        Args:
            file_path: 文件路径
            file_type: 文件类型

        Returns:
            {
                "text": "提取的文本内容",
                "metadata": {"file_path": ..., "file_type": ..., ...},
                "sections": [{"type": "title/text/table/list", "content": "...", "page": 1}],
                "tables": [{"rows": [...], "caption": "..."}],
                "images": [{"page": 1, "description": "..."}],
            }
        """
        pass

    @abstractmethod
    def supported_types(self) -> List[str]:
        """返回此引擎支持的文件类型列表"""
        pass


class MinerUParser(DocumentParserInterface):
    """
    MinerU解析引擎

    MinerU（原PDF-Extract-Kit）是基于深度学习的文档解析工具，
    特别擅长处理中文PDF文档，能精确提取表格、公式和图片。

    安装方式：pip install magic-pdf[full]
    """

    def is_available(self) -> bool:
        try:
            import magic_pdf
            return True
        except ImportError:
            return False

    def supported_types(self) -> List[str]:
        return ["pdf"]

    def parse(self, file_path: str, file_type: Optional[str] = None) -> Dict[str, Any]:
        """
        使用MinerU解析PDF文档

        MinerU解析流程：
        1. 加载PDF文件
        2. 布局检测（识别标题、正文、表格、图片区域）
        3. OCR识别（对扫描件进行文字识别）
        4. 结构化输出（按区域类型分别提取内容）
        """
        try:
            from magic_pdf.data.data_reader_writer import FileBasedDataReader, FileBasedDataWriter
            from magic_pdf.data.dataset import PymuDocDataset

            reader = FileBasedDataReader("")
            pdf_bytes = reader.read(file_path)

            ds = PymuDocDataset(pdf_bytes)

            if ds.classify() == "ocr":
                infer_result = ds.apply_ocr()
            else:
                infer_result = ds.apply()

            content_list = infer_result.get_content_list(
                FileBasedDataWriter(os.path.join(os.path.dirname(file_path), ".minercache")),
                os.path.basename(file_path).replace(".pdf", ""),
            )

            text_parts = []
            sections = []
            tables = []
            images = []

            for item in content_list:
                item_type = item.get("type", "text")
                item_text = item.get("text", "")
                item_page = item.get("page", 0)

                if item_type == "text" and item_text:
                    text_parts.append(item_text)
                    sections.append({
                        "type": "text",
                        "content": item_text,
                        "page": item_page,
                    })
                elif item_type == "title":
                    text_parts.append(item_text)
                    sections.append({
                        "type": "title",
                        "content": item_text,
                        "page": item_page,
                        "level": item.get("level", 1),
                    })
                elif item_type == "table":
                    table_data = item.get("table_body", item_text)
                    tables.append({
                        "rows": table_data if isinstance(table_data, list) else [],
                        "content": item_text,
                        "caption": item.get("table_caption", ""),
                        "page": item_page,
                    })
                    text_parts.append(item_text)
                    sections.append({
                        "type": "table",
                        "content": item_text,
                        "page": item_page,
                    })
                elif item_type == "image":
                    images.append({
                        "page": item_page,
                        "description": item.get("image_caption", ""),
                        "path": item.get("image_path", ""),
                    })

            full_text = "\n\n".join(text_parts)

            return {
                "text": full_text,
                "metadata": {
                    "file_path": file_path,
                    "file_type": "pdf",
                    "file_size": os.path.getsize(file_path),
                    "parser": "mineru",
                    "content_hash": generate_hash(full_text),
                },
                "sections": sections,
                "tables": tables,
                "images": images,
            }

        except Exception as e:
            logger.error("MinerU parsing failed for %s: %s", file_path, str(e))
            raise


class UnstructuredParser(DocumentParserInterface):
    """
    Unstructured.io解析引擎

    Unstructured.io是一个开源的文档预处理工具，支持20+文档格式，
    能自动检测文档分区并按类型分类提取内容。

    安装方式：pip install "unstructured[all-docs]"
    """

    def is_available(self) -> bool:
        try:
            import unstructured
            return True
        except ImportError:
            return False

    def supported_types(self) -> List[str]:
        return [
            "pdf", "docx", "doc", "pptx", "xlsx", "xls",
            "md", "txt", "csv", "html", "xml", "rtf", "odt",
        ]

    def parse(self, file_path: str, file_type: Optional[str] = None) -> Dict[str, Any]:
        """
        使用Unstructured.io解析文档

        解析流程：
        1. 根据文件扩展名自动选择分区策略
        2. 提取文档元素（标题、正文、列表、表格等）
        3. 按元素类型分类组织输出
        """
        try:
            from unstructured.partition.auto import partition

            elements = partition(filename=file_path)

            text_parts = []
            sections = []
            tables = []

            for element in elements:
                element_type = type(element).__name__
                element_text = str(element)

                if not element_text.strip():
                    continue

                text_parts.append(element_text)

                section_type = self._map_element_type(element_type)
                section = {
                    "type": section_type,
                    "content": element_text,
                }

                if hasattr(element, "metadata") and element.metadata:
                    if hasattr(element.metadata, "page_number") and element.metadata.page_number:
                        section["page"] = element.metadata.page_number
                    if hasattr(element.metadata, "coordinates") and element.metadata.coordinates:
                        section["coordinates"] = str(element.metadata.coordinates)

                if element_type == "Table":
                    table_html = ""
                    if hasattr(element, "metadata") and element.metadata:
                        if hasattr(element.metadata, "text_as_html"):
                            table_html = element.metadata.text_as_html or ""
                    tables.append({
                        "content": element_text,
                        "html": table_html,
                        "page": section.get("page", 0),
                    })

                sections.append(section)

            full_text = "\n\n".join(text_parts)

            return {
                "text": full_text,
                "metadata": {
                    "file_path": file_path,
                    "file_type": file_type or os.path.splitext(file_path)[1].lstrip("."),
                    "file_size": os.path.getsize(file_path),
                    "parser": "unstructured",
                    "content_hash": generate_hash(full_text),
                    "element_count": len(elements),
                },
                "sections": sections,
                "tables": tables,
                "images": [],
            }

        except Exception as e:
            logger.error("Unstructured parsing failed for %s: %s", file_path, str(e))
            raise

    @staticmethod
    def _map_element_type(element_type: str) -> str:
        """将Unstructured元素类型映射为统一的section类型"""
        type_mapping = {
            "Title": "title",
            "Header": "title",
            "NarrativeText": "text",
            "Text": "text",
            "ListItem": "list",
            "BulletedText": "list",
            "Table": "table",
            "PageBreak": "page_break",
            "Image": "image",
            "FigureCaption": "caption",
            "Address": "text",
            "EmailAddress": "text",
        }
        return type_mapping.get(element_type, "text")


class BuiltInParser(DocumentParserInterface):
    """
    内置基础解析器 - 使用已有的DocumentProcessor

    作为MinerU和Unstructured.io都不可用时的回退方案。
    """

    def is_available(self) -> bool:
        return True

    def supported_types(self) -> List[str]:
        return ["pdf", "docx", "doc", "xlsx", "xls", "md", "txt", "csv"]

    def parse(self, file_path: str, file_type: Optional[str] = None) -> Dict[str, Any]:
        from app.core.document_processor import DocumentProcessor

        processor = DocumentProcessor.get_instance()
        result = processor.parse_document(file_path, file_type)

        return {
            "text": result["text"],
            "metadata": {
                **result["metadata"],
                "parser": "builtin",
            },
            "sections": [{"type": "text", "content": result["text"]}],
            "tables": [],
            "images": [],
        }


class AdvancedDocumentParser:
    """
    高级文档解析器 - 统一入口

    职责：
    1. 管理解析引擎的注册和选择
    2. 根据文件类型和引擎可用性自动选择最佳解析器
    3. 支持强制指定解析引擎
    4. 提供解析结果的统一格式化

    使用示例：
        parser = AdvancedDocumentParser()
        result = parser.parse("/path/to/doc.pdf")
        result = parser.parse("/path/to/doc.pdf", engine="unstructured")
    """

    def __init__(self):
        self._engines: Dict[str, DocumentParserInterface] = {}
        self._priority: List[str] = []
        self._register_default_engines()

    def _register_default_engines(self):
        """注册默认解析引擎并设置优先级"""
        engines = [
            ("mineru", MinerUParser()),
            ("unstructured", UnstructuredParser()),
            ("builtin", BuiltInParser()),
        ]

        for name, engine in engines:
            self._engines[name] = engine
            if engine.is_available():
                self._priority.append(name)
                logger.info("Document parser engine registered: %s (available)", name)
            else:
                logger.info("Document parser engine skipped: %s (not available)", name)

        if not self._priority:
            self._priority.append("builtin")
            logger.warning("No advanced parser available, using builtin parser only")

    def register_engine(self, name: str, engine: DocumentParserInterface, priority: int = -1):
        """
        注册自定义解析引擎

        Args:
            name: 引擎名称
            engine: 解析器实例
            priority: 优先级位置，-1表示最低
        """
        self._engines[name] = engine
        if priority == -1:
            self._priority.append(name)
        else:
            self._priority.insert(priority, name)

    def parse(
        self,
        file_path: str,
        file_type: Optional[str] = None,
        engine: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        解析文档

        Args:
            file_path: 文件路径
            file_type: 文件类型（None时自动检测）
            engine: 强制使用的引擎名称（None时自动选择）

        Returns:
            统一格式的解析结果
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        if file_type is None:
            _, ext = os.path.splitext(file_path)
            file_type = ext.lstrip(".").lower()

        if engine:
            if engine not in self._engines:
                raise ValueError(f"Unknown parser engine: {engine}")
            parser = self._engines[engine]
            if not parser.is_available():
                raise RuntimeError(f"Parser engine '{engine}' is not available")
            if file_type not in parser.supported_types():
                raise ValueError(
                    f"Engine '{engine}' does not support file type '{file_type}'"
                )
            return parser.parse(file_path, file_type)

        for engine_name in self._priority:
            parser = self._engines[engine_name]
            if file_type in parser.supported_types():
                try:
                    result = parser.parse(file_path, file_type)
                    logger.info(
                        "Document parsed successfully: %s (engine: %s)",
                        os.path.basename(file_path),
                        engine_name,
                    )
                    return result
                except Exception as e:
                    logger.warning(
                        "Parser engine '%s' failed for %s: %s, trying next...",
                        engine_name,
                        os.path.basename(file_path),
                        str(e),
                    )
                    continue

        raise RuntimeError(
            f"No available parser engine for file type '{file_type}'"
        )

    def get_available_engines(self) -> List[Dict[str, Any]]:
        """获取所有可用引擎信息"""
        result = []
        for name, engine in self._engines.items():
            result.append({
                "name": name,
                "available": engine.is_available(),
                "supported_types": engine.supported_types(),
                "priority": self._priority.index(name) if name in self._priority else -1,
            })
        return result
