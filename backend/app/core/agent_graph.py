"""
Agent推理图模块

本模块实现了基于ReAct(Reasoning+Acting)模式的Agent推理引擎，
用于处理需要工具调用的复杂用户问题（如联网搜索、知识库检索等）。

核心架构：
- AgentState: 推理过程中的状态管理（TypedDict）
- ThoughtNode: 思考节点 - 分析用户问题，判断是否需要工具调用
- PlanNode: 规划节点 - 制定工具调用计划（多步骤执行）
- FastPlanNode: 快速规划节点 - 意图明确时跳过LLM规划，直接构建执行计划
- ActNode: 执行节点 - 按计划调用工具并收集结果
- ObserveNode: 观察节点 - 评估工具执行结果，决定是否继续/重规划/回复
- RespondNode: 回复节点 - 基于工具结果生成最终回答
- AgentGraph: 编排器 - 协调各节点的执行流程

执行流程：
1. 快速路径（意图明确）: FastPlan -> Act -> Respond
2. 标准路径（意图不明）: Thought -> Plan -> Act -> Observe -> (循环) -> Respond

优化策略：
- 快速路径减少1次LLM调用，响应时间缩短约2-3秒
- 流式输出支持，提升用户体验
- 错误恢复：工具执行失败时自动降级
"""

import json
import uuid
from typing import Any, Dict, Generator, List, Optional, TypedDict

from app.core.tool_registry import AgentToolRegistry
from app.core.llm_client import LLMClient
from app.utils.logger import logger


def _get_prompt_manager():
    """获取PromptManager单例"""
    try:
        from app.core.prompt_manager import PromptManager
        pm = PromptManager.get_instance()
        if pm is None:
            import os
            prompts_dir = os.path.join(
                os.path.dirname(os.path.dirname(__file__)), "prompts"
            )
            prompts_dir = os.path.normpath(prompts_dir)
            pm = PromptManager(prompts_dir=prompts_dir)
        return pm
    except Exception as e:
        logger.warning("Failed to get PromptManager: %s", str(e))
        return None


class AgentState(TypedDict, total=False):
    """Agent推理状态 - 在各节点间传递的共享状态字典

    属性说明：
    - messages: 对话消息列表
    - current_thought: 当前思考结果
    - thought_history: 历史思考记录
    - current_plan: 当前执行计划（步骤列表）
    - completed_step_ids: 已完成的步骤ID列表
    - current_step_index: 当前执行到的步骤索引
    - pending_tool_calls: 待执行的工具调用列表
    - completed_tool_calls: 已完成的工具调用结果列表
    - failed_tool_calls: 失败的工具调用列表
    - observation_result: 观察节点的评估结果
    - reflection: 反思内容
    - needs_replan: 是否需要重新规划
    - decision: 当前决策（plan/act/observe/respond/replan）
    - user_id: 用户ID
    - session_id: 会话ID
    - knowledge_base_id: 知识库ID
    - max_iterations: 最大迭代次数
    - current_iteration: 当前迭代次数
    - error_message: 错误信息
    - tools_available: 可用工具名称列表
    - query: 用户原始问题
    - final_response: 最终生成的回答
    - intent_info: 意图识别信息
    - fast_path: 是否走快速路径
    """


def should_continue(state: AgentState) -> str:
    """判断Agent推理是否继续，以及下一步走哪个分支

    决策逻辑：
    - 达到最大迭代次数 -> "respond"（强制结束）
    - decision为replan/plan -> "plan"（重新规划）
    - 其他 -> 按decision值执行

    Args:
        state: 当前Agent状态

    Returns:
        下一步动作: "respond" / "plan" / decision值
    """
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
    """思考节点 - 分析用户问题，判断是否需要调用工具

    工作流程：
    1. 获取可用工具列表描述
    2. 结合意图识别提示（如有）构建分析Prompt
    3. 调用LLM判断是否需要工具调用及推荐工具
    4. 解析LLM返回的JSON结果
    5. 如果LLM未推荐工具但意图识别有推荐，使用意图识别结果

    输出决策：
    - needs_tool=True -> decision="plan"（进入规划阶段）
    - needs_tool=False -> decision="respond"（直接回答）
    """

    def __init__(self, llm: LLMClient, tool_registry: AgentToolRegistry):
        self._llm = llm
        self._tool_registry = tool_registry

    def execute(self, state: AgentState) -> Dict:
        """执行思考分析，返回更新后的状态

        Args:
            state: 当前Agent状态

        Returns:
            更新字段：current_thought, thought_history, decision
        """
        # query: 用户原始问题
        query = state.get("query", "")
        
        # intent_info: 意图识别结果（如果有的话）
        intent_info = state.get("intent_info", {})
        
        # tool_descriptions: 获取所有可用工具的描述信息
        # 用于让LLM了解有哪些工具可以使用
        tool_descriptions = self._tool_registry.get_tool_descriptions(
            state.get("user_id"), "admin"
        )

        # intent_hint: 意图识别提示，告诉LLM意图识别已经判断需要使用哪个工具
        # 这样LLM可以优先考虑该工具，提高决策准确性
        intent_hint = ""
        if intent_info:
            tool_name = intent_info.get("tool_name", "")
            reason = intent_info.get("reason", "")
            if tool_name:
                intent_hint = f"\n意图识别已判断需要使用工具「{tool_name}」（原因：{reason}），请优先考虑该工具。\n"

        # prompt: 构建分析提示词
        # 包含：可用工具列表、意图识别提示、用户问题、输出格式要求
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "agent.thought_analysis",
                    {"tool_descriptions": tool_descriptions, "intent_hint": intent_hint, "query": query},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for thought_analysis: %s", str(e))
        if not prompt:
            prompt = (
                f"分析用户问题，判断是否需要调用工具。\n\n"
                f"可用工具：\n{tool_descriptions}\n"
                f"{intent_hint}\n"
                f"用户问题：{query}\n\n"
                f"请用JSON格式回复：\n"
                f'{{"needs_tool": true/false, "reason": "分析原因", "suggested_tools": ["工具名"]}}'
            )

        # messages: 构建消息列表，调用LLM进行分析
        messages = [{"role": "user", "content": prompt}]
        
        # result: LLM的返回结果，temperature=0.3保证输出的稳定性
        result = self._llm.chat(messages, temperature=0.3)

        # thought: 思考结果字典，默认值
        # - query: 用户问题
        # - analysis: LLM的分析内容
        # - needs_tool: 是否需要工具（默认True）
        # - suggested_tools: 推荐的工具列表（默认空）
        thought = {
            "query": query,
            "analysis": result.get("content", ""),
            "needs_tool": True,
            "suggested_tools": [],
        }

        # 尝试解析LLM返回的JSON格式结果
        try:
            content = result.get("content", "")
            # 提取JSON部分（LLM可能返回其他文本，需要提取{}之间的内容）
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                # 更新思考结果
                thought["needs_tool"] = parsed.get("needs_tool", True)
                thought["suggested_tools"] = parsed.get("suggested_tools", [])
        except (json.JSONDecodeError, ValueError):
            # JSON解析失败，保持默认值
            pass

        # 兜底逻辑：如果LLM判断需要工具但未推荐工具，且意图识别有推荐工具
        # 则使用意图识别推荐的工具
        if thought["needs_tool"] and not thought["suggested_tools"] and intent_info:
            tool_name = intent_info.get("tool_name")
            if tool_name:
                thought["suggested_tools"] = [tool_name]

        # thought_history: 历史思考记录列表，追加当前思考结果
        thought_history = list(state.get("thought_history", []))
        thought_history.append(thought)

        # 返回更新后的状态
        # decision: 根据是否需要工具决定下一步
        # - needs_tool=True -> decision="plan"（进入规划阶段）
        # - needs_tool=False -> decision="respond"（直接回答）
        return {
            "current_thought": thought,
            "thought_history": thought_history,
            "decision": "plan" if thought["needs_tool"] else "respond",
        }


class PlanNode:
    """规划节点 - 基于思考结果制定多步骤工具调用计划

    工作流程：
    1. 获取推荐工具的详细参数Schema
    2. 结合意图信息和当前日期构建规划Prompt
    3. 调用LLM生成执行计划（JSON格式的步骤列表）
    4. 解析LLM返回的步骤列表
    5. 如果LLM未生成有效计划，使用意图识别推荐的工具构建兜底计划

    每个步骤包含：id、tool（工具名）、params（参数）、purpose（目的）
    """

    def __init__(self, llm: LLMClient, tool_registry: AgentToolRegistry):
        self._llm = llm
        self._tool_registry = tool_registry

    def execute(self, state: AgentState) -> Dict:
        """执行规划，生成工具调用计划

        Args:
            state: 当前Agent状态（需包含current_thought）

        Returns:
            更新字段：current_plan, current_step_index, pending_tool_calls
        """
        # thought: 当前思考结果，包含推荐的工具列表
        thought = state.get("current_thought", {})
        
        # query: 用户原始问题
        query = state.get("query", "")
        
        # suggested_tools: 思考节点推荐的工具列表
        suggested_tools = thought.get("suggested_tools", [])
        
        # intent_info: 意图识别信息
        intent_info = state.get("intent_info", {})

        # tool_details: 收集推荐工具的详细信息
        # 包括工具名称、描述、参数Schema，供LLM规划时参考
        tool_details = []
        for tool_name in suggested_tools:
            adapter = self._tool_registry.get_tool(tool_name)
            if adapter:
                tool_details.append({
                    "name": adapter.metadata.name,
                    "description": adapter.metadata.description,
                    "parameters": adapter.metadata.parameters_schema,
                })

        # 如果没有推荐工具，获取所有工具的详细信息
        # 这样LLM可以从所有工具中选择合适的工具
        if not tool_details:
            all_tools = self._tool_registry.get_all_tools()
            for name, adapter in all_tools.items():
                tool_details.append({
                    "name": adapter.metadata.name,
                    "description": adapter.metadata.description,
                    "parameters": adapter.metadata.parameters_schema,
                })

        # intent_context: 意图信息上下文，转换为JSON字符串
        # 用于给LLM提供更多决策信息
        intent_context = ""
        if intent_info:
            try:
                intent_context = f"意图信息：{json.dumps(intent_info, ensure_ascii=False, default=str)}\n"
            except (TypeError, ValueError):
                intent_context = f"意图信息：{intent_info}\n"

        # 获取当前日期和星期，用于处理相对日期问题
        # 例如：用户问"今天天气"，需要知道今天的具体日期
        from datetime import datetime
        now = datetime.now()
        weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
        date_info = f"当前日期：{now.strftime('%Y年%m月%d日')}（{weekdays[now.weekday()]}）"

        # prompt: 构建规划提示词
        # 包含：当前日期、用户问题、分析结果、意图信息、可用工具、输出格式要求
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "agent.plan_generation",
                    {
                        "date_info": date_info,
                        "query": query,
                        "analysis": thought.get('analysis', ''),
                        "intent_context": intent_context,
                        "tool_details": json.dumps(tool_details, ensure_ascii=False, default=str),
                    },
                )
            except Exception as e:
                logger.warning("PromptManager render failed for plan_generation: %s", str(e))
        if not prompt:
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

        # messages: 构建消息列表，调用LLM进行规划
        messages = [{"role": "user", "content": prompt}]
        
        # result: LLM的返回结果
        result = self._llm.chat(messages, temperature=0.3)

        # plan_steps: 解析LLM返回的执行计划步骤列表
        plan_steps = []
        try:
            content = result.get("content", "")
            # 提取JSON部分
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                plan_steps = parsed.get("steps", [])
        except (json.JSONDecodeError, ValueError):
            # JSON解析失败，plan_steps保持空列表
            pass

        # 兜底逻辑：如果LLM未生成有效计划，使用推荐工具构建单步计划
        if not plan_steps:
            # fallback_tool: 兜底工具名称
            fallback_tool = None
            if suggested_tools:
                # 优先使用思考节点推荐的第一个工具
                fallback_tool = suggested_tools[0]
            elif intent_info and intent_info.get("tool_name"):
                # 其次使用意图识别推荐的工具
                fallback_tool = intent_info["tool_name"]

            if fallback_tool:
                # 构建默认参数
                params = {"query": query}
                
                # 如果是知识库搜索工具，添加知识库ID参数
                adapter = self._tool_registry.get_tool(fallback_tool)
                if adapter and fallback_tool == "knowledge_search":
                    kb_id = state.get("knowledge_base_id")
                    if kb_id:
                        params["knowledge_base_id"] = kb_id
                
                # 构建单步执行计划
                plan_steps = [{
                    "id": "step_1",
                    "tool": fallback_tool,
                    "params": params,
                    "purpose": f"使用{fallback_tool}查询相关信息",
                }]

        # 返回更新后的状态
        return {
            "current_plan": plan_steps,  # 当前执行计划
            "current_step_index": 0,  # 当前步骤索引（从0开始）
            "pending_tool_calls": plan_steps,  # 待执行的工具调用列表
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

    WEATHER_KEYWORDS = None

    @classmethod
    def _get_weather_keywords(cls):
        """获取天气关键词集合，优先从WebSearchTool复用，避免重复定义"""
        if cls.WEATHER_KEYWORDS is not None:
            return cls.WEATHER_KEYWORDS
        try:
            from app.tools.web_search import WebSearchTool
            cls.WEATHER_KEYWORDS = set(WebSearchTool.WEATHER_KEYWORDS)
        except ImportError:
            cls.WEATHER_KEYWORDS = {"天气", "气温", "温度", "下雨", "下雪", "台风", "暴雨",
                                    "晴天", "阴天", "多云", "大风", "雾霾", "沙尘"}
        return cls.WEATHER_KEYWORDS

    def _resolve_relative_dates(self, query: str) -> str:
        """将查询中的相对日期（今天/明天/昨天等）替换为绝对日期

        对于天气类查询，保留"今天"等相对日期不替换，因为搜索引擎对
        "今天天气"返回实况数据，而对"2026年05月17日天气"返回预报数据。

        Args:
            query: 原始查询文本

        Returns:
            替换后的查询文本，如"明天天气" -> "2026年05月18日天气"
        """
        from datetime import datetime, timedelta

        is_weather_query = any(kw in query for kw in self._get_weather_keywords())

        resolved = query
        sorted_dates = sorted(self.RELATIVE_DATE_MAP.items(), key=lambda x: len(x[0]), reverse=True)
        for word, offset in sorted_dates:
            if word in resolved:
                if is_weather_query and offset == 0:
                    continue
                target_date = datetime.now() + timedelta(days=offset)
                date_str = target_date.strftime("%Y年%m月%d日")
                resolved = resolved.replace(word, date_str)
        return resolved

    def execute(self, state: AgentState) -> Dict:
        """执行快速规划，直接根据意图识别结果构建单步执行计划

        Args:
            state: 当前Agent状态（需包含intent_info）

        Returns:
            更新字段：current_plan, current_step_index, pending_tool_calls, current_thought
        """
        # query: 用户原始问题
        query = state.get("query", "")
        
        # intent_info: 意图识别信息
        intent_info = state.get("intent_info", {})
        
        # tool_name: 从意图识别结果中获取工具名称，默认为web_search
        tool_name = intent_info.get("tool_name", "web_search")

        # adapter: 获取工具适配器
        adapter = self._tool_registry.get_tool(tool_name)
        if not adapter:
            # 如果工具不存在，从所有工具中选择第一个作为兜底
            all_tools = self._tool_registry.get_all_tools()
            if all_tools:
                tool_name = list(all_tools.keys())[0]
                adapter = all_tools[tool_name]

        # search_query: 搜索查询文本
        # 如果是web_search工具，需要解析相对日期
        search_query = query
        if tool_name == "web_search":
            search_query = self._resolve_relative_dates(query)

        # params: 工具调用参数，默认包含query参数
        params = {"query": search_query}
        
        # 如果是知识库搜索工具，添加知识库ID参数
        if tool_name == "knowledge_search":
            kb_id = state.get("knowledge_base_id")
            if kb_id:
                params["knowledge_base_id"] = kb_id

        # plan_steps: 构建单步执行计划
        # 快速路径只生成一个步骤，直接执行意图识别推荐的工具
        plan_steps = [{
            "id": "step_1",
            "tool": tool_name,
            "params": params,
            "purpose": f"使用{tool_name}查询: {search_query[:50]}",  # 截取前50个字符作为目的
        }]

        # 返回更新后的状态
        return {
            "current_plan": plan_steps,  # 当前执行计划
            "current_step_index": 0,  # 当前步骤索引
            "pending_tool_calls": plan_steps,  # 待执行的工具调用列表
            "current_thought": {  # 当前思考结果（快速路径标记）
                "query": query,
                "analysis": f"快速路径: 意图识别已确定使用{tool_name}",
                "needs_tool": True,
                "suggested_tools": [tool_name],
            },
        }


class ActNode:
    """执行节点 - 按计划依次调用工具并收集执行结果

    工作流程：
    1. 从当前计划中取出待执行的步骤
    2. 通过ToolRegistry获取工具适配器
    3. 执行工具调用，记录成功/失败结果
    4. 更新步骤索引，判断是否还有后续步骤

    错误处理：
    - 工具不存在：记录到failed_tool_calls，继续下一步
    - 工具执行异常：记录错误信息，继续下一步
    - 所有步骤完成后：decision="respond"
    """

    def __init__(self, llm: LLMClient = None, tool_registry: AgentToolRegistry = None):
        self._llm = llm
        self._tool_registry = tool_registry

    def execute(self, state: AgentState) -> Dict:
        """执行当前步骤的工具调用

        Args:
            state: 当前Agent状态（需包含current_plan, current_step_index）

        Returns:
            更新字段：completed_tool_calls/failed_tool_calls, current_step_index, decision, current_iteration
        """
        # plan: 当前执行计划（步骤列表）
        plan = state.get("current_plan", [])
        
        # step_index: 当前执行到的步骤索引
        step_index = state.get("current_step_index", 0)
        
        # completed_tool_calls: 已完成的工具调用结果列表
        completed_tool_calls = list(state.get("completed_tool_calls", []))
        
        # failed_tool_calls: 失败的工具调用列表
        failed_tool_calls = list(state.get("failed_tool_calls", []))
        
        # completed_step_ids: 已完成的步骤ID列表
        completed_step_ids = list(state.get("completed_step_ids", []))

        # 边界检查：如果步骤索引超出计划范围，直接返回respond决策
        if step_index >= len(plan):
            return {
                "decision": "respond",
                "current_iteration": state.get("current_iteration", 0) + 1,
            }

        # current_step: 当前要执行的步骤
        current_step = plan[step_index]
        
        # tool_name: 当前步骤要调用的工具名称
        tool_name = current_step.get("tool", "")
        
        # params: 工具调用参数
        params = current_step.get("params", {})

        # adapter: 获取工具适配器
        adapter = self._tool_registry.get_tool(tool_name)
        if adapter is None:
            # 工具不存在，记录失败信息
            failed_call = {
                "tool_name": tool_name,
                "params": params,
                "error": f"Tool '{tool_name}' not found",
                "success": False,
            }
            failed_tool_calls.append(failed_call)
            
            # 返回更新后的状态，继续下一步或respond
            return {
                "failed_tool_calls": failed_tool_calls,
                "current_step_index": step_index + 1,
                "decision": "continue" if step_index + 1 < len(plan) else "respond",
                "current_iteration": state.get("current_iteration", 0) + 1,
            }

        try:
            # 执行工具调用
            result = adapter.execute(**params)
            
            # 记录成功的工具调用
            completed_call = {
                "tool_name": tool_name,
                "params": params,
                "result": result,
                "success": True,
            }
            completed_tool_calls.append(completed_call)
            
            # 记录已完成的步骤ID
            completed_step_ids.append(current_step.get("id", ""))
        except Exception as e:
            # 工具执行异常，记录失败信息
            logger.error("Tool execution failed: %s - %s", tool_name, str(e))
            failed_call = {
                "tool_name": tool_name,
                "params": params,
                "error": str(e),
                "success": False,
            }
            failed_tool_calls.append(failed_call)

        # next_step_index: 下一个步骤的索引
        next_step_index = step_index + 1
        
        # has_more_steps: 是否还有后续步骤
        has_more_steps = next_step_index < len(plan)

        # 返回更新后的状态
        # decision: 如果还有后续步骤则continue，否则respond
        return {
            "completed_tool_calls": completed_tool_calls,
            "failed_tool_calls": failed_tool_calls,
            "completed_step_ids": completed_step_ids,
            "current_step_index": next_step_index,
            "decision": "continue" if has_more_steps else "respond",
            "current_iteration": state.get("current_iteration", 0) + 1,
        }


class ObserveNode:
    """观察节点 - 评估工具执行结果，决定下一步行动

    工作流程：
    1. 汇总已完成和失败的工具调用结果
    2. 调用LLM评估结果是否足以回答用户问题
    3. LLM返回决策：respond（足够回答）/ replan（需要重新规划）/ continue（继续执行）

    该节点是ReAct循环的关键，确保Agent能根据执行结果动态调整策略。
    """

    def __init__(self, llm: LLMClient):
        self._llm = llm

    def execute(self, state: AgentState) -> Dict:
        """执行观察评估，判断工具结果是否满足需求

        Args:
            state: 当前Agent状态（需包含completed_tool_calls, failed_tool_calls, query）

        Returns:
            更新字段：observation_result, decision
        """
        # completed_calls: 已完成的工具调用列表
        completed_calls = state.get("completed_tool_calls", [])
        
        # failed_calls: 失败的工具调用列表
        failed_calls = state.get("failed_tool_calls", [])
        
        # query: 用户原始问题
        query = state.get("query", "")

        # results_summary: 工具执行结果摘要列表
        # 用于构建LLM评估提示词
        results_summary = []
        
        # 处理已完成的工具调用结果
        for call in completed_calls:
            result_data = call.get("result", {})
            # 尝试提取工具返回的answer字段
            if isinstance(result_data, dict) and result_data.get("success"):
                inner = result_data.get("result", {})
                if isinstance(inner, dict):
                    answer = inner.get("answer", "")
                    if answer:
                        # 如果有answer字段，直接使用（截取前300字符）
                        results_summary.append(f"工具 {call['tool_name']}: {answer[:300]}")
                        continue
            # 否则，使用通用格式（截取前200字符）
            results_summary.append(
                f"工具 {call['tool_name']}: 成功={call.get('success')}, 结果={str(call.get('result', ''))[:200]}"
            )
        
        # 处理失败的工具调用结果
        for call in failed_calls:
            results_summary.append(
                f"工具 {call['tool_name']}: 失败, 错误={call.get('error', '')}"
            )

        # prompt: 构建评估提示词
        # 包含：用户问题、执行结果摘要、决策选项说明
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "agent.observe_evaluation",
                    {"query": query, "results_summary": chr(10).join(results_summary)},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for observe_evaluation: %s", str(e))
        if not prompt:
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

        # messages: 构建消息列表，调用LLM进行评估
        messages = [{"role": "user", "content": prompt}]
        
        # result: LLM的返回结果
        result = self._llm.chat(messages, temperature=0.3)

        # decision: 默认决策为respond
        decision = "respond"
        try:
            content = result.get("content", "")
            # 提取JSON部分
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                # 从LLM返回中提取decision字段
                decision = parsed.get("decision", "respond")
        except (json.JSONDecodeError, ValueError):
            # JSON解析失败，使用默认决策
            pass

        # 返回更新后的状态
        return {
            "observation_result": {"summary": results_summary},  # 观察结果摘要
            "decision": decision,  # 下一步决策
        }


class RespondNode:
    """回复节点 - 基于工具执行结果生成最终回答

    工作流程：
    1. 整合所有工具调用结果，构建上下文
    2. 添加当前日期信息
    3. 调用LLM生成综合回答（支持同步和流式两种模式）
    4. 回答要求：综合信息、不重复工具结果、说明局限、使用中文

    支持两种输出模式：
    - execute(): 同步返回完整回答
    - execute_stream(): 流式逐块返回，适合SSE推送
    """

    def __init__(self, llm: LLMClient):
        self._llm = llm

    @staticmethod
    def _get_date_context() -> str:
        """获取当前日期上下文信息，用于回答中涉及日期的计算"""
        from datetime import datetime
        now = datetime.now()
        weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
        return f"当前日期：{now.strftime('%Y年%m月%d日')}（{weekdays[now.weekday()]}）"

    def execute(self, state: AgentState) -> Dict:
        """同步生成最终回答

        Args:
            state: 当前Agent状态（需包含query, completed_tool_calls）

        Returns:
            更新字段：final_response
        """
        # query: 用户原始问题
        query = state.get("query", "")
        
        # completed_calls: 已完成的工具调用列表
        completed_calls = state.get("completed_tool_calls", [])

        # context: 构建工具调用结果的上下文文本
        context = self._build_context(query, completed_calls)
        
        # date_context: 获取当前日期信息
        date_context = self._get_date_context()

        # prompt: 构建回答生成提示词
        # 包含：当前日期、用户问题、工具执行结果、回答要求
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "agent.respond_generation",
                    {"date_context": date_context, "query": query, "context": context},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for respond_generation: %s", str(e))
        if not prompt:
            prompt = (
                f"基于以下信息回答用户问题，请给出准确、完整、有价值的回答。\n\n"
                f"{date_context}\n\n"
                f"用户问题：{query}\n\n"
                f"工具执行结果：\n{context}\n\n"
                f"要求：\n"
                f"1. 严格基于工具执行结果中的信息回答，不得编造、推测或幻觉任何未在结果中明确出现的数据\n"
                f"2. 如果工具结果包含搜索结果，请忠实整合搜索结果中的信息，不要添加搜索结果中未提及的内容\n"
                f"3. 对于天气、股价等实时数据，只引用工具结果中明确给出的数值，不要自行推算或交叉验证编造数据\n"
                f"4. 如果工具结果不足以回答，请基于已有信息给出最佳回答并明确说明信息不足的部分\n"
                f"5. 使用中文回答\n"
                f"6. 涉及日期时，请根据当前日期准确计算，不要混淆今天/明天/后天等相对日期\n"
                f"7. 回答应简洁明了，不要过度展开或添加未经证实的信息"
            )

        # messages: 构建消息列表，调用LLM生成回答
        messages = [{"role": "user", "content": prompt}]
        
        # result: LLM的返回结果，temperature=0.7提高创造性
        result = self._llm.chat(messages, temperature=0.7)

        # 返回更新后的状态
        return {
            "final_response": result.get("content", ""),  # 最终回答文本
        }

    def execute_stream(self, state: AgentState) -> Generator[str, None, None]:
        """流式生成最终回答，逐块返回文本片段

        Args:
            state: 当前Agent状态（需包含query, completed_tool_calls）

        Yields:
            文本片段字符串
        """
        # query: 用户原始问题
        query = state.get("query", "")
        
        # completed_calls: 已完成的工具调用列表
        completed_calls = state.get("completed_tool_calls", [])

        # context: 构建工具调用结果的上下文文本
        context = self._build_context(query, completed_calls)
        
        # date_context: 获取当前日期信息
        date_context = self._get_date_context()

        # prompt: 构建回答生成提示词
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "agent.respond_generation",
                    {"date_context": date_context, "query": query, "context": context},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for respond_generation: %s", str(e))
        if not prompt:
            prompt = (
                f"基于以下信息回答用户问题，请给出准确、完整、有价值的回答。\n\n"
                f"{date_context}\n\n"
                f"用户问题：{query}\n\n"
                f"工具执行结果：\n{context}\n\n"
                f"要求：\n"
                f"1. 严格基于工具执行结果中的信息回答，不得编造、推测或幻觉任何未在结果中明确出现的数据\n"
                f"2. 如果工具结果包含搜索结果，请忠实整合搜索结果中的信息，不要添加搜索结果中未提及的内容\n"
                f"3. 对于天气、股价等实时数据，只引用工具结果中明确给出的数值，不要自行推算或交叉验证编造数据\n"
                f"4. 如果工具结果不足以回答，请基于已有信息给出最佳回答并明确说明信息不足的部分\n"
                f"5. 使用中文回答\n"
                f"6. 涉及日期时，请根据当前日期准确计算，不要混淆今天/明天/后天等相对日期\n"
                f"7. 回答应简洁明了，不要过度展开或添加未经证实的信息"
            )

        # messages: 构建消息列表，调用LLM流式生成回答
        messages = [{"role": "user", "content": prompt}]
        
        # 逐块返回LLM生成的文本片段
        for chunk in self._llm.chat_stream(messages, temperature=0.7):
            yield chunk

    @staticmethod
    def _build_context(query: str, completed_calls: list) -> str:
        """构建工具调用结果的上下文文本

        将所有工具调用结果格式化为可读文本，供LLM参考生成回答。

        Args:
            query: 用户问题（当前未使用，预留扩展）
            completed_calls: 已完成的工具调用列表

        Returns:
            格式化的工具结果文本
        """
        # tool_results: 工具结果文本列表
        tool_results = []
        
        # 遍历所有已完成的工具调用
        for call in completed_calls:
            if call.get("success"):
                result_data = call.get("result", {})
                if isinstance(result_data, dict):
                    inner = result_data.get("result", {})
                    if isinstance(inner, dict):
                        # 尝试提取answer字段
                        answer = inner.get("answer", "")
                        # 尝试提取results字段（搜索结果列表）
                        search_results = inner.get("results", [])
                        
                        if answer:
                            # 如果有answer字段，添加到结果列表
                            tool_results.append(f"【{call['tool_name']}回答】: {answer}")
                        
                        if search_results:
                            # 如果有search_results字段，添加前3个搜索结果
                            for sr in search_results[:3]:
                                title = sr.get("title", "")
                                snippet = sr.get("snippet", "")
                                tool_results.append(f"  - {title}: {snippet}")
                            continue
                    
                    # 其他情况，使用通用格式（截取前500字符）
                    tool_results.append(f"【{call['tool_name']}】: {str(result_data)[:500]}")
                else:
                    # 非字典类型，直接转换为字符串
                    tool_results.append(f"【{call['tool_name']}】: {str(result_data)}")

        # 返回格式化的工具结果文本，如果没有结果则返回"无工具调用结果"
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
        """初始化Agent图

        Args:
            llm: LLM客户端实例
            tool_registry: 工具注册表实例
            max_iterations: 最大迭代次数，默认5次
        """
        # _llm: LLM客户端，用于调用LLM进行推理
        self._llm = llm
        
        # _tool_registry: 工具注册表，用于获取和管理工具
        self._tool_registry = tool_registry
        
        # _max_iterations: 最大迭代次数，防止无限循环
        self._max_iterations = max_iterations
        
        # 初始化各个节点
        # _thought_node: 思考节点，分析用户问题
        self._thought_node = ThoughtNode(llm, tool_registry)
        
        # _plan_node: 规划节点，制定工具调用计划
        self._plan_node = PlanNode(llm, tool_registry)
        
        # _fast_plan_node: 快速规划节点，意图明确时使用
        self._fast_plan_node = FastPlanNode(tool_registry=tool_registry)
        
        # _act_node: 执行节点，执行工具调用
        self._act_node = ActNode(tool_registry=tool_registry)
        
        # _observe_node: 观察节点，评估工具执行结果
        self._observe_node = ObserveNode(llm)
        
        # _respond_node: 回复节点，生成最终回答
        self._respond_node = RespondNode(llm)
        
        # _trace_logger: 推理过程日志记录器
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
        """判断是否走快速路径

        快速路径条件：意图识别已明确指定工具名，且识别原因为关键词匹配或工具意图模式。
        快速路径跳过Thought和Observe节点，直接执行工具。

        Args:
            intent_info: 意图识别结果

        Returns:
            True表示走快速路径
        """
        # 如果没有意图识别信息，不走快速路径
        if not intent_info:
            return False
        
        # reason: 意图识别的原因
        reason = intent_info.get("reason", "")
        
        # tool_name: 意图识别推荐的工具名称
        tool_name = intent_info.get("tool_name", "")
        
        # 判断条件1：工具名存在，且原因为关键词匹配（实时关键词、动作关键词、企业关键词）
        if tool_name and reason in ("realtime_keyword", "action_keyword", "business_keyword"):
            return True
        
        # 判断条件2：工具名存在，且原因为工具意图模式
        if tool_name and reason == "tool_intent_pattern":
            return True
        
        # 其他情况不走快速路径
        return False

    def run(self, query: str, user_id: Optional[str] = None, session_id: Optional[str] = None, knowledge_base_id: Optional[str] = None, intent_info: Optional[Dict] = None) -> Dict[str, Any]:
        """同步执行Agent推理流程

        执行流程：
        1. 初始化Agent状态
        2. 快速路径：FastPlan -> Act -> Respond
        3. 标准路径：Thought -> Plan -> Act -> Observe(循环) -> Respond
        4. 记录推理追踪日志

        Args:
            query: 用户问题
            user_id: 用户ID
            session_id: 会话ID
            knowledge_base_id: 知识库ID
            intent_info: 意图识别信息

        Returns:
            包含response、thought_history、tool调用结果等的字典
        """
        # trace_id: 推理追踪ID，用于记录推理过程
        trace_id = None
        if self._trace_logger:
            try:
                # 启动推理追踪
                trace_id = self._trace_logger.start_trace(
                    request_id=session_id or str(uuid.uuid4()),
                    user_id=user_id or "anonymous",
                    query=query,
                )
            except Exception:
                trace_id = None

        # state: Agent推理状态字典，包含推理过程中的所有状态信息
        state: AgentState = {
            "query": query,  # 用户原始问题
            "user_id": user_id,  # 用户ID
            "session_id": session_id or str(uuid.uuid4()),  # 会话ID
            "knowledge_base_id": knowledge_base_id,  # 知识库ID
            "messages": [],  # 对话消息列表
            "current_thought": None,  # 当前思考结果
            "thought_history": [],  # 历史思考记录
            "current_plan": [],  # 当前执行计划
            "completed_step_ids": [],  # 已完成的步骤ID列表
            "current_step_index": 0,  # 当前步骤索引
            "pending_tool_calls": [],  # 待执行的工具调用列表
            "completed_tool_calls": [],  # 已完成的工具调用结果列表
            "failed_tool_calls": [],  # 失败的工具调用列表
            "observation_result": None,  # 观察节点的评估结果
            "reflection": None,  # 反思内容
            "needs_replan": False,  # 是否需要重新规划
            "decision": "",  # 当前决策
            "max_iterations": self._max_iterations,  # 最大迭代次数
            "current_iteration": 0,  # 当前迭代次数
            "error_message": None,  # 错误信息
            "tools_available": list(self._tool_registry.get_all_tools().keys()),  # 可用工具名称列表
            "final_response": None,  # 最终生成的回答
            "intent_info": intent_info,  # 意图识别信息
            "fast_path": self._is_fast_path(intent_info),  # 是否走快速路径
        }

        try:
            # 判断是否走快速路径
            if state.get("fast_path"):
                # 快速路径：直接使用FastPlanNode生成执行计划
                plan_result = self._fast_plan_node.execute(state)
                state.update(plan_result)
            else:
                # 标准路径：先执行ThoughtNode分析用户问题
                thought_result = self._thought_node.execute(state)
                state.update(thought_result)

                # 如果decision为respond，直接生成回答
                if state.get("decision") == "respond":
                    respond_result = self._respond_node.execute(state)
                    state.update(respond_result)
                    return self._format_result(state)

                # 执行PlanNode生成工具调用计划
                plan_result = self._plan_node.execute(state)
                state.update(plan_result)

            # 执行循环：Act -> Observe -> (循环)
            for _ in range(self._max_iterations):
                # 检查是否达到最大迭代次数
                if state.get("current_iteration", 0) >= self._max_iterations:
                    break

                # 执行ActNode，调用工具
                act_result = self._act_node.execute(state)
                state.update(act_result)

                # 如果decision为respond，跳出循环
                if state.get("decision") == "respond":
                    break

                # 如果decision为observe，执行ObserveNode评估结果
                if state.get("decision") == "observe":
                    observe_result = self._observe_node.execute(state)
                    state.update(observe_result)

                    # 根据观察结果决定下一步
                    if state.get("decision") == "respond":
                        # 结果足够，跳出循环
                        break
                    elif state.get("decision") == "replan":
                        # 需要重新规划
                        plan_result = self._plan_node.execute(state)
                        state.update(plan_result)

            # 执行RespondNode，生成最终回答
            respond_result = self._respond_node.execute(state)
            state.update(respond_result)

            # 记录推理追踪日志
            if trace_id and self._trace_logger:
                try:
                    self._trace_logger.log_response(trace_id, {
                        "response": state.get("final_response", "")[:200],  # 截取前200字符
                        "completed_tools": len(state.get("completed_tool_calls", [])),
                        "failed_tools": len(state.get("failed_tool_calls", [])),
                    })
                except Exception:
                    pass

        except Exception as e:
            # 异常处理：记录错误信息，返回友好的错误提示
            logger.error("Agent execution failed: %s", str(e), exc_info=True)
            state["error_message"] = str(e)
            state["final_response"] = "抱歉，处理过程中出现错误，请稍后重试。"

        # 结束推理追踪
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

        # 返回格式化的结果
        return self._format_result(state)

    def run_stream(self, query: str, user_id: Optional[str] = None, session_id: Optional[str] = None, knowledge_base_id: Optional[str] = None, intent_info: Optional[Dict] = None) -> Generator[Dict[str, Any], None, None]:
        """流式执行Agent推理流程，逐步推送推理过程事件

        与run()的区别：通过Generator逐步推送推理过程事件，
        前端可实时展示思考、规划、执行、观察等阶段。

        推送事件类型：
        - thought: 思考阶段（含快速路径标记）
        - plan: 规划阶段（含步骤列表）
        - act: 执行阶段（含工具名和目的）
        - tool_result: 工具执行结果预览
        - observe: 观察评估结果
        - respond: 生成回答阶段
        - content: 回答文本片段
        - done: 完成事件（含最终回答）
        - error: 错误事件

        Args:
            query: 用户问题
            user_id: 用户ID
            session_id: 会话ID
            knowledge_base_id: 知识库ID
            intent_info: 意图识别信息

        Yields:
            事件字典，包含type和data字段
        """
        # is_fast: 判断是否走快速路径
        is_fast = self._is_fast_path(intent_info)

        # state: Agent推理状态字典（与run方法相同）
        state: AgentState = {
            "query": query,  # 用户原始问题
            "user_id": user_id,  # 用户ID
            "session_id": session_id or str(uuid.uuid4()),  # 会话ID
            "knowledge_base_id": knowledge_base_id,  # 知识库ID
            "messages": [],  # 对话消息列表
            "current_thought": None,  # 当前思考结果
            "thought_history": [],  # 历史思考记录
            "current_plan": [],  # 当前执行计划
            "completed_step_ids": [],  # 已完成的步骤ID列表
            "current_step_index": 0,  # 当前步骤索引
            "pending_tool_calls": [],  # 待执行的工具调用列表
            "completed_tool_calls": [],  # 已完成的工具调用结果列表
            "failed_tool_calls": [],  # 失败的工具调用列表
            "observation_result": None,  # 观察节点的评估结果
            "reflection": None,  # 反思内容
            "needs_replan": False,  # 是否需要重新规划
            "decision": "",  # 当前决策
            "max_iterations": self._max_iterations,  # 最大迭代次数
            "current_iteration": 0,  # 当前迭代次数
            "error_message": None,  # 错误信息
            "tools_available": list(self._tool_registry.get_all_tools().keys()),  # 可用工具名称列表
            "final_response": None,  # 最终生成的回答
            "intent_info": intent_info,  # 意图识别信息
            "fast_path": is_fast,  # 是否走快速路径
        }

        try:
            # 判断是否走快速路径
            if is_fast:
                # 快速路径：推送thought事件，标记为fast_path
                tool_name = intent_info.get("tool_name", "web_search") if intent_info else "web_search"
                yield {"type": "thought", "data": {
                    "status": "fast_path",
                    "needs_tool": True,
                    "suggested_tools": [tool_name],
                    "reason": f"意图识别已确定: {tool_name}",
                }}

                # 执行快速规划
                plan_result = self._fast_plan_node.execute(state)
                state.update(plan_result)
            else:
                # 标准路径：推送thought事件，标记为thinking
                yield {"type": "thought", "data": {"status": "thinking"}}
                
                # 执行思考节点
                thought_result = self._thought_node.execute(state)
                state.update(thought_result)

                # 推送思考结果事件
                thought = state.get("current_thought", {})
                yield {
                    "type": "thought",
                    "data": {
                        "query": thought.get("query", ""),
                        "needs_tool": thought.get("needs_tool", True),
                        "suggested_tools": thought.get("suggested_tools", []),
                        "reason": thought.get("analysis", "")[:100],  # 截取前100字符
                    },
                }

                # 如果decision为respond，直接生成回答并返回
                if state.get("decision") == "respond":
                    yield {"type": "respond", "data": {"status": "generating"}}
                    full_response = ""
                    try:
                        # 流式生成回答
                        for chunk in self._respond_node.execute_stream(state):
                            full_response += chunk
                            yield {"type": "content", "data": {"text": chunk}}
                    except Exception as stream_err:
                        # 流式生成失败，降级为同步生成
                        logger.warning("Respond stream failed, falling back: %s", str(stream_err))
                        fallback = self._respond_node.execute(state)
                        full_response = fallback.get("final_response", "抱歉，生成回答时出现错误。")
                        yield {"type": "content", "data": {"text": full_response}}
                    state["final_response"] = full_response
                    # 推送完成事件
                    yield {"type": "done", "data": {"response": full_response, "route_type": "agent"}}
                    return

                # 推送plan事件，标记为planning
                yield {"type": "plan", "data": {"status": "planning"}}
                
                # 执行规划节点
                plan_result = self._plan_node.execute(state)
                state.update(plan_result)

            # 推送规划结果事件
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

            # 执行循环：Act -> Observe -> (循环)
            for _ in range(self._max_iterations):
                # 检查是否达到最大迭代次数
                if state.get("current_iteration", 0) >= self._max_iterations:
                    logger.warning("Agent stream reached max iterations")
                    break

                # 获取当前计划步骤
                plan_steps = state.get("current_plan", [])
                step_index = state.get("current_step_index", 0)

                # 检查步骤索引是否超出范围
                if step_index >= len(plan_steps):
                    break

                # 推送act事件，标记为executing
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

                # 执行工具调用
                act_result = self._act_node.execute(state)
                state.update(act_result)

                # 推送工具执行结果事件
                completed = state.get("completed_tool_calls", [])
                if completed:
                    latest = completed[-1]
                    result_preview = ""
                    result_data = latest.get("result", {})
                    # 尝试提取结果预览
                    if isinstance(result_data, dict) and result_data.get("success"):
                        inner = result_data.get("result", {})
                        if isinstance(inner, dict):
                            # 提取answer字段或total_results字段
                            result_preview = inner.get("answer", "")[:200] or f"获取到{inner.get('total_results', 0)}条结果"
                    yield {
                        "type": "tool_result",
                        "data": {
                            "tool": latest.get("tool_name"),
                            "success": latest.get("success"),
                            "result_preview": result_preview,  # 结果预览（前200字符）
                        },
                    }

                # 检查decision
                decision = state.get("decision", "respond")
                if decision == "respond":
                    break

                # 如果decision为observe，执行观察节点
                if decision == "observe":
                    # 推送observe事件，标记为observing
                    yield {"type": "observe", "data": {"status": "observing"}}
                    
                    # 执行观察节点
                    observe_result = self._observe_node.execute(state)
                    state.update(observe_result)
                    
                    # 推送观察结果事件
                    yield {"type": "observe", "data": state.get("observation_result", {})}

                    # 根据观察结果决定下一步
                    obs_decision = state.get("decision", "respond")
                    if obs_decision == "respond":
                        # 结果足够，跳出循环
                        break
                    elif obs_decision == "replan":
                        # 需要重新规划
                        yield {"type": "plan", "data": {"status": "replanning"}}
                        plan_result = self._plan_node.execute(state)
                        state.update(plan_result)
                        
                        # 推送新的规划结果事件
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

            # 推送respond事件，标记为generating
            yield {"type": "respond", "data": {"status": "generating"}}
            full_response = ""
            try:
                # 流式生成最终回答
                for chunk in self._respond_node.execute_stream(state):
                    full_response += chunk
                    yield {"type": "content", "data": {"text": chunk}}
            except Exception as stream_err:
                # 流式生成失败，降级为同步生成
                logger.warning("Final respond stream failed, falling back: %s", str(stream_err))
                fallback = self._respond_node.execute(state)
                full_response = fallback.get("final_response", "抱歉，生成回答时出现错误。")
                yield {"type": "content", "data": {"text": full_response}}

            # 更新最终回答
            state["final_response"] = full_response
            
            # 推送完成事件
            yield {"type": "done", "data": {"response": full_response, "route_type": "agent"}}

        except Exception as e:
            # 异常处理：推送error事件
            logger.error("Agent stream execution failed: %s", str(e), exc_info=True)
            yield {"type": "error", "data": {"message": f"Agent执行失败: {str(e)}"}}

    @staticmethod
    def _format_result(state: AgentState) -> Dict[str, Any]:
        """格式化Agent执行结果，提取关键信息返回

        Args:
            state: 最终Agent状态

        Returns:
            包含response、thought_history、tool调用结果、迭代次数、错误信息的字典
        """
        return {
            "response": state.get("final_response", ""),  # 最终回答
            "thought_history": state.get("thought_history", []),  # 思考历史记录
            "completed_tool_calls": state.get("completed_tool_calls", []),  # 成功的工具调用列表
            "failed_tool_calls": state.get("failed_tool_calls", []),  # 失败的工具调用列表
            "current_iteration": state.get("current_iteration", 0),  # 当前迭代次数
            "error_message": state.get("error_message"),  # 错误信息（如果有）
        }
