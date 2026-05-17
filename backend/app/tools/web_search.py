"""
网络搜索工具模块

本模块实现Agent可调用的网络搜索工具，通过Tavily API搜索互联网获取实时信息。

使用场景：
- 用户询问实时信息（天气、新闻、股价等）
- 知识库无法回答的问题需要联网搜索

降级策略：
- 未配置TAVILY_API_KEY时自动降级为mock模式
- API调用失败时降级为mock模式
"""

import ast
import os
from typing import Any, Dict, List

from app.tools.base_tool import BaseTool
from app.utils.logger import logger


class WebSearchTool(BaseTool):
    """
    网络搜索工具 - 通过Tavily API搜索互联网获取实时信息

    当知识库无法回答用户问题时，Agent可调用此工具搜索互联网。
    使用Tavily Search API获取高质量搜索结果。
    未配置API Key时自动降级为mock模式。
    """

    def __init__(self):
        self._api_key = os.environ.get("TAVILY_API_KEY", "")
        self._use_mock = not bool(self._api_key)
        if self._use_mock:
            logger.warning("TAVILY_API_KEY not configured, WebSearchTool using mock mode")

    @property
    def name(self) -> str:
        return "web_search"

    @property
    def description(self) -> str:
        return "搜索互联网获取实时信息，适用于最新资讯、天气、新闻、实时数据等查询"

    def execute(self, **kwargs) -> Dict[str, Any]:
        query = kwargs.get("query", "")

        if not query:
            return {"success": False, "result": "搜索关键词不能为空", "error": "empty_query"}

        if self._use_mock:
            return self._mock_search(query)

        try:
            return self._tavily_search(query)
        except ImportError:
            logger.warning("tavily-python not installed, falling back to requests")
            return self._tavily_search_requests(query)
        except Exception as e:
            logger.error("Tavily search failed: %s, falling back to mock", str(e))
            return self._mock_search(query)

    def _tavily_search(self, query: str) -> Dict[str, Any]:
        from tavily import TavilyClient

        client = TavilyClient(api_key=self._api_key)
        response = client.search(
            query=query,
            search_depth="basic",
            max_results=5,
            include_answer=True,
        )

        results: List[Dict[str, str]] = []
        for item in response.get("results", []):
            results.append({
                "title": item.get("title", ""),
                "snippet": item.get("content", "")[:500],
                "url": item.get("url", ""),
                "source": item.get("url", "").split("/")[2] if "/" in item.get("url", "") else "",
            })

        answer = response.get("answer", "")

        return {
            "success": True,
            "result": {
                "query": query,
                "answer": answer,
                "total_results": len(results),
                "results": results,
            },
        }

    def _tavily_search_requests(self, query: str) -> Dict[str, Any]:
        import requests

        url = "https://api.tavily.com/search"
        payload = {
            "api_key": self._api_key,
            "query": query,
            "search_depth": "basic",
            "max_results": 5,
            "include_answer": True,
        }

        resp = requests.post(url, json=payload, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        results: List[Dict[str, str]] = []
        for item in data.get("results", []):
            results.append({
                "title": item.get("title", ""),
                "snippet": item.get("content", "")[:500],
                "url": item.get("url", ""),
                "source": item.get("url", "").split("/")[2] if "/" in item.get("url", "") else "",
            })

        answer = data.get("answer", "")

        return {
            "success": True,
            "result": {
                "query": query,
                "answer": answer,
                "total_results": len(results),
                "results": results,
            },
        }

    @staticmethod
    def _mock_search(query: str) -> Dict[str, Any]:
        return {
            "success": True,
            "result": {
                "query": query,
                "answer": "",
                "total_results": 3,
                "results": [
                    {
                        "title": f"关于'{query}'的最新资讯",
                        "snippet": f"这是关于'{query}'的搜索结果摘要，包含了相关的最新信息。（Mock模式，请配置TAVILY_API_KEY获取真实搜索结果）",
                        "url": "https://example.com",
                        "source": "example.com",
                    },
                    {
                        "title": f"{query} - 详细解读",
                        "snippet": f"对'{query}'的深度分析和解读，涵盖多个维度。（Mock模式）",
                        "url": "https://news.example.com",
                        "source": "news.example.com",
                    },
                    {
                        "title": f"{query}相关技术文档",
                        "snippet": f"关于'{query}'的技术文档和参考资料。（Mock模式）",
                        "url": "https://docs.example.com",
                        "source": "docs.example.com",
                    },
                ],
            },
        }


class CalculatorTool(BaseTool):
    """
    数学计算工具 - 执行数学表达式计算

    支持基本的四则运算和常用数学函数。
    使用AST解析实现安全计算，禁止任意代码执行。
    """

    ALLOWED_NAMES = {
        "abs": abs,
        "round": round,
        "min": min,
        "max": max,
        "pow": pow,
        "sum": sum,
    }

    ALLOWED_AST_NODES = (
        ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call,
        ast.Constant, ast.Name, ast.Load,
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow,
        ast.USub, ast.UAdd,
    )

    @property
    def name(self) -> str:
        return "calculator"

    @property
    def description(self) -> str:
        return "执行数学计算，支持四则运算和常用数学函数"

    def execute(self, **kwargs) -> Dict[str, Any]:
        expression = kwargs.get("expression", "")

        if not expression:
            return {"success": False, "result": "计算表达式不能为空", "error": "empty_expression"}

        try:
            result = self._safe_eval(expression)
            return {"success": True, "result": {"expression": expression, "value": result}}
        except Exception as e:
            logger.error("Calculator error: %s - %s", expression, str(e))
            return {"success": False, "result": f"计算错误: {str(e)}", "error": str(e)}

    def _safe_eval(self, expression: str) -> float:
        """基于AST的安全数学表达式计算

        解析表达式为AST，仅允许数学运算节点和预定义函数调用，
        从根本上杜绝任意代码执行。
        """
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as e:
            raise ValueError(f"表达式语法错误: {e}")

        for node in ast.walk(tree):
            if not isinstance(node, self.ALLOWED_AST_NODES):
                raise ValueError(f"不允许的表达式元素: {type(node).__name__}")
            if isinstance(node, ast.Name) and node.id not in self.ALLOWED_NAMES:
                raise ValueError(f"不允许的名称: {node.id}")
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name):
                    raise ValueError("仅允许直接调用预定义函数")

        code = compile(tree, "<calculator>", "eval")
        result = eval(code, {"__builtins__": {}}, self.ALLOWED_NAMES)
        return float(result)
