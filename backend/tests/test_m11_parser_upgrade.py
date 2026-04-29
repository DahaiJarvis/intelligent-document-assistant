"""
M1.1文档解析引擎升级 - 集成测试

测试范围：
1. 表格结构化提取器（TableStructureExtractor）
2. 公式提取器（EquationExtractor）
3. 跨页表格合并器（CrossPageTableMerger）
4. 层级化分块策略（by_hierarchical）
5. Paraformer语音识别集成（ParaformerTranscriber）
6. 音频转写服务升级（AudioTranscriptionService）
"""

import os
import tempfile
import pytest

from app.core.advanced_parser import (
    TableStructureExtractor,
    EquationExtractor,
    CrossPageTableMerger,
    MinerUParser,
    UnstructuredParser,
    BuiltInParser,
    AdvancedDocumentParser,
)
from app.core.document_processor import DocumentProcessor
from app.core.audio_service import AudioTranscriptionService, ParaformerTranscriber


class TestTableStructureExtractor:
    """表格结构化提取器测试"""

    def test_parse_pipe_delimited_table(self):
        table_text = "| 姓名 | 年龄 | 城市 |\n| --- | --- | --- |\n| 张三 | 25 | 北京 |\n| 李四 | 30 | 上海 |"
        result = TableStructureExtractor._parse_table_text(table_text)
        assert result["headers"] == ["姓名", "年龄", "城市"]
        assert len(result["rows"]) == 2
        assert result["rows"][0] == ["张三", "25", "北京"]
        assert result["rows"][1] == ["李四", "30", "上海"]
        assert result["col_count"] == 3

    def test_parse_tab_delimited_table(self):
        table_text = "姓名\t年龄\t城市\n张三\t25\t北京\n李四\t30\t上海"
        result = TableStructureExtractor._parse_table_text(table_text)
        assert result["headers"] == ["姓名", "年龄", "城市"]
        assert len(result["rows"]) == 2

    def test_parse_comma_delimited_table(self):
        table_text = "姓名,年龄,城市\n张三,25,北京\n李四,30,上海"
        result = TableStructureExtractor._parse_table_text(table_text)
        assert result["headers"] == ["姓名", "年龄", "城市"]
        assert len(result["rows"]) == 2

    def test_parse_table_body_list(self):
        table_item = {
            "table_body": [["姓名", "年龄"], ["张三", "25"], ["李四", "30"]],
            "text": "",
        }
        result = TableStructureExtractor.extract_table_structure(table_item)
        assert result["headers"] == ["姓名", "年龄"]
        assert len(result["rows"]) == 2

    def test_parse_empty_table(self):
        result = TableStructureExtractor._parse_table_text("")
        assert result["headers"] == []
        assert result["rows"] == []
        assert result["row_count"] == 0

    def test_detect_merged_cells(self):
        rows = [
            ["姓名", "年龄", "城市"],
            ["张三", "", "北京"],
            ["李四", "30", ""],
        ]
        merged = TableStructureExtractor._detect_merged_cells(rows)
        assert len(merged) >= 1
        has_colspan = any(m["type"] == "colspan" for m in merged)
        assert has_colspan

    def test_separator_row_filtered(self):
        table_text = "| A | B |\n| --- | --- |\n| 1 | 2 |"
        result = TableStructureExtractor._parse_table_text(table_text)
        assert len(result["headers"]) == 2
        assert result["headers"] == ["A", "B"]
        assert len(result["rows"]) == 1

    def test_column_padding(self):
        rows = [["A", "B", "C"], ["1", "2"]]
        result = TableStructureExtractor._parse_table_body(rows, "")
        assert len(result["rows"][0]) == 3
        assert result["rows"][0][2] == ""

    def test_extract_table_structure_fallback_to_text(self):
        table_item = {
            "table_body": [],
            "text": "| A | B |\n| 1 | 2 |",
        }
        result = TableStructureExtractor.extract_table_structure(table_item)
        assert result["headers"] == ["A", "B"]


class TestEquationExtractor:
    """公式提取器测试"""

    def test_extract_display_equation_bracket(self):
        content_list = [
            {"type": "equation", "text": "E = mc^2", "page": 1},
        ]
        equations = EquationExtractor.extract_equations(content_list)
        assert len(equations) == 1
        assert equations[0]["latex"] == "E = mc^2"
        assert equations[0]["is_inline"] is False

    def test_extract_inline_equation_dollar(self):
        content_list = [
            {"type": "text", "text": "计算 $x^2 + y^2 = r^2$ 的结果", "page": 1},
        ]
        equations = EquationExtractor.extract_equations(content_list)
        assert len(equations) >= 1
        found = any("x^2" in eq["latex"] for eq in equations)
        assert found

    def test_extract_double_dollar_equation(self):
        content_list = [
            {"type": "text", "text": "公式如下：\n$$\\int_0^1 x dx$$\n结果如上", "page": 1},
        ]
        equations = EquationExtractor.extract_equations(content_list)
        assert len(equations) >= 1

    def test_clean_latex_removes_label(self):
        latex = "\\frac{1}{2} \\label{eq:1}"
        cleaned = EquationExtractor._clean_latex(latex)
        assert "\\label" not in cleaned
        assert "\\frac{1}{2}" in cleaned

    def test_clean_latex_removes_tag(self):
        latex = "E = mc^2 \\tag{1}"
        cleaned = EquationExtractor._clean_latex(latex)
        assert "\\tag" not in cleaned

    def test_empty_content_list(self):
        equations = EquationExtractor.extract_equations([])
        assert equations == []


class TestCrossPageTableMerger:
    """跨页表格合并器测试"""

    def test_merge_two_tables_same_headers(self):
        tables = [
            {
                "headers": ["姓名", "年龄"],
                "rows": [["张三", "25"]],
                "merged_cells": [],
                "row_count": 2,
                "col_count": 2,
                "page": 1,
                "caption": "",
                "content": "",
            },
            {
                "headers": ["姓名", "年龄"],
                "rows": [["李四", "30"]],
                "merged_cells": [],
                "row_count": 2,
                "col_count": 2,
                "page": 2,
                "caption": "",
                "content": "",
            },
        ]
        result = CrossPageTableMerger.merge_cross_page_tables(tables, [])
        assert len(result) == 1
        assert result[0]["is_cross_page"] is True
        assert result[0]["source_pages"] == [1, 2]
        assert len(result[0]["rows"]) == 2

    def test_no_merge_different_headers(self):
        tables = [
            {
                "headers": ["姓名", "年龄"],
                "rows": [["张三", "25"]],
                "merged_cells": [],
                "row_count": 2,
                "col_count": 2,
                "page": 1,
                "caption": "",
                "content": "",
            },
            {
                "headers": ["产品", "价格"],
                "rows": [["手机", "5000"]],
                "merged_cells": [],
                "row_count": 2,
                "col_count": 2,
                "page": 2,
                "caption": "",
                "content": "",
            },
        ]
        result = CrossPageTableMerger.merge_cross_page_tables(tables, [])
        assert len(result) == 2

    def test_merge_with_duplicate_header_row(self):
        tables = [
            {
                "headers": ["姓名", "年龄"],
                "rows": [["张三", "25"]],
                "merged_cells": [],
                "row_count": 2,
                "col_count": 2,
                "page": 1,
                "caption": "",
                "content": "",
            },
            {
                "headers": ["姓名", "年龄"],
                "rows": [["姓名", "年龄"], ["李四", "30"]],
                "merged_cells": [],
                "row_count": 3,
                "col_count": 2,
                "page": 2,
                "caption": "",
                "content": "",
            },
        ]
        result = CrossPageTableMerger.merge_cross_page_tables(tables, [])
        assert len(result) == 1
        assert len(result[0]["rows"]) == 2

    def test_single_table_no_merge(self):
        tables = [
            {
                "headers": ["A"],
                "rows": [["1"]],
                "merged_cells": [],
                "row_count": 2,
                "col_count": 1,
                "page": 1,
                "caption": "",
                "content": "",
            },
        ]
        result = CrossPageTableMerger.merge_cross_page_tables(tables, [])
        assert len(result) == 1

    def test_same_caption_merges(self):
        tables = [
            {
                "headers": [],
                "rows": [["1"]],
                "merged_cells": [],
                "row_count": 1,
                "col_count": 1,
                "page": 1,
                "caption": "表1 销售数据",
                "content": "",
            },
            {
                "headers": [],
                "rows": [["2"]],
                "merged_cells": [],
                "row_count": 1,
                "col_count": 1,
                "page": 2,
                "caption": "表1 销售数据",
                "content": "",
            },
        ]
        result = CrossPageTableMerger.merge_cross_page_tables(tables, [])
        assert len(result) == 1

    def test_header_similarity_computation(self):
        headers_a = ["姓名", "年龄", "城市"]
        headers_b = ["姓名", "年龄", "地址"]
        similarity = CrossPageTableMerger._compute_header_similarity(headers_a, headers_b)
        assert 0.0 < similarity < 1.0

    def test_header_similarity_identical(self):
        headers = ["姓名", "年龄"]
        similarity = CrossPageTableMerger._compute_header_similarity(headers, headers)
        assert similarity == 1.0

    def test_page_gap_too_large(self):
        tables = [
            {
                "headers": ["A", "B"],
                "rows": [["1", "2"]],
                "merged_cells": [],
                "row_count": 2,
                "col_count": 2,
                "page": 1,
                "caption": "",
                "content": "",
            },
            {
                "headers": ["A", "B"],
                "rows": [["3", "4"]],
                "merged_cells": [],
                "row_count": 2,
                "col_count": 2,
                "page": 5,
                "caption": "",
                "content": "",
            },
        ]
        result = CrossPageTableMerger.merge_cross_page_tables(tables, [])
        assert len(result) == 2


class TestHierarchicalChunking:
    """层级化分块策略测试"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.processor = DocumentProcessor()
        self.processor.initialize()

    def test_hierarchical_chunking_with_markdown_titles(self):
        text = (
            "# 第一章 概述\n\n这是概述的内容，包含一些基本信息。\n\n"
            "## 1.1 背景\n\n背景描述内容。\n\n"
            "# 第二章 方法\n\n方法描述内容，包含详细的技术方案。"
        )
        chunks = self.processor.chunk_text(
            text, strategy="by_hierarchical", chunk_size=500
        )
        assert len(chunks) >= 2
        for chunk in chunks:
            assert "content" in chunk
            assert "level" in chunk["metadata"]
            assert "chapter_title" in chunk["metadata"]

    def test_hierarchical_chunking_with_chinese_chapters(self):
        text = (
            "第一章 项目概述\n\n这是项目概述的内容。\n\n"
            "第二章 技术方案\n\n技术方案的详细描述，包含多个方面的内容。"
        )
        chunks = self.processor.chunk_text(
            text, strategy="by_hierarchical", chunk_size=500
        )
        assert len(chunks) >= 1

    def test_hierarchical_chunking_with_sections(self):
        sections = [
            {"type": "title", "content": "第一章 概述", "page": 1, "level": 1},
            {"type": "text", "content": "这是概述的内容。", "page": 1},
            {"type": "title", "content": "1.1 背景", "page": 1, "level": 2},
            {"type": "text", "content": "背景描述内容。", "page": 1},
        ]
        text = "第一章 概述\n\n这是概述的内容。\n\n1.1 背景\n\n背景描述内容。"
        chunks = self.processor.chunk_text(
            text, strategy="by_hierarchical", chunk_size=500, sections=sections
        )
        assert len(chunks) >= 1
        for chunk in chunks:
            assert "level" in chunk["metadata"]

    def test_hierarchical_chunking_long_chapter_split(self):
        long_paragraph = "这是一段很长的内容。" * 100
        text = f"# 第一章\n\n{long_paragraph}"
        chunks = self.processor.chunk_text(
            text, strategy="by_hierarchical", chunk_size=200
        )
        assert len(chunks) > 1

    def test_hierarchical_chunking_preserves_structure(self):
        text = (
            "# 第一章\n\n第一段内容。\n\n第二段内容。\n\n"
            "# 第二章\n\n第二章内容。"
        )
        chunks = self.processor.chunk_text(
            text, strategy="by_hierarchical", chunk_size=500
        )
        chapter_titles = set()
        for chunk in chunks:
            if chunk["metadata"].get("chapter_title"):
                chapter_titles.add(chunk["metadata"]["chapter_title"])
        assert len(chapter_titles) >= 2

    def test_hierarchical_chunking_empty_text(self):
        chunks = self.processor.chunk_text("", strategy="by_hierarchical")
        assert chunks == []

    def test_hierarchical_chunking_no_titles(self):
        text = "这是没有标题的纯文本内容。包含多个句子。"
        chunks = self.processor.chunk_text(
            text, strategy="by_hierarchical", chunk_size=500
        )
        assert len(chunks) >= 1

    def test_detect_title_level_markdown(self):
        assert DocumentProcessor._detect_title_level("# 一级标题") == 1
        assert DocumentProcessor._detect_title_level("## 二级标题") == 2
        assert DocumentProcessor._detect_title_level("### 三级标题") == 3

    def test_detect_title_level_chinese(self):
        assert DocumentProcessor._detect_title_level("第一章 概述") == 1
        assert DocumentProcessor._detect_title_level("第二节 背景") == 2
        assert DocumentProcessor._detect_title_level("一、项目背景") == 2
        assert DocumentProcessor._detect_title_level("1. 基本概念") == 3

    def test_hierarchical_from_sections_groups_correctly(self):
        sections = [
            {"type": "title", "content": "第一章", "level": 1},
            {"type": "text", "content": "内容1"},
            {"type": "title", "content": "第二章", "level": 1},
            {"type": "text", "content": "内容2"},
        ]
        chapters = self.processor._group_sections_into_chapters(sections)
        assert len(chapters) == 2
        assert chapters[0]["title"] == "第一章"
        assert chapters[1]["title"] == "第二章"

    def test_hierarchical_from_sections_with_table(self):
        sections = [
            {"type": "title", "content": "第一章", "level": 1},
            {"type": "text", "content": "文本内容"},
            {"type": "table", "content": "表格内容"},
            {"type": "equation", "content": "E=mc^2"},
        ]
        chapters = self.processor._group_sections_into_chapters(sections)
        assert len(chapters) == 1
        assert len(chapters[0]["sections"]) == 4


class TestAdvancedDocumentParser:
    """高级文档解析器测试"""

    def test_builtin_parser_available(self):
        parser = BuiltInParser()
        assert parser.is_available() is True

    def test_builtin_parser_supported_types(self):
        parser = BuiltInParser()
        assert "pdf" in parser.supported_types()
        assert "docx" in parser.supported_types()
        assert "txt" in parser.supported_types()

    def test_builtin_parser_parse_text(self):
        parser = BuiltInParser()
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("测试内容")
            f.flush()
            result = parser.parse(f.name, "txt")
            assert "text" in result
            assert "测试内容" in result["text"]
            assert result["metadata"]["parser"] == "builtin"
            assert "equations" in result
        os.unlink(f.name)

    def test_advanced_parser_init(self):
        parser = AdvancedDocumentParser()
        engines = parser.get_available_engines()
        assert len(engines) >= 1
        builtin_found = any(e["name"] == "builtin" for e in engines)
        assert builtin_found is True

    def test_advanced_parser_parse_nonexistent_file(self):
        parser = AdvancedDocumentParser()
        with pytest.raises(FileNotFoundError):
            parser.parse("/nonexistent/file.txt")

    def test_advanced_parser_unknown_engine(self):
        parser = AdvancedDocumentParser()
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("test")
            f.flush()
            with pytest.raises(ValueError, match="Unknown parser engine"):
                parser.parse(f.name, engine="nonexistent")
        os.unlink(f.name)

    def test_advanced_parser_builtin_fallback(self):
        parser = AdvancedDocumentParser()
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("回退测试内容")
            f.flush()
            result = parser.parse(f.name, engine="builtin")
            assert result["metadata"]["parser"] == "builtin"
        os.unlink(f.name)


class TestAudioTranscriptionService:
    """音频转写服务测试"""

    def test_service_initialization(self):
        service = AudioTranscriptionService()
        service.initialize()
        assert service._whisper_model is not None

    def test_supported_formats(self):
        assert "mp3" in AudioTranscriptionService.SUPPORTED_FORMATS
        assert "wav" in AudioTranscriptionService.SUPPORTED_FORMATS
        assert "m4a" in AudioTranscriptionService.SUPPORTED_FORMATS

    def test_get_audio_format(self):
        assert AudioTranscriptionService.get_audio_format("test.mp3") == "mp3"
        assert AudioTranscriptionService.get_audio_format("test.wav") == "wav"
        assert AudioTranscriptionService.get_audio_format("test.xyz") == ""

    def test_transcribe_nonexistent_file(self):
        service = AudioTranscriptionService()
        service.initialize()
        result = service.transcribe("/nonexistent/file.mp3")
        assert result["success"] is False
        assert "不存在" in result["error"]

    def test_transcribe_unsupported_format(self):
        service = AudioTranscriptionService()
        service.initialize()
        with tempfile.NamedTemporaryFile(suffix=".xyz", delete=False) as f:
            f.write(b"test")
        result = service.transcribe(f.name)
        assert result["success"] is False
        assert "不支持" in result["error"]
        os.unlink(f.name)

    def test_chinese_language_codes(self):
        assert "zh" in AudioTranscriptionService.CHINESE_LANGUAGE_CODES
        assert "zh-CN" in AudioTranscriptionService.CHINESE_LANGUAGE_CODES
        assert "en" not in AudioTranscriptionService.CHINESE_LANGUAGE_CODES

    def test_paraformer_availability_check(self):
        available = ParaformerTranscriber.is_available()
        assert isinstance(available, bool)

    def test_get_available_engines(self):
        service = AudioTranscriptionService()
        service.initialize()
        engines = service.get_available_engines()
        assert len(engines) >= 1
        engine_names = [e["name"] for e in engines]
        assert "paraformer" in engine_names
        assert "whisper-api" in engine_names


class TestMinerUParserStructure:
    """MinerU解析器结构测试（不依赖MinerU安装）"""

    def test_mineru_parser_supported_types(self):
        parser = MinerUParser()
        assert parser.supported_types() == ["pdf"]

    def test_mineru_parser_availability(self):
        parser = MinerUParser()
        available = parser.is_available()
        assert isinstance(available, bool)

    def test_unstructured_parser_supported_types(self):
        parser = UnstructuredParser()
        types = parser.supported_types()
        assert "pdf" in types
        assert "docx" in types
        assert "md" in types

    def test_unstructured_parser_availability(self):
        parser = UnstructuredParser()
        available = parser.is_available()
        assert isinstance(available, bool)

    def test_unstructured_map_element_type(self):
        assert UnstructuredParser._map_element_type("Title") == "title"
        assert UnstructuredParser._map_element_type("Table") == "table"
        assert UnstructuredParser._map_element_type("ListItem") == "list"
        assert UnstructuredParser._map_element_type("Unknown") == "text"
