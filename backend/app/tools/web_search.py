"""
网络搜索工具模块

本模块实现Agent可调用的网络搜索工具，通过Tavily API搜索互联网获取实时信息。

使用场景：
- 用户询问实时信息（天气、新闻、股价等）
- 知识库无法回答的问题需要联网搜索

降级策略：
- 未配置TAVILY_API_KEY时自动降级为mock模式
- API调用失败时降级为mock模式
- 天气查询限定域名无结果时回退到通用搜索
"""

import ast
import os
import re
from typing import Any, Dict, List, Optional

from app.tools.base_tool import BaseTool
from app.utils.logger import logger


class WebSearchTool(BaseTool):
    """
    网络搜索工具 - 通过Tavily API搜索互联网获取实时信息

    当知识库无法回答用户问题时，Agent可调用此工具搜索互联网。
    使用Tavily Search API获取高质量搜索结果。
    未配置API Key时自动降级为mock模式。
    """

    WEATHER_KEYWORDS = (
        "天气", "气温", "温度", "下雨", "下雪", "台风", "暴雨",
        "晴天", "阴天", "多云", "大风", "雾霾", "沙尘",
    )

    NEWS_KEYWORDS = (
        "新闻", "最新", "热点", "热搜", "事件", "发生了",
    )

    FINANCE_KEYWORDS = (
        "股价", "股票", "基金", "行情", "指数", "涨跌",
        "汇率", "油价", "金价", "房价",
    )

    WEATHER_DOMAINS = [
        "weather.com.cn",
        "tianqi.com",
        "nmc.cn",
        "weather.com",
        "accuweather.com",
    ]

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

        query_type = self._detect_query_type(query)

        try:
            if query_type == "weather":
                return self._weather_search(query)
            return self._general_search(query)
        except ImportError:
            logger.warning("tavily-python not installed, falling back to requests")
            try:
                if query_type == "weather":
                    return self._weather_search_requests(query)
                return self._general_search_requests(query)
            except Exception as e:
                logger.error("Requests fallback search failed: %s, falling back to mock", str(e))
                return self._mock_search(query)
        except Exception as e:
            logger.error("Tavily search failed: %s, falling back to mock", str(e))
            return self._mock_search(query)

    def _detect_query_type(self, query: str) -> str:
        """检测查询类型，用于优化搜索参数"""
        for kw in self.WEATHER_KEYWORDS:
            if kw in query:
                return "weather"
        for kw in self.NEWS_KEYWORDS:
            if kw in query:
                return "news"
        for kw in self.FINANCE_KEYWORDS:
            if kw in query:
                return "finance"
        return "general"

    CITY_PATTERN = re.compile(
        r'(北京|上海|天津|重庆|广州|深圳|杭州|南京|成都|武汉|西安|长沙|苏州|郑州|东莞|青岛|沈阳|宁波|昆明|大连|厦门|合肥|佛山|福州|哈尔滨|济南|温州|长春|石家庄|常州|泉州|南宁|贵阳|南昌|南通|金华|徐州|太原|嘉兴|烟台|惠州|保定|台州|中山|绍兴|乌鲁木齐|呼和浩特|兰州|海口|三亚|拉萨|银川|西宁'
        r'|[\u4e00-\u9fa5]{2,4}(?:市|省|区|县))'
    )

    def _optimize_weather_query(self, query: str) -> str:
        """优化天气类搜索查询

        核心问题：搜索引擎对包含具体日期的查询倾向于返回历史预报而非实况。
        优化策略：
        1. 从查询中提取城市名
        2. 构建简洁的"城市天气今天"格式查询
        """
        date_pattern = r'\d{4}年\d{1,2}月\d{1,2}日'
        cleaned = re.sub(date_pattern, '今天', query)

        city_match = self.CITY_PATTERN.search(cleaned)
        if not city_match:
            return cleaned

        city = city_match.group(1)
        return f"{city}天气今天"

    def _weather_search(self, query: str) -> Dict[str, Any]:
        """天气专用搜索：先限定权威天气网站搜索，无结果则回退通用搜索"""
        from tavily import TavilyClient

        optimized_query = self._optimize_weather_query(query)
        logger.info("Weather search - original: %s, optimized: %s", query, optimized_query)

        client = TavilyClient(api_key=self._api_key)

        try:
            response = client.search(
                query=optimized_query,
                search_depth="advanced",
                max_results=5,
                include_answer="advanced",
                time_range="day",
                include_domains=self.WEATHER_DOMAINS,
            )
            results = response.get("results", [])
            answer = response.get("answer", "")

            if results or answer:
                return self._format_results(optimized_query, "weather", answer, results)

            logger.info("Weather search with domains returned no results, falling back to general search")
        except Exception as e:
            logger.warning("Weather search with domains failed: %s, falling back", str(e))

        try:
            response = client.search(
                query=optimized_query,
                search_depth="advanced",
                max_results=5,
                include_answer="advanced",
                time_range="day",
            )

            results = response.get("results", [])
            answer = response.get("answer", "")
            return self._format_results(optimized_query, "weather", answer, results)
        except Exception as e:
            logger.error("Weather fallback search failed: %s", str(e))
            return self._format_results(optimized_query, "weather", "", [])

    def _weather_search_requests(self, query: str) -> Dict[str, Any]:
        """天气专用搜索（requests方式）"""
        import requests

        optimized_query = self._optimize_weather_query(query)
        logger.info("Weather search (requests) - original: %s, optimized: %s", query, optimized_query)

        url = "https://api.tavily.com/search"
        base_payload = {
            "api_key": self._api_key,
            "query": optimized_query,
            "search_depth": "advanced",
            "max_results": 5,
            "include_answer": "advanced",
            "time_range": "day",
        }

        try:
            payload = {**base_payload, "include_domains": self.WEATHER_DOMAINS}
            resp = requests.post(url, json=payload, timeout=15)
            resp.raise_for_status()
            data = resp.json()

            results = data.get("results", [])
            answer = data.get("answer", "")

            if results or answer:
                return self._format_results(optimized_query, "weather", answer, results)

            logger.info("Weather search with domains returned no results, falling back to general search")
        except Exception as e:
            logger.warning("Weather search with domains failed: %s, falling back", str(e))

        try:
            resp = requests.post(url, json=base_payload, timeout=15)
            resp.raise_for_status()
            data = resp.json()

            results = data.get("results", [])
            answer = data.get("answer", "")
            return self._format_results(optimized_query, "weather", answer, results)
        except Exception as e:
            logger.error("Weather fallback search (requests) failed: %s", str(e))
            return self._format_results(optimized_query, "weather", "", [])

    def _general_search(self, query: str) -> Dict[str, Any]:
        """通用搜索"""
        from tavily import TavilyClient

        search_params = self._build_general_params(query)

        client = TavilyClient(api_key=self._api_key)
        response = client.search(
            query=query,
            **search_params,
        )

        results = response.get("results", [])
        answer = response.get("answer", "")
        return self._format_results(query, self._detect_query_type(query), answer, results)

    def _general_search_requests(self, query: str) -> Dict[str, Any]:
        """通用搜索（requests方式）"""
        import requests

        search_params = self._build_general_params(query)

        url = "https://api.tavily.com/search"
        payload = {
            "api_key": self._api_key,
            "query": query,
            **search_params,
        }

        resp = requests.post(url, json=payload, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        results = data.get("results", [])
        answer = data.get("answer", "")
        return self._format_results(query, self._detect_query_type(query), answer, results)

    def _build_general_params(self, query: str) -> Dict[str, Any]:
        """构建通用搜索参数"""
        query_type = self._detect_query_type(query)
        params: Dict[str, Any] = {
            "search_depth": "basic",
            "max_results": 5,
            "include_answer": "advanced",
        }

        if query_type == "news":
            params["topic"] = "news"
            params["time_range"] = "week"
            params["days"] = 3
        elif query_type == "finance":
            params["time_range"] = "day"

        return params

    @staticmethod
    def _format_results(query: str, query_type: str, answer: str, raw_results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """格式化搜索结果"""
        results: List[Dict[str, str]] = []
        for item in raw_results:
            url = item.get("url", "")
            source = ""
            if url:
                try:
                    from urllib.parse import urlparse
                    parsed = urlparse(url)
                    source = parsed.netloc.lstrip("www.")
                except Exception:
                    source = url.split("/")[2].lstrip("www.") if "/" in url else ""
            results.append({
                "title": item.get("title", ""),
                "snippet": item.get("content", "")[:500],
                "url": url,
                "source": source,
            })

        return {
            "success": True,
            "result": {
                "query": query,
                "query_type": query_type,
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
