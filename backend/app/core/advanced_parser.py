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

import copy
import os
import re
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple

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
                "sections": [{"type": "title/text/table/list/equation", "content": "...", "page": 1}],
                "tables": [{"rows": [...], "caption": "...", "page": 1}],
                "images": [{"page": 1, "description": "..."}],
                "equations": [{"latex": "...", "page": 1}],
            }
        """
        pass

    @abstractmethod
    def supported_types(self) -> List[str]:
        """返回此引擎支持的文件类型列表"""
        pass


class TableStructureExtractor:
    """
    表格结构化提取器

    负责从MinerU原始输出中提取表格的结构化信息，包括：
    - 行列解析：将表格文本解析为二维数组
    - 合并单元格识别：检测跨行/跨列的合并单元格
    - 表格标题提取：识别表格上方的标题行
    """

    @staticmethod
    def extract_table_structure(table_item: Dict[str, Any]) -> Dict[str, Any]:
        """
        从MinerU表格项中提取结构化表格数据

        Args:
            table_item: MinerU输出的表格项，包含table_body和text

        Returns:
            结构化表格数据，包含headers、rows、merged_cells等
        """
        table_body = table_item.get("table_body", [])
        table_text = table_item.get("text", "")

        if table_body and isinstance(table_body, list) and len(table_body) > 0:
            return TableStructureExtractor._parse_table_body(table_body, table_text)

        if table_text:
            return TableStructureExtractor._parse_table_text(table_text)

        return {
            "headers": [],
            "rows": [],
            "merged_cells": [],
            "row_count": 0,
            "col_count": 0,
        }

    @staticmethod
    def _parse_table_body(table_body: List, table_text: str) -> Dict[str, Any]:
        """
        解析MinerU返回的table_body结构

        MinerU的table_body通常是二维列表，每个元素是单元格文本。
        """
        rows = []
        for row in table_body:
            if isinstance(row, list):
                row_cells = []
                for cell in row:
                    cell_text = str(cell).strip() if cell is not None else ""
                    row_cells.append(cell_text)
                rows.append(row_cells)
            elif isinstance(row, str):
                cells = [c.strip() for c in row.split("|") if c.strip()]
                if cells:
                    rows.append(cells)

        if not rows:
            return TableStructureExtractor._parse_table_text(table_text)

        headers = rows[0] if rows else []
        data_rows = rows[1:] if len(rows) > 1 else []

        max_cols = max(len(r) for r in rows) if rows else 0
        for row in data_rows:
            while len(row) < max_cols:
                row.append("")

        merged_cells = TableStructureExtractor._detect_merged_cells(rows)

        return {
            "headers": headers,
            "rows": data_rows,
            "merged_cells": merged_cells,
            "row_count": len(rows),
            "col_count": max_cols,
        }

    @staticmethod
    def _parse_table_text(table_text: str) -> Dict[str, Any]:
        """
        从纯文本表格中解析结构

        支持以下格式：
        - 管道符分隔：| col1 | col2 |
        - 制表符分隔：col1\\tcol2
        - 逗号分隔：col1,col2
        """
        if not table_text or not table_text.strip():
            return {
                "headers": [],
                "rows": [],
                "merged_cells": [],
                "row_count": 0,
                "col_count": 0,
            }

        lines = [line.strip() for line in table_text.strip().split("\n") if line.strip()]

        rows = []
        delimiter = TableStructureExtractor._detect_delimiter(lines)
        for line in lines:
            if delimiter == "|":
                cells = [c.strip() for c in line.split("|") if c.strip()]
            elif delimiter == "\t":
                cells = [c.strip() for c in line.split("\t")]
            else:
                cells = [c.strip() for c in line.split(delimiter)]

            if TableStructureExtractor._is_separator_row(cells):
                continue

            if cells:
                rows.append(cells)

        if not rows:
            return {
                "headers": [],
                "rows": [],
                "merged_cells": [],
                "row_count": 0,
                "col_count": 0,
            }

        headers = rows[0]
        data_rows = rows[1:] if len(rows) > 1 else []

        max_cols = max(len(r) for r in rows) if rows else 0
        for row in data_rows:
            while len(row) < max_cols:
                row.append("")

        merged_cells = TableStructureExtractor._detect_merged_cells(rows)

        return {
            "headers": headers,
            "rows": data_rows,
            "merged_cells": merged_cells,
            "row_count": len(rows),
            "col_count": max_cols,
        }

    @staticmethod
    def _detect_delimiter(lines: List[str]) -> str:
        """自动检测表格分隔符"""
        if not lines:
            return "|"

        sample = lines[0]
        pipe_count = sample.count("|")
        tab_count = sample.count("\t")
        comma_count = sample.count(",")

        if pipe_count >= 2:
            return "|"
        if tab_count >= 2:
            return "\t"
        if comma_count >= 2:
            return ","

        return "|"

    @staticmethod
    def _is_separator_row(cells: List[str]) -> bool:
        """检测是否为Markdown表格分隔行（如 ---|---|---）"""
        if not cells:
            return False
        separator_pattern = re.compile(r"^[-:]+$")
        return all(separator_pattern.match(c) for c in cells if c.strip())

    @staticmethod
    def _detect_merged_cells(rows: List[List[str]]) -> List[Dict[str, Any]]:
        """
        检测合并单元格

        通过检测空单元格模式来推断可能的合并单元格。
        连续的空单元格可能表示与左侧或上方单元格合并。
        """
        merged_cells = []
        if not rows:
            return merged_cells

        for row_idx, row in enumerate(rows):
            col_idx = 0
            while col_idx < len(row):
                cell = row[col_idx]
                if not cell.strip() and col_idx > 0:
                    span_start = col_idx
                    while span_start < len(row) and not row[span_start].strip():
                        span_start += 1
                    span_cols = span_start - col_idx
                    if span_cols > 0:
                        merged_cells.append({
                            "row": row_idx,
                            "col": col_idx,
                            "rowspan": 1,
                            "colspan": span_cols,
                            "type": "colspan",
                        })
                    col_idx = span_start
                else:
                    col_idx += 1

        return merged_cells


class EquationExtractor:
    """
    公式提取器

    负责从文档内容中识别和提取数学公式，支持：
    - LaTeX公式识别：从MinerU输出中提取LaTeX格式公式
    - 行内公式与独立公式区分
    - 公式语义理解辅助
    """

    LATEX_PATTERNS = [
        re.compile(r"\\\[(.+?)\\\]", re.DOTALL),
        re.compile(r"\$\$(.+?)\$\$", re.DOTALL),
        re.compile(r"\\\((.+?)\\\)", re.DOTALL),
        re.compile(r"\$(.+?)\$", re.DOTALL),
    ]

    BLOCK_KEYWORDS = {"equation", "formula", "公式", "式"}

    @staticmethod
    def extract_equations(content_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        从MinerU内容列表中提取公式

        Args:
            content_list: MinerU解析输出的内容项列表

        Returns:
            公式列表，每项包含latex、page、is_inline等信息
        """
        equations = []

        for item in content_list:
            item_type = item.get("type", "")
            item_text = item.get("text", "")
            item_page = item.get("page", 0)

            if item_type == "equation" and item_text:
                equations.append({
                    "latex": EquationExtractor._clean_latex(item_text),
                    "page": item_page,
                    "is_inline": False,
                    "raw_text": item_text,
                })
                continue

            if item_text:
                inline_eqs = EquationExtractor._extract_inline_equations(item_text, item_page)
                equations.extend(inline_eqs)

        return equations

    @staticmethod
    def _extract_inline_equations(text: str, page: int) -> List[Dict[str, Any]]:
        """从文本中提取行内公式"""
        equations = []

        for pattern in EquationExtractor.LATEX_PATTERNS:
            matches = pattern.findall(text)
            for match in matches:
                latex = match.strip()
                if latex and len(latex) > 1:
                    is_inline = pattern.pattern.startswith(r"\$(") or pattern.pattern.startswith(r"\\\(")
                    equations.append({
                        "latex": EquationExtractor._clean_latex(latex),
                        "page": page,
                        "is_inline": is_inline,
                        "raw_text": match,
                    })

        return equations

    @staticmethod
    def _clean_latex(latex: str) -> str:
        """清洗LaTeX公式，移除多余空白和无效字符"""
        latex = re.sub(r"\s+", " ", latex).strip()
        latex = re.sub(r"\\label\{[^}]*\}", "", latex)
        latex = re.sub(r"\\tag\{[^}]*\}", "", latex)
        return latex.strip()


class CrossPageTableMerger:
    """
    跨页表格合并器

    检测PDF文档中跨页显示的表格，并自动合并为完整表格。

    检测策略：
    1. 表头重复模式：连续页面出现相同表头的表格视为跨页表格
    2. 表格标题关联：表格标题与后续页面表格的关联
    3. 位置连续性：表格在页面底部截断，下一页顶部出现同类表格

    合并策略：
    1. 保留首次出现的完整表头
    2. 去除重复表头行
    3. 按顺序拼接数据行
    4. 记录合并来源信息
    """

    HEADER_SIMILARITY_THRESHOLD = 0.7
    MAX_PAGE_GAP = 1

    @staticmethod
    def merge_cross_page_tables(
        tables: List[Dict[str, Any]],
        sections: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        合并跨页表格

        Args:
            tables: 原始表格列表，每个表格包含headers、rows、page等信息
            sections: 文档节列表，用于辅助判断表格上下文

        Returns:
            合并后的表格列表
        """
        if len(tables) <= 1:
            return tables

        sorted_tables = sorted(tables, key=lambda t: t.get("page", 0))

        merge_groups = CrossPageTableMerger._find_merge_groups(sorted_tables)

        if not merge_groups:
            return tables

        merged_tables = []
        merged_indices = set()

        for group in merge_groups:
            merged_table = CrossPageTableMerger._merge_table_group(
                [sorted_tables[i] for i in group]
            )
            merged_tables.append(merged_table)
            merged_indices.update(group)

        for i, table in enumerate(sorted_tables):
            if i not in merged_indices:
                merged_tables.append(table)

        merged_tables.sort(key=lambda t: t.get("page", 0))

        logger.info(
            "Cross-page table merge: %d tables merged into %d",
            len(tables),
            len(merged_tables),
        )

        return merged_tables

    @staticmethod
    def _find_merge_groups(sorted_tables: List[Dict[str, Any]]) -> List[List[int]]:
        """
        查找需要合并的表格组

        通过比较相邻页面的表格表头相似度，识别跨页表格。
        """
        groups = []
        current_group = [0]

        for i in range(1, len(sorted_tables)):
            prev_table = sorted_tables[i - 1]
            curr_table = sorted_tables[i]

            if i - 1 not in current_group:
                prev_table = sorted_tables[current_group[-1]] if current_group else sorted_tables[i - 1]

            prev_page = prev_table.get("page", 0)
            curr_page = curr_table.get("page", 0)

            if curr_page - prev_page > CrossPageTableMerger.MAX_PAGE_GAP:
                if len(current_group) > 1:
                    groups.append(current_group)
                current_group = [i]
                continue

            if CrossPageTableMerger._should_merge_tables(prev_table, curr_table):
                current_group.append(i)
            else:
                if len(current_group) > 1:
                    groups.append(current_group)
                current_group = [i]

        if len(current_group) > 1:
            groups.append(current_group)

        return groups

    @staticmethod
    def _should_merge_tables(table_a: Dict[str, Any], table_b: Dict[str, Any]) -> bool:
        """
        判断两个表格是否应该合并

        判断依据：
        1. 表头相似度超过阈值
        2. 列数相同
        3. 表格标题关联
        """
        headers_a = table_a.get("headers", [])
        headers_b = table_b.get("headers", [])

        if headers_a and headers_b:
            similarity = CrossPageTableMerger._compute_header_similarity(headers_a, headers_b)
            if similarity >= CrossPageTableMerger.HEADER_SIMILARITY_THRESHOLD:
                return True

        col_count_a = table_a.get("col_count", len(headers_a))
        col_count_b = table_b.get("col_count", len(headers_b))

        if col_count_a > 0 and col_count_b > 0 and col_count_a == col_count_b:
            if not headers_a or not headers_b:
                return True

        caption_a = table_a.get("caption", "")
        caption_b = table_b.get("caption", "")
        if caption_a and caption_b and caption_a == caption_b:
            return True

        return False

    @staticmethod
    def _compute_header_similarity(headers_a: List[str], headers_b: List[str]) -> float:
        """计算两个表头的相似度（基于Jaccard系数）"""
        if not headers_a or not headers_b:
            return 0.0

        set_a = set(h.strip().lower() for h in headers_a if h.strip())
        set_b = set(h.strip().lower() for h in headers_b if h.strip())

        if not set_a or not set_b:
            return 0.0

        intersection = set_a & set_b
        union = set_a | set_b

        return len(intersection) / len(union)

    @staticmethod
    def _merge_table_group(table_group: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        合并一组跨页表格

        保留首个表格的表头，去除后续表格的重复表头行，拼接所有数据行。
        """
        if not table_group:
            return {}

        first_table = table_group[0]
        merged_headers = list(first_table.get("headers", []))
        merged_rows = list(first_table.get("rows", []))
        merged_caption = first_table.get("caption", "")
        first_page = first_table.get("page", 0)
        source_pages = [first_page]

        for table in table_group[1:]:
            table_rows = list(table.get("rows", []))
            table_headers = table.get("headers", [])

            if CrossPageTableMerger._is_header_duplicate(merged_headers, table_headers):
                if table_rows and CrossPageTableMerger._row_matches_headers(
                    table_rows[0], table_headers
                ):
                    merged_rows.extend(table_rows[1:])
                else:
                    merged_rows.extend(table_rows)
            else:
                merged_rows.extend(table_rows)

            source_pages.append(table.get("page", 0))

            if not merged_caption and table.get("caption", ""):
                merged_caption = table["caption"]

        col_count = first_table.get("col_count", len(merged_headers))
        if not col_count and merged_rows:
            col_count = max(len(r) for r in merged_rows) if merged_rows else 0

        merged_table = {
            "headers": merged_headers,
            "rows": merged_rows,
            "merged_cells": first_table.get("merged_cells", []),
            "row_count": len(merged_headers) + len(merged_rows),
            "col_count": col_count,
            "caption": merged_caption,
            "page": first_page,
            "content": first_table.get("content", ""),
            "is_cross_page": True,
            "source_pages": source_pages,
        }

        return merged_table

    @staticmethod
    def _is_header_duplicate(
        existing_headers: List[str], new_headers: List[str]
    ) -> bool:
        """判断新表头是否与已有表头重复"""
        if not existing_headers or not new_headers:
            return False

        similarity = CrossPageTableMerger._compute_header_similarity(
            existing_headers, new_headers
        )
        return similarity >= CrossPageTableMerger.HEADER_SIMILARITY_THRESHOLD

    @staticmethod
    def _row_matches_headers(row: List[str], headers: List[str]) -> bool:
        """判断数据行是否与表头内容匹配（即该行是重复的表头行）"""
        if not row or not headers:
            return False

        row_set = set(c.strip().lower() for c in row if c.strip())
        header_set = set(h.strip().lower() for h in headers if h.strip())

        if not row_set or not header_set:
            return False

        intersection = row_set & header_set
        return len(intersection) / len(header_set) >= 0.5


class MinerUParser(DocumentParserInterface):
    """
    MinerU解析引擎

    MinerU（原PDF-Extract-Kit）是基于深度学习的文档解析工具，
    特别擅长处理中文PDF文档，能精确提取表格、公式和图片。

    升级特性：
    - 表格结构化提取：行列解析、合并单元格识别、表格标题关联
    - 公式识别与LaTeX提取：支持行内公式和独立公式
    - 跨页表格合并：自动检测并合并跨页表格
    - 层级化内容输出：保留文档结构层级信息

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
        2. 布局检测（识别标题、正文、表格、图片、公式区域）
        3. OCR识别（对扫描件进行文字识别）
        4. 结构化输出（按区域类型分别提取内容）
        5. 表格结构化提取（行列解析、合并单元格识别）
        6. 公式识别与LaTeX提取
        7. 跨页表格合并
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

            output_dir = os.path.join(os.path.dirname(file_path), ".minercache")
            content_list = infer_result.get_content_list(
                FileBasedDataWriter(output_dir),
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
                    table_structure = TableStructureExtractor.extract_table_structure(item)

                    table_entry = {
                        "content": item_text,
                        "caption": item.get("table_caption", ""),
                        "page": item_page,
                        "headers": table_structure["headers"],
                        "rows": table_structure["rows"],
                        "merged_cells": table_structure["merged_cells"],
                        "row_count": table_structure["row_count"],
                        "col_count": table_structure["col_count"],
                    }
                    tables.append(table_entry)

                    text_parts.append(item_text)
                    sections.append({
                        "type": "table",
                        "content": item_text,
                        "page": item_page,
                        "table_index": len(tables) - 1,
                    })
                elif item_type == "equation":
                    latex_text = EquationExtractor._clean_latex(item_text)
                    text_parts.append(latex_text)
                    sections.append({
                        "type": "equation",
                        "content": latex_text,
                        "page": item_page,
                        "latex": latex_text,
                        "is_inline": False,
                    })
                elif item_type == "image":
                    images.append({
                        "page": item_page,
                        "description": item.get("image_caption", ""),
                        "path": item.get("image_path", ""),
                    })
                    sections.append({
                        "type": "image",
                        "content": item.get("image_caption", ""),
                        "page": item_page,
                    })

            equations = EquationExtractor.extract_equations(content_list)

            tables = CrossPageTableMerger.merge_cross_page_tables(tables, sections)

            full_text = "\n\n".join(text_parts)

            return {
                "text": full_text,
                "metadata": {
                    "file_path": file_path,
                    "file_type": "pdf",
                    "file_size": os.path.getsize(file_path),
                    "parser": "mineru",
                    "content_hash": generate_hash(full_text),
                    "table_count": len(tables),
                    "equation_count": len(equations),
                    "image_count": len(images),
                },
                "sections": sections,
                "tables": tables,
                "images": images,
                "equations": equations,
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
        4. 表格结构化提取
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

                    table_structure = TableStructureExtractor._parse_table_text(element_text)

                    tables.append({
                        "content": element_text,
                        "html": table_html,
                        "page": section.get("page", 0),
                        "headers": table_structure["headers"],
                        "rows": table_structure["rows"],
                        "merged_cells": table_structure["merged_cells"],
                        "row_count": table_structure["row_count"],
                        "col_count": table_structure["col_count"],
                    })

                    section["table_index"] = len(tables) - 1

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
                    "table_count": len(tables),
                },
                "sections": sections,
                "tables": tables,
                "images": [],
                "equations": [],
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
    内置基础解析器 - 直接使用PyMuPDF/python-docx/openpyxl等库解析文档

    作为MinerU和Unstructured.io都不可用时的回退方案。
    不依赖DocumentProcessor，避免循环依赖风险。
    """

    def is_available(self) -> bool:
        return True

    def supported_types(self) -> List[str]:
        return ["pdf", "docx", "doc", "xlsx", "xls", "md", "txt", "csv"]

    def parse(self, file_path: str, file_type: Optional[str] = None) -> Dict[str, Any]:
        if file_type is None:
            _, ext = os.path.splitext(file_path)
            file_type = ext.lstrip(".").lower()

        parsers = {
            "pdf": self._parse_pdf,
            "docx": self._parse_docx,
            "doc": self._parse_docx,
            "xlsx": self._parse_xlsx,
            "xls": self._parse_xlsx,
            "md": self._parse_text,
            "txt": self._parse_text,
            "csv": self._parse_text,
        }

        parser = parsers.get(file_type, self._parse_text)
        text = parser(file_path)

        sections = []
        if text.strip():
            sections = [{"type": "text", "content": text, "page": 1}]

        return {
            "text": text,
            "metadata": {
                "file_path": file_path,
                "file_type": file_type,
                "parser": "builtin",
            },
            "sections": sections,
            "tables": [],
            "images": [],
            "equations": [],
        }

    @staticmethod
    def _parse_pdf(file_path: str) -> str:
        """使用PyMuPDF解析PDF文档"""
        try:
            import fitz
            doc = fitz.open(file_path)
            text_parts = []
            for page_num in range(len(doc)):
                page = doc.load_page(page_num)
                text_parts.append(page.get_text())
            doc.close()
            return "\n\n".join(text_parts)
        except ImportError:
            logger.warning("PyMuPDF not installed, PDF parsing unavailable")
            return ""
        except Exception as e:
            logger.error("PDF parsing failed: %s", str(e))
            return ""

    @staticmethod
    def _parse_docx(file_path: str) -> str:
        """使用python-docx解析Word文档"""
        try:
            from docx import Document
            doc = Document(file_path)
            paragraphs = [para.text for para in doc.paragraphs if para.text.strip()]
            return "\n\n".join(paragraphs)
        except ImportError:
            logger.warning("python-docx not installed, DOCX parsing unavailable")
            return ""
        except Exception as e:
            logger.error("DOCX parsing failed: %s", str(e))
            return ""

    @staticmethod
    def _parse_xlsx(file_path: str) -> str:
        """使用openpyxl解析Excel文档"""
        try:
            from openpyxl import load_workbook
            wb = load_workbook(file_path, read_only=True, data_only=True)
            text_parts = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                text_parts.append(f"[Sheet: {sheet_name}]")
                for row in ws.iter_rows(values_only=True):
                    cells = [str(cell) if cell is not None else "" for cell in row]
                    if any(cells):
                        text_parts.append("\t".join(cells))
            wb.close()
            return "\n".join(text_parts)
        except ImportError:
            logger.warning("openpyxl not installed, XLSX parsing unavailable")
            return ""
        except Exception as e:
            logger.error("XLSX parsing failed: %s", str(e))
            return ""

    @staticmethod
    def _parse_text(file_path: str) -> str:
        """解析纯文本文件（txt/md/csv）"""
        try:
            encodings = ["utf-8", "gbk", "gb2312", "latin-1"]
            for encoding in encodings:
                try:
                    with open(file_path, "r", encoding=encoding) as f:
                        return f.read()
                except UnicodeDecodeError:
                    continue
            return ""
        except Exception as e:
            logger.error("Text file parsing failed: %s", str(e))
            return ""


class AdvancedDocumentParser:
    """
    高级文档解析器 - 统一入口

    职责：
    1. 管理解析引擎的注册和选择
    2. 根据文件类型和引擎可用性自动选择最佳解析器
    3. 支持强制指定解析引擎
    4. 提供解析结果的统一格式化
    5. 跨页表格合并
    6. 公式提取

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

        install_hints = {
            "mineru": "pip install magic-pdf[full]",
            "unstructured": "pip install 'unstructured[all-docs]'",
        }

        for name, engine in engines:
            self._engines[name] = engine
            if engine.is_available():
                self._priority.append(name)
                logger.info("Document parser engine registered: %s (available)", name)
            else:
                hint = install_hints.get(name, "")
                if hint:
                    logger.info(
                        "Document parser engine skipped: %s (not available). Install: %s",
                        name, hint,
                    )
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
