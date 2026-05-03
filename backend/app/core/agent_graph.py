import json
import uuid
from typing import Any, Dict, Generator, List, Optional, TypedDict

from app.core.tool_registry import AgentToolRegistry
from app.core.llm_client import LLMClient
from app.utils.logger import logger


class AgentState(TypedDict, total=False):
    messages: list
    current_thought: Optional[Dict]
    thought_history: List[Dict]
    current_plan: List[Dict]
    completed_step_ids: List[str]
    current_step_index: int
    pending_tool_calls: List[Dict]
    completed_tool_calls: List[Dict]
    failed_tool_calls: List[Dict]
    observation_result: Optional[Dict]
    reflection: Optional[str]
    needs_replan: bool
    decision: str
    user_id: Optional[str]
    session_id: str
    knowledge_base_id: Optional[str]
    max_iterations: int
    current_iteration: int
    error_message: Optional[str]
    tools_available: List[str]
    query: str
    final_response: Optional[str]
    intent_info: Optional[Dict]
    fast_path: bool


def should_continue(state: AgentState) -> str:
    if state.get("current_iteration", 0) >= state.get("max_iterations", 5):
        logger.warning("Agent reached max iterations: %d", state.get("current_iteration", 0))
        return "respond"
    decision = state.get("decision")
    if not decision:
        return "respond"
    if decision in ("replan", "plan"):
        return "plan"
    return decision


class ThoughtNode:
    def __init__(self, llm: LLMClient, tool_registry: AgentToolRegistry):
        self._llm = llm
        self._tool_registry = tool_registry

    def execute(self, state: AgentState) -> Dict:
        query = state.get("query", "")
        intent_info = state.get("intent_info", {})
        tool_descriptions = self._tool_registry.get_tool_descriptions(
            state.get("user_id"), "admin"
        )

        intent_hint = ""
        if intent_info:
            tool_name = intent_info.get("tool_name", "")
            reason = intent_info.get("reason", "")
            if tool_name:
                intent_hint = f"\n意图识别已判断需要使用工具「{tool_name}」（原因：{reason}），请优先考虑该工具。\n"

        prompt = (
            f"分析用户问题，判断是否需要调用工具。\n\n"
            f"可用工具：\n{tool_descriptions}\n"
            f"{intent_hint}\n"
            f"用户问题：{query}\n\n"
            f"请用JSON格式回复：\n"
            f'{{"needs_tool": true/false, "reason": "分析原因", "suggested_tools": ["工具名"]}}'
        )

        messages = [{"role": "user", "content": prompt}]
        result = self._llm.chat(messages, temperature=0.3)

        thought = {
            "query": query,
            "analysis": result.get("content", ""),
            "needs_tool": True,
            "suggested_tools": [],
        }

        try:
            content = result.get("content", "")
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                thought["needs_tool"] = parsed.get("needs_tool", True)
                thought["suggested_tools"] = parsed.get("suggested_tools", [])
        except (json.JSONDecodeError, ValueError):
            pass

        if thought["needs_tool"] and not thought["suggested_tools"] and intent_info:
            tool_name = intent_info.get("tool_name")
            if tool_name:
                thought["suggested_tools"] = [tool_name]

        thought_history = list(state.get("thought_history", []))
        thought_history.append(thought)

        return {
            "current_thought": thought,
            "thought_history": thought_history,
            "decision": "plan" if thought["needs_tool"] else "respond",
        }


class PlanNode:
    def __init__(self, llm: LLMClient, tool_registry: AgentToolRegistry):
        self._llm = llm
        self._tool_registry = tool_registry

    def execute(self, state: AgentState) -> Dict:
        thought = state.get("current_thought", {})
        query = state.get("query", "")
        suggested_tools = thought.get("suggested_tools", [])
        intent_info = state.get("intent_info", {})

        tool_details = []
        for tool_name in suggested_tools:
            adapter = self._tool_registry.get_tool(tool_name)
            if adapter:
                tool_details.append({
                    "name": adapter.metadata.name,
                    "description": adapter.metadata.description,
                    "parameters": adapter.metadata.parameters_schema,
                })

        if not tool_details:
            all_tools = self._tool_registry.get_all_tools()
            for name, adapter in all_tools.items():
                tool_details.append({
                    "name": adapter.metadata.name,
                    "description": adapter.metadata.description,
                    "parameters": adapter.metadata.parameters_schema,
                })

        intent_context = ""
        if intent_info:
            try:
                intent_context = f"意图信息：{json.dumps(intent_info, ensure_ascii=False, default=str)}\n"
            except (TypeError, ValueError):
                intent_context = f"意图信息：{intent_info}\n"

        from datetime import datetime
        now = datetime.now()
        weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
        date_info = f"当前日期：{now.strftime('%Y年%m月%d日')}（{weekdays[now.weekday()]}）"

        prompt = (
            f"基于以下分析，制定工具调用计划：\n\n"
            f"{date_info}\n"
            f"用户问题：{query}\n"
            f"分析结果：{thought.get('analysis', '')}\n"
            f"{intent_context}"
            f"可用工具：{json.dumps(tool_details, ensure_ascii=False, default=str)}\n\n"
            f"请制定执行计划，用JSON格式回复：\n"
            f'{{"steps": [{{"id": "step_1", "tool": "工具名", "params": {{}}, "purpose": "目的"}}]}}\n\n'
            f"注意：params中的参数必须与工具的parameters_schema匹配。如果用户问题涉及相对日期（今天/明天/昨天等），请在搜索参数中使用绝对日期。"
        )

        messages = [{"role": "user", "content": prompt}]
        result = self._llm.chat(messages, temperature=0.3)

        plan_steps = []
        try:
            content = result.get("content", "")
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                plan_steps = parsed.get("steps", [])
        except (json.JSONDecodeError, ValueError):
            pass

        if not plan_steps:
            fallback_tool = None
            if suggested_tools:
                fallback_tool = suggested_tools[0]
            elif intent_info and intent_info.get("tool_name"):
                fallback_tool = intent_info["tool_name"]

            if fallback_tool:
                params = {"query": query}
                adapter = self._tool_registry.get_tool(fallback_tool)
                if adapter and fallback_tool == "knowledge_search":
                    kb_id = state.get("knowledge_base_id")
                    if kb_id:
                        params["knowledge_base_id"] = kb_id
                plan_steps = [{
                    "id": "step_1",
                    "tool": fallback_tool,
                    "params": params,
                    "purpose": f"使用{fallback_tool}查询相关信息",
                }]

        return {
            "current_plan": plan_steps,
            "current_step_index": 0,
            "pending_tool_calls": plan_steps,
        }


class FastPlanNode:
    """
    快速规划节点 - 当意图识别已明确指定工具时，跳过LLM规划，直接构建执行计划

    优化效果：减少1次LLM调用，响应时间缩短约2-3秒
    """

    RELATIVE_DATE_MAP = {
        "今天": 0, "今日": 0,
        "明天": 1, "明日": 1,
        "后天": 2,
        "大后天": 3,
        "昨天": -1, "昨日": -1,
        "前天": -2,
    }

    def __init__(self, llm: LLMClient = None, tool_registry: AgentToolRegistry = None):
        self._llm = llm
        self._tool_registry = tool_registry

    def _resolve_relative_dates(self, query: str) -> str:
        from datetime import datetime, timedelta
        resolved = query
        for word, offset in self.RELATIVE_DATE_MAP.items():
            if word in resolved:
                target_date = datetime.now() + timedelta(days=offset)
                date_str = target_date.strftime("%Y年%m月%d日")
                resolved = resolved.replace(word, date_str)
        return resolved

    def execute(self, state: AgentState) -> Dict:
        query = state.get("query", "")
        intent_info = state.get("intent_info", {})
        tool_name = intent_info.get("tool_name", "web_search")

        adapter = self._tool_registry.get_tool(tool_name)
        if not adapter:
            all_tools = self._tool_registry.get_all_tools()
            if all_tools:
                tool_name = list(all_tools.keys())[0]
                adapter = all_tools[tool_name]

        search_query = query
        if tool_name == "web_search":
            search_query = self._resolve_relative_dates(query)

        params = {"query": search_query}
        if tool_name == "knowledge_search":
            kb_id = state.get("knowledge_base_id")
            if kb_id:
                params["knowledge_base_id"] = kb_id

        plan_steps = [{
            "id": "step_1",
            "tool": tool_name,
            "params": params,
            "purpose": f"使用{tool_name}查询: {search_query[:50]}",
        }]

        return {
            "current_plan": plan_steps,
            "current_step_index": 0,
            "pending_tool_calls": plan_steps,
            "current_thought": {
                "query": query,
                "analysis": f"快速路径: 意图识别已确定使用{tool_name}",
                "needs_tool": True,
                "suggested_tools": [tool_name],
            },
        }


class ActNode:
    def __init__(self, llm: LLMClient = None, tool_registry: AgentToolRegistry = None):
        self._llm = llm
        self._tool_registry = tool_registry

    def execute(self, state: AgentState) -> Dict:
        plan = state.get("current_plan", [])
        step_index = state.get("current_step_index", 0)
        completed_tool_calls = list(state.get("completed_tool_calls", []))
        failed_tool_calls = list(state.get("failed_tool_calls", []))
        completed_step_ids = list(state.get("completed_step_ids", []))

        if step_index >= len(plan):
            return {
                "decision": "respond",
                "current_iteration": state.get("current_iteration", 0) + 1,
            }

        current_step = plan[step_index]
        tool_name = current_step.get("tool", "")
        params = current_step.get("params", {})

        adapter = self._tool_registry.get_tool(tool_name)
        if adapter is None:
            failed_call = {
                "tool_name": tool_name,
                "params": params,
                "error": f"Tool '{tool_name}' not found",
                "success": False,
            }
            failed_tool_calls.append(failed_call)
            return {
                "failed_tool_calls": failed_tool_calls,
                "current_step_index": step_index + 1,
                "decision": "continue" if step_index + 1 < len(plan) else "respond",
                "current_iteration": state.get("current_iteration", 0) + 1,
            }

        try:
            result = adapter.execute(**params)
            completed_call = {
                "tool_name": tool_name,
                "params": params,
                "result": result,
                "success": True,
            }
            completed_tool_calls.append(completed_call)
            completed_step_ids.append(current_step.get("id", ""))
        except Exception as e:
            logger.error("Tool execution failed: %s - %s", tool_name, str(e))
            failed_call = {
                "tool_name": tool_name,
                "params": params,
                "error": str(e),
                "success": False,
            }
            failed_tool_calls.append(failed_call)

        next_step_index = step_index + 1
        has_more_steps = next_step_index < len(plan)

        return {
            "completed_tool_calls": completed_tool_calls,
            "failed_tool_calls": failed_tool_calls,
            "completed_step_ids": completed_step_ids,
            "current_step_index": next_step_index,
            "decision": "continue" if has_more_steps else "respond",
            "current_iteration": state.get("current_iteration", 0) + 1,
        }


class ObserveNode:
    def __init__(self, llm: LLMClient):
        self._llm = llm

    def execute(self, state: AgentState) -> Dict:
        completed_calls = state.get("completed_tool_calls", [])
        failed_calls = state.get("failed_tool_calls", [])
        query = state.get("query", "")

        results_summary = []
        for call in completed_calls:
            result_data = call.get("result", {})
            if isinstance(result_data, dict) and result_data.get("success"):
                inner = result_data.get("result", {})
                if isinstance(inner, dict):
                    answer = inner.get("answer", "")
                    if answer:
                        results_summary.append(f"工具 {call['tool_name']}: {answer[:300]}")
                        continue
            results_summary.append(
                f"工具 {call['tool_name']}: 成功={call.get('success')}, 结果={str(call.get('result', ''))[:200]}"
            )
        for call in failed_calls:
            results_summary.append(
                f"工具 {call['tool_name']}: 失败, 错误={call.get('error', '')}"
            )

        prompt = (
            f"评估工具执行结果：\n\n"
            f"用户问题：{query}\n"
            f"执行结果：\n{chr(10).join(results_summary)}\n\n"
            f"请判断：\n"
            f"1. 结果是否足以回答用户问题？→ respond\n"
            f"2. 是否需要重新规划？→ replan\n"
            f"3. 是否需要继续执行下一步？→ continue\n\n"
            f'请用JSON格式回复：{{"decision": "respond/replan/continue", "reason": "原因"}}'
        )

        messages = [{"role": "user", "content": prompt}]
        result = self._llm.chat(messages, temperature=0.3)

        decision = "respond"
        try:
            content = result.get("content", "")
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                decision = parsed.get("decision", "respond")
        except (json.JSONDecodeError, ValueError):
            pass

        return {
            "observation_result": {"summary": results_summary},
            "decision": decision,
        }


class RespondNode:
    def __init__(self, llm: LLMClient):
        self._llm = llm

    @staticmethod
    def _get_date_context() -> str:
        from datetime import datetime
        now = datetime.now()
        weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
        return f"当前日期：{now.strftime('%Y年%m月%d日')}（{weekdays[now.weekday()]}）"

    def execute(self, state: AgentState) -> Dict:
        query = state.get("query", "")
        completed_calls = state.get("completed_tool_calls", [])

        context = self._build_context(query, completed_calls)
        date_context = self._get_date_context()

        prompt = (
            f"基于以下信息回答用户问题，请给出准确、完整、有价值的回答。\n\n"
            f"{date_context}\n\n"
            f"用户问题：{query}\n\n"
            f"工具执行结果：\n{context}\n\n"
            f"要求：\n"
            f"1. 综合以上信息回答，不要简单重复工具结果\n"
            f"2. 如果工具结果包含搜索结果，请整合信息给出完整回答\n"
            f"3. 如果工具结果不足以回答，请基于已有信息给出最佳回答并说明局限\n"
            f"4. 使用中文回答\n"
            f"5. 涉及日期时，请根据当前日期准确计算，不要混淆今天/明天/后天等相对日期"
        )

        messages = [{"role": "user", "content": prompt}]
        result = self._llm.chat(messages, temperature=0.7)

        return {
            "final_response": result.get("content", ""),
        }

    def execute_stream(self, state: AgentState) -> Generator[str, None, None]:
        query = state.get("query", "")
        completed_calls = state.get("completed_tool_calls", [])

        context = self._build_context(query, completed_calls)
        date_context = self._get_date_context()

        prompt = (
            f"基于以下信息回答用户问题，请给出准确、完整、有价值的回答。\n\n"
            f"{date_context}\n\n"
            f"用户问题：{query}\n\n"
            f"工具执行结果：\n{context}\n\n"
            f"要求：\n"
            f"1. 综合以上信息回答，不要简单重复工具结果\n"
            f"2. 如果工具结果包含搜索结果，请整合信息给出完整回答\n"
            f"3. 如果工具结果不足以回答，请基于已有信息给出最佳回答并说明局限\n"
            f"4. 使用中文回答\n"
            f"5. 涉及日期时，请根据当前日期准确计算，不要混淆今天/明天/后天等相对日期"
        )

        messages = [{"role": "user", "content": prompt}]
        for chunk in self._llm.chat_stream(messages, temperature=0.7):
            yield chunk

    @staticmethod
    def _build_context(query: str, completed_calls: list) -> str:
        tool_results = []
        for call in completed_calls:
            if call.get("success"):
                result_data = call.get("result", {})
                if isinstance(result_data, dict):
                    inner = result_data.get("result", {})
                    if isinstance(inner, dict):
                        answer = inner.get("answer", "")
                        search_results = inner.get("results", [])
                        if answer:
                            tool_results.append(f"【{call['tool_name']}回答】: {answer}")
                        if search_results:
                            for sr in search_results[:3]:
                                title = sr.get("title", "")
                                snippet = sr.get("snippet", "")
                                tool_results.append(f"  - {title}: {snippet}")
                            continue
                    tool_results.append(f"【{call['tool_name']}】: {str(result_data)[:500]}")
                else:
                    tool_results.append(f"【{call['tool_name']}】: {str(result_data)}")

        return "\n".join(tool_results) if tool_results else "无工具调用结果"


class AgentGraph:
    """
    Agent图 - 编排多步推理和工具调用

    优化策略（对标Coze/Dify等同类应用）：
    1. 快速路径：当意图识别已明确指定工具时，跳过Thought和Observe，直接执行工具
    2. 流式输出：所有路径均支持流式响应，提升用户体验
    3. 错误恢复：工具执行失败时自动降级，确保用户始终能获得回复
    """

    def __init__(self, llm: LLMClient, tool_registry: AgentToolRegistry, max_iterations: int = 5):
        self._llm = llm
        self._tool_registry = tool_registry
        self._max_iterations = max_iterations
        self._thought_node = ThoughtNode(llm, tool_registry)
        self._plan_node = PlanNode(llm, tool_registry)
        self._fast_plan_node = FastPlanNode(tool_registry=tool_registry)
        self._act_node = ActNode(tool_registry=tool_registry)
        self._observe_node = ObserveNode(llm)
        self._respond_node = RespondNode(llm)
        self._trace_logger = None
        self._init_trace_logger()

    def _init_trace_logger(self) -> None:
        """初始化Agent推理过程日志"""
        try:
            from app.core.agent_trace_logger import AgentTraceLogger
            self._trace_logger = AgentTraceLogger()
        except Exception as e:
            logger.warning("Failed to init AgentTraceLogger: %s", str(e))
            self._trace_logger = None

    def _is_fast_path(self, intent_info: Optional[Dict]) -> bool:
        if not intent_info:
            return False
        reason = intent_info.get("reason", "")
        tool_name = intent_info.get("tool_name", "")
        if tool_name and reason in ("realtime_keyword", "action_keyword", "enterprise_keyword"):
            return True
        if tool_name and reason == "tool_intent_pattern":
            return True
        return False

    def run(self, query: str, user_id: Optional[str] = None, session_id: Optional[str] = None, knowledge_base_id: Optional[str] = None, intent_info: Optional[Dict] = None) -> Dict[str, Any]:
        trace_id = None
        if self._trace_logger:
            try:
                trace_id = self._trace_logger.start_trace(
                    request_id=session_id or str(uuid.uuid4()),
                    user_id=user_id or "anonymous",
                    query=query,
                )
            except Exception:
                trace_id = None

        state: AgentState = {
            "query": query,
            "user_id": user_id,
            "session_id": session_id or str(uuid.uuid4()),
            "knowledge_base_id": knowledge_base_id,
            "messages": [],
            "current_thought": None,
            "thought_history": [],
            "current_plan": [],
            "completed_step_ids": [],
            "current_step_index": 0,
            "pending_tool_calls": [],
            "completed_tool_calls": [],
            "failed_tool_calls": [],
            "observation_result": None,
            "reflection": None,
            "needs_replan": False,
            "decision": "",
            "max_iterations": self._max_iterations,
            "current_iteration": 0,
            "error_message": None,
            "tools_available": list(self._tool_registry.get_all_tools().keys()),
            "final_response": None,
            "intent_info": intent_info,
            "fast_path": self._is_fast_path(intent_info),
        }

        try:
            if state.get("fast_path"):
                plan_result = self._fast_plan_node.execute(state)
                state.update(plan_result)
            else:
                thought_result = self._thought_node.execute(state)
                state.update(thought_result)

                if state.get("decision") == "respond":
                    respond_result = self._respond_node.execute(state)
                    state.update(respond_result)
                    return self._format_result(state)

                plan_result = self._plan_node.execute(state)
                state.update(plan_result)

            for _ in range(self._max_iterations):
                if state.get("current_iteration", 0) >= self._max_iterations:
                    break

                act_result = self._act_node.execute(state)
                state.update(act_result)

                if state.get("decision") == "respond":
                    break

                if state.get("decision") == "observe":
                    observe_result = self._observe_node.execute(state)
                    state.update(observe_result)

                    if state.get("decision") == "respond":
                        break
                    elif state.get("decision") == "replan":
                        plan_result = self._plan_node.execute(state)
                        state.update(plan_result)

            respond_result = self._respond_node.execute(state)
            state.update(respond_result)

            if trace_id and self._trace_logger:
                try:
                    self._trace_logger.log_response(trace_id, {
                        "response": state.get("final_response", "")[:200],
                        "completed_tools": len(state.get("completed_tool_calls", [])),
                        "failed_tools": len(state.get("failed_tool_calls", [])),
                    })
                except Exception:
                    pass

        except Exception as e:
            logger.error("Agent execution failed: %s", str(e), exc_info=True)
            state["error_message"] = str(e)
            state["final_response"] = "抱歉，处理过程中出现错误，请稍后重试。"

        if trace_id and self._trace_logger:
            try:
                self._trace_logger.end_trace(trace_id, {
                    "iterations": state.get("current_iteration", 0),
                    "completed_tools": len(state.get("completed_tool_calls", [])),
                    "failed_tools": len(state.get("failed_tool_calls", [])),
                    "error": state.get("error_message"),
                })
            except Exception:
                pass

        return self._format_result(state)

    def run_stream(self, query: str, user_id: Optional[str] = None, session_id: Optional[str] = None, knowledge_base_id: Optional[str] = None, intent_info: Optional[Dict] = None) -> Generator[Dict[str, Any], None, None]:
        is_fast = self._is_fast_path(intent_info)

        state: AgentState = {
            "query": query,
            "user_id": user_id,
            "session_id": session_id or str(uuid.uuid4()),
            "knowledge_base_id": knowledge_base_id,
            "messages": [],
            "current_thought": None,
            "thought_history": [],
            "current_plan": [],
            "completed_step_ids": [],
            "current_step_index": 0,
            "pending_tool_calls": [],
            "completed_tool_calls": [],
            "failed_tool_calls": [],
            "observation_result": None,
            "reflection": None,
            "needs_replan": False,
            "decision": "",
            "max_iterations": self._max_iterations,
            "current_iteration": 0,
            "error_message": None,
            "tools_available": list(self._tool_registry.get_all_tools().keys()),
            "final_response": None,
            "intent_info": intent_info,
            "fast_path": is_fast,
        }

        try:
            if is_fast:
                tool_name = intent_info.get("tool_name", "web_search") if intent_info else "web_search"
                yield {"type": "thought", "data": {
                    "status": "fast_path",
                    "needs_tool": True,
                    "suggested_tools": [tool_name],
                    "reason": f"意图识别已确定: {tool_name}",
                }}

                plan_result = self._fast_plan_node.execute(state)
                state.update(plan_result)
            else:
                yield {"type": "thought", "data": {"status": "thinking"}}
                thought_result = self._thought_node.execute(state)
                state.update(thought_result)

                thought = state.get("current_thought", {})
                yield {
                    "type": "thought",
                    "data": {
                        "query": thought.get("query", ""),
                        "needs_tool": thought.get("needs_tool", True),
                        "suggested_tools": thought.get("suggested_tools", []),
                        "reason": thought.get("analysis", "")[:100],
                    },
                }

                if state.get("decision") == "respond":
                    yield {"type": "respond", "data": {"status": "generating"}}
                    full_response = ""
                    try:
                        for chunk in self._respond_node.execute_stream(state):
                            full_response += chunk
                            yield {"type": "content", "data": {"text": chunk}}
                    except Exception as stream_err:
                        logger.warning("Respond stream failed, falling back: %s", str(stream_err))
                        fallback = self._respond_node.execute(state)
                        full_response = fallback.get("final_response", "抱歉，生成回答时出现错误。")
                        yield {"type": "content", "data": {"text": full_response}}
                    state["final_response"] = full_response
                    yield {"type": "done", "data": {"response": full_response, "route_type": "agent"}}
                    return

                yield {"type": "plan", "data": {"status": "planning"}}
                plan_result = self._plan_node.execute(state)
                state.update(plan_result)

            plan_steps = state.get("current_plan", [])
            yield {
                "type": "plan",
                "data": {
                    "steps": [
                        {"id": s.get("id", ""), "tool": s.get("tool", ""), "purpose": s.get("purpose", "")}
                        for s in plan_steps
                    ],
                    "fast_path": is_fast,
                },
            }

            for _ in range(self._max_iterations):
                if state.get("current_iteration", 0) >= self._max_iterations:
                    logger.warning("Agent stream reached max iterations")
                    break

                plan_steps = state.get("current_plan", [])
                step_index = state.get("current_step_index", 0)

                if step_index >= len(plan_steps):
                    break

                current_step = plan_steps[step_index]
                yield {
                    "type": "act",
                    "data": {
                        "status": "executing",
                        "step": step_index,
                        "tool": current_step.get("tool", ""),
                        "purpose": current_step.get("purpose", ""),
                    },
                }

                act_result = self._act_node.execute(state)
                state.update(act_result)

                completed = state.get("completed_tool_calls", [])
                if completed:
                    latest = completed[-1]
                    result_preview = ""
                    result_data = latest.get("result", {})
                    if isinstance(result_data, dict) and result_data.get("success"):
                        inner = result_data.get("result", {})
                        if isinstance(inner, dict):
                            result_preview = inner.get("answer", "")[:200] or f"获取到{inner.get('total_results', 0)}条结果"
                    yield {
                        "type": "tool_result",
                        "data": {
                            "tool": latest.get("tool_name"),
                            "success": latest.get("success"),
                            "result_preview": result_preview,
                        },
                    }

                decision = state.get("decision", "respond")
                if decision == "respond":
                    break

                if decision == "observe":
                    yield {"type": "observe", "data": {"status": "observing"}}
                    observe_result = self._observe_node.execute(state)
                    state.update(observe_result)
                    yield {"type": "observe", "data": state.get("observation_result", {})}

                    obs_decision = state.get("decision", "respond")
                    if obs_decision == "respond":
                        break
                    elif obs_decision == "replan":
                        yield {"type": "plan", "data": {"status": "replanning"}}
                        plan_result = self._plan_node.execute(state)
                        state.update(plan_result)
                        plan_steps = state.get("current_plan", [])
                        yield {
                            "type": "plan",
                            "data": {
                                "steps": [
                                    {"id": s.get("id", ""), "tool": s.get("tool", ""), "purpose": s.get("purpose", "")}
                                    for s in plan_steps
                                ],
                            },
                        }

            yield {"type": "respond", "data": {"status": "generating"}}
            full_response = ""
            try:
                for chunk in self._respond_node.execute_stream(state):
                    full_response += chunk
                    yield {"type": "content", "data": {"text": chunk}}
            except Exception as stream_err:
                logger.warning("Final respond stream failed, falling back: %s", str(stream_err))
                fallback = self._respond_node.execute(state)
                full_response = fallback.get("final_response", "抱歉，生成回答时出现错误。")
                yield {"type": "content", "data": {"text": full_response}}

            state["final_response"] = full_response
            yield {"type": "done", "data": {"response": full_response, "route_type": "agent"}}

        except Exception as e:
            logger.error("Agent stream execution failed: %s", str(e), exc_info=True)
            yield {"type": "error", "data": {"message": f"Agent执行失败: {str(e)}"}}

    @staticmethod
    def _format_result(state: AgentState) -> Dict[str, Any]:
        return {
            "response": state.get("final_response", ""),
            "thought_history": state.get("thought_history", []),
            "completed_tool_calls": state.get("completed_tool_calls", []),
            "failed_tool_calls": state.get("failed_tool_calls", []),
            "current_iteration": state.get("current_iteration", 0),
            "error_message": state.get("error_message"),
        }
