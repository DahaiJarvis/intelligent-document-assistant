"""
Agent推理过程持久化 - 记录Agent推理的每一步

功能：
1. 开始/结束推理过程
2. 记录思考/规划/执行/回复节点
3. 获取完整推理过程
4. 搜索推理过程
"""

import time
import uuid
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class AgentTraceLogger:
    """Agent推理过程持久化"""

    def __init__(self):
        self._traces: Dict[str, Dict[str, Any]] = {}

    def start_trace(
        self,
        request_id: str,
        user_id: str,
        query: str,
    ) -> str:
        """开始记录推理过程"""
        trace_id = f"trace_{uuid.uuid4().hex[:12]}"
        self._traces[trace_id] = {
            "trace_id": trace_id,
            "request_id": request_id,
            "user_id": user_id,
            "query": query,
            "steps": [],
            "start_time": time.time(),
            "end_time": None,
            "summary": {},
        }
        return trace_id

    def log_thought(self, trace_id: str, thought: Dict[str, Any]) -> None:
        """记录思考节点"""
        self._append_step(trace_id, "thought", thought)

    def log_plan(self, trace_id: str, plan: Dict[str, Any]) -> None:
        """记录规划节点"""
        self._append_step(trace_id, "plan", plan)

    def log_action(self, trace_id: str, action: Dict[str, Any]) -> None:
        """记录执行节点"""
        self._append_step(trace_id, "action", action)

    def log_response(self, trace_id: str, response: Dict[str, Any]) -> None:
        """记录最终回复"""
        self._append_step(trace_id, "response", response)

    def end_trace(self, trace_id: str, summary: Dict[str, Any]) -> None:
        """结束推理过程记录"""
        trace = self._traces.get(trace_id)
        if trace:
            trace["end_time"] = time.time()
            trace["summary"] = summary

    def get_trace(self, trace_id: str) -> Optional[Dict[str, Any]]:
        """获取完整推理过程"""
        return self._traces.get(trace_id)

    def search_traces(
        self,
        filters: Optional[Dict[str, Any]] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """搜索推理过程"""
        filters = filters or {}
        results = []

        for trace in self._traces.values():
            match = True
            for key, value in filters.items():
                if trace.get(key) != value:
                    match = False
                    break
            if match:
                results.append(trace)

        return results[:limit]

    def _append_step(self, trace_id: str, step_type: str, data: Dict[str, Any]) -> None:
        """追加推理步骤"""
        trace = self._traces.get(trace_id)
        if trace:
            trace["steps"].append({
                "type": step_type,
                "data": data,
                "timestamp": time.time(),
            })
