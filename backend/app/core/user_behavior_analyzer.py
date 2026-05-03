"""
用户行为分析 - 分析用户查询行为和知识库使用情况

功能：
1. 记录用户查询行为
2. 热门查询统计
3. 零结果查询检测
4. 查询模式分析
5. 知识库使用热力图
"""

import time
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class UserBehaviorAnalyzer:
    """用户行为分析器"""

    def __init__(self):
        self._queries: List[Dict[str, Any]] = []

    def record_query(
        self,
        user_id: str,
        query: str,
        intent: str = "",
        kb_id: str = "",
        result_count: int = 0,
        duration_ms: int = 0,
    ) -> None:
        """记录用户查询行为"""
        self._queries.append({
            "user_id": user_id,
            "query": query,
            "intent": intent,
            "kb_id": kb_id,
            "result_count": result_count,
            "duration_ms": duration_ms,
            "timestamp": time.time(),
        })

    def get_hot_queries(self, days: int = 7, top_n: int = 10) -> List[Dict[str, Any]]:
        """获取热门查询"""
        cutoff = time.time() - (days * 86400)
        recent = [q for q in self._queries if q["timestamp"] >= cutoff]

        counter = Counter(q["query"] for q in recent)
        return [
            {"query": query, "count": count}
            for query, count in counter.most_common(top_n)
        ]

    def get_zero_result_queries(self, days: int = 7) -> List[Dict[str, Any]]:
        """获取零结果查询"""
        cutoff = time.time() - (days * 86400)
        return [
            {
                "query": q["query"],
                "result_count": q["result_count"],
                "kb_id": q["kb_id"],
            }
            for q in self._queries
            if q["timestamp"] >= cutoff and q["result_count"] == 0
        ]

    def get_query_patterns(self, days: int = 30) -> Dict[str, Any]:
        """获取查询模式分析"""
        cutoff = time.time() - (days * 86400)
        recent = [q for q in self._queries if q["timestamp"] >= cutoff]

        intent_dist: Dict[str, int] = Counter(q["intent"] for q in recent if q["intent"])

        return {
            "total_queries": len(recent),
            "intent_distribution": dict(intent_dist),
            "unique_users": len(set(q["user_id"] for q in recent)),
            "avg_duration_ms": sum(q["duration_ms"] for q in recent) / len(recent) if recent else 0,
        }

    def get_kb_usage_heatmap(self, days: int = 30) -> List[Dict[str, Any]]:
        """获取知识库使用热力图数据"""
        cutoff = time.time() - (days * 86400)
        recent = [q for q in self._queries if q["timestamp"] >= cutoff and q["kb_id"]]

        kb_counter: Dict[str, int] = Counter(q["kb_id"] for q in recent)
        return [
            {"kb_id": kb_id, "query_count": count}
            for kb_id, count in kb_counter.most_common()
        ]
