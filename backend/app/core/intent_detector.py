"""
意图识别模块

本模块负责分析用户查询的意图类型，为SmartRouter智能路由提供决策依据。

意图类型：
- KNOWLEDGE_QA: 知识库问答，使用RAG检索回答
- TOOL_CALL: 工具调用，使用Agent执行工具（联网搜索、企业系统等）
- CHITCHAT: 闲聊，直接使用LLM生成回复
- UNKNOWN: 未知意图，默认走RAG路径

三级递进识别策略：

第一层 - 上下文与否定模式（最高优先级，防止误判）：
  1. 空查询检测
  2. 拼写纠错预处理
  3. 知识库元数据模式匹配（如"有几个文档"）
  4. 文档上下文模式匹配（如"文件说了什么"）
  5. 文件上下文标记（has_files=True时直接走RAG）
  6. 追问模式匹配（如"总结一下"、"详细说"）
  7. 否定工具模式（如"什么是天气"是知识查询而非工具调用）
  8. 闲聊否定工具模式（如"不用搜索"）

第二层 - 关键词匹配（快速精确匹配，O(n)遍历）：
  9. 实时性关键词匹配（天气、股票等 -> TOOL_CALL）
  10. 操作性关键词匹配（"帮我查"、"搜索" -> TOOL_CALL）
  11. 企业业务关键词匹配（考勤、订单 -> KNOWLEDGE_QA）
  12. 知识查询模式匹配（"什么是"、"为什么" -> KNOWLEDGE_QA）
  13. 闲聊模式匹配（打招呼、感谢 -> CHITCHAT）
  14. 工具意图语义模式匹配（"明天天气怎么样"等复合表达 -> TOOL_CALL）
  15. 多步骤指示器匹配（"然后"、"接着" -> TOOL_CALL）
  16. 短文本非疑问句检测 -> CHITCHAT

第三层 - LLM语义理解（兜底，仅对上述规则均未命中的查询调用）

优化目标：将LLM调用率从~40%降至~10%，提升响应速度并降低成本
"""

import json
import re
import time
from enum import Enum
from typing import Dict, List, Optional, Tuple

from app.utils.logger import logger


class IntentType(Enum):
    """意图类型枚举"""
    KNOWLEDGE_QA = "knowledge_qa"  # 知识库问答，走RAG路径
    TOOL_CALL = "tool_call"        # 工具调用，走Agent路径
    CHITCHAT = "chitchat"          # 闲聊，走LLM直接回复路径
    UNKNOWN = "unknown"            # 未知意图，默认走RAG路径


class IntentMetrics:
    """
    意图识别指标采集器

    采集维度：
    - 各意图类型的识别次数和占比
    - 各识别原因的分布
    - 识别延迟分布
    - LLM调用率

    使用方式：
        IntentMetrics.record(intent, reason, confidence, latency_ms, used_llm)
        stats = IntentMetrics.get_stats()
    """

    _stats = {
        "total_calls": 0,
        "intent_counts": {},
        "reason_counts": {},
        "llm_calls": 0,
        "total_latency_ms": 0.0,
    }

    @classmethod
    def record(cls, intent: IntentType, reason: str, confidence: float, latency_ms: float, used_llm: bool = False):
        """
        记录一次意图识别结果

        Args:
            intent: 识别出的意图类型（KNOWLEDGE_QA/TOOL_CALL/CHITCHAT/UNKNOWN）
            reason: 识别原因，如"realtime_keyword"、"knowledge_pattern"等
            confidence: 置信度分数，范围0.0-1.0
            latency_ms: 本次识别耗时（毫秒）
            used_llm: 是否使用了LLM进行语义理解
        """
        cls._stats["total_calls"] += 1
        intent_name = intent.value
        cls._stats["intent_counts"][intent_name] = cls._stats["intent_counts"].get(intent_name, 0) + 1
        cls._stats["reason_counts"][reason] = cls._stats["reason_counts"].get(reason, 0) + 1
        cls._stats["total_latency_ms"] += latency_ms
        if used_llm:
            cls._stats["llm_calls"] += 1

    @classmethod
    def get_stats(cls) -> Dict:
        """
        获取当前统计信息

        Returns:
            统计字典，包含：
            - total_calls: 总调用次数
            - intent_distribution: 各意图类型的分布
            - reason_distribution: 各识别原因的分布
            - avg_latency_ms: 平均延迟（毫秒）
            - llm_call_rate: LLM调用率（0.0-1.0）
        """
        total = cls._stats["total_calls"]
        if total == 0:
            return {"total_calls": 0}

        avg_latency = cls._stats["total_latency_ms"] / total
        llm_rate = cls._stats["llm_calls"] / total

        return {
            "total_calls": total,
            "intent_distribution": dict(cls._stats["intent_counts"]),
            "reason_distribution": dict(cls._stats["reason_counts"]),
            "avg_latency_ms": round(avg_latency, 2),
            "llm_call_rate": round(llm_rate, 4),
        }

    @classmethod
    def reset(cls):
        """重置统计信息，清空所有计数器"""
        cls._stats = {
            "total_calls": 0,
            "intent_counts": {},
            "reason_counts": {},
            "llm_calls": 0,
            "total_latency_ms": 0.0,
        }


class IntentDetector:
    """
    意图识别器 - 三级递进识别，为智能路由提供决策依据

    第一层 - 上下文与否定模式（_layer1_context_and_negation）：
      最高优先级，防止后续层误判。
      - 知识库元数据/文档上下文/追问/否定工具模式
      - 特点：需要优先检测，避免"什么是天气"被误判为工具调用

    第二层 - 关键词与语义模式（_layer2_keyword_and_pattern）：
      快速精确匹配，覆盖大部分常见查询。
      - 关键词匹配（in）：实时性关键词、操作性关键词、业务关键词
        特点：O(n)遍历，速度极快，适合精确词匹配
      - 语义模式匹配（正则）：知识查询模式、闲聊模式、工具意图复合表达
        特点：可匹配"明天天气怎么样"等复合表达，是关键词匹配的语义补充

    第三层 - LLM语义理解（_layer3_llm）：
      兜底策略，仅对前两层均未命中的查询调用。
      - 目标：将LLM调用率控制在~10%以内

    关键优化点：
    - 关键词与语义模式明确分层，关键词优先（速度快）
    - TOOL_INTENT_PATTERNS仅保留复合表达，简单关键词统一由REALTIME_KEYWORDS处理
    - 否定模式前置，避免误判
    - 置信度评分，为路由决策提供细粒度依据
    """

    REALTIME_KEYWORDS: Dict[str, List[str]] = {
        """
        实时性关键词映射表 - 按工具类型分组

        设计思路：
        - web_search: 需要联网搜索的实时信息（天气、新闻、股价等）
        - crm_sales: CRM/销售系统相关查询（订单、客户、销售额等）
        - oa_attendance: OA/考勤系统相关查询（打卡、请假、加班等）

        匹配策略：
        - web_search类关键词直接匹配为TOOL_CALL（天然需要实时数据）
        - crm_sales/oa_attendance类关键词需要额外操作性关键词确认
        """
        "web_search": [
            "最新", "今天", "最近", "新闻", "实时", "当前", "现在",
            "明天", "后天", "昨天", "本周", "上周", "下周", "这周",
            "天气", "气温", "温度", "下雨", "下雪", "台风", "暴雨",
            "汇率", "股价", "股票", "基金", "行情", "指数", "涨跌",
            "热搜", "热点", "事件", "发生了", "出了什么",
            "油价", "金价", "房价", "物价",
            "航班", "高铁", "火车", "机票",
            "比赛", "赛事", "比分", "积分榜",
        ],
        "crm_sales": [
            "订单", "销售额", "客户", "销售数据", "营收", "业绩", "合同",
            "订单状态", "订单查询", "客户信息", "销售报表",
        ],
        "oa_attendance": [
            "考勤", "打卡", "请假", "加班", "出勤", "工时",
            "调休", "年假", "事假", "病假",
            "早退", "迟到", "旷工", "缺勤", "漏打卡",
        ],
    }

    BUSINESS_KEYWORDS: List[str] = [
        "考勤", "打卡", "加班", "出勤", "工时",
        "调休", "年假", "事假", "病假",
        "早退", "迟到", "旷工", "缺勤", "漏打卡",
        "订单", "销售额", "客户", "营收", "业绩", "合同",
        "工资", "薪资", "报销", "补贴", "社保",
        "入职", "离职", "转正", "试用期",
    ]

    BUSINESS_PATTERNS: List[str] = [
        r"请.*假",
        r"休.*假",
        r"几.*天.*假",
    ]

    ACTION_KEYWORDS: List[str] = [
        "帮我查", "查一下", "搜索", "搜一下", "查查", "查询",
        "帮我找", "找一下", "看看", "看一下",
        "帮我算", "计算", "算一下",
        "帮我生成", "生成一份", "帮我写", "帮我制作",
    ]

    TOOL_INTENT_PATTERNS = [
        r"几度",
        r"下雨吗",
        r"下雪吗",
        r"明天.*[咋怎好]样",
        r"明天.*如何",
        r"后天.*[咋怎好]样",
        r"后天.*如何",
        r"今天.*[咋怎好]样",
        r"今天.*如何",
        r"最近.*吗",
        r"有没有.*新闻",
        r"油价",
        r"金价",
        r"航班",
        r"比赛",
        r"比分",
        r"积分",
    ]

    KNOWLEDGE_PATTERNS = [
        r"什么是",
        r"如何理解",
        r"怎么理解",
        r"为什么",
        r"解释",
        r"说明一下",
        r"介绍一下",
        r"定义是",
        r"原理",
        r"有什么区别",
        r"有什么不同",
        r"对比.*和",
        r"比较.*和",
        r"分析一下",
        r"总结一下",
        r"概括",
        r"概述",
    ]

    FOLLOW_UP_PATTERNS = [
        r"摘要",
        r"总结",
        r"概括",
        r"简述",
        r"简要说",
        r"详细说",
        r"详细点",
        r"展开说",
        r"展开讲",
        r"具体点",
        r"再说一遍",
        r"重新说",
        r"换个说法",
        r"太长了",
        r"太长",
        r"内容太长",
        r"精简",
        r"提炼",
        r"归纳",
        r"梳理",
        r"重点",
        r"核心要点",
        r"关键信息",
        r"主要.*内容",
        r"刚才.*说",
        r"上面.*说",
        r"前面.*说",
        r"上一.*问题",
        r"接着.*说",
        r"继续",
        r"还有呢",
        r"然后呢",
    ]

    DOCUMENT_PATTERNS = [
        r"文件",
        r"文档",
        r"资料",
        r"上传的",
        r"附件",
        r"两个文件",
        r"这几个",
        r"这几个文件",
        r"这些文档",
        r"文件.*说",
        r"文档.*说",
        r"文件.*内容",
        r"文档.*内容",
        r"文件.*提到",
        r"文档.*提到",
        r"说了什么",
        r"讲了什么",
        r"写了什么",
    ]

    KB_CONTEXT_PATTERNS = [
        r"知识库.*查",
        r"知识库.*找",
        r"知识库.*搜",
        r"库里.*查",
        r"库里.*找",
        r"库里.*搜",
        r"知识库.*问",
        r"在知识库",
        r"从知识库",
        r"查.*知识库",
        r"找.*知识库",
        r"搜.*知识库",
        r"问.*知识库",
        r"查.*库里",
        r"找.*库里",
        r"搜.*库里",
        r"问.*库里",
        r"知识库.*里",
        r"知识库.*中",
    ]

    KB_METADATA_PATTERNS = [
        r"几个文档",
        r"多少文档",
        r"多少个文档",
        r"有几.*文档",
        r"有多少.*文档",
        r"文档数量",
        r"文档数",
        r"有哪些文档",
        r"有什么文档",
        r"文档列表",
        r"文档清单",
        r"包含.*文档",
        r"知识库.*文档",
        r"库里.*文档",
        r"里面.*文档",
        r"几个文件",
        r"多少文件",
        r"有多少.*文件",
        r"有哪些文件",
        r"文件列表",
        r"文件数量",
        r"知识库.*介绍",
        r"知识库.*概况",
        r"知识库.*信息",
        r"知识库.*概述",
    ]

    CHITCHAT_PATTERNS = [
        r"^(你好|hi|hello|hey|嗨|哈喽)\s*[!！。.？?]*$",
        r"^(谢谢|感谢|thanks|thx)\s*[!！。.？?]*$",
        r"^(再见|拜拜|bye|goodbye)\s*[!！。.？?]*$",
        r"^(你是谁|你叫什么|你的名字)\s*[?？]*$",
        r"^(早上好|下午好|晚上好|早安|晚安)\s*[!！。.？?]*$",
        r"^(辛苦了|打扰了|不好意思)\s*[!！。.？?]*$",
        r"^(好的|明白|知道了|收到|ok)\s*[!！。.]*$",
        r"星期几",
        r"几号",
    ]

    NEGATIVE_TOOL_PATTERNS = [
        r"什么是.*天气",
        r"天气.*原理",
        r"天气.*形成",
        r"什么是.*股票",
        r"股票.*原理",
        r"什么是.*汇率",
    ]

    CHITCHAT_NEGATIVE_PATTERNS = [
        r"不想.*搜索",
        r"不想.*查",
        r"随便聊聊",
        r"只是聊聊",
        r"不用搜索",
        r"不用查",
    ]

    MULTI_STEP_INDICATORS = [
        r"然后",
        r"接着",
        r"之后",
        r"并且",
        r"同时",
        r"还需要",
        r"帮我.*并",
        r"先.*再",
        r"不仅.*还",
    ]

    SPELL_CORRECTION_MAP = {
        "天汽": "天气",
        "天起": "天气",
        "汽温": "气温",
        "温渡": "温度",
        "下与": "下雨",
        "下雪": "下雪",
        "台封": "台风",
        "汇绿": "汇率",
        "骨票": "股票",
        "骨价": "股价",
        "基今": "基金",
        "行请": "行情",
        "指数": "指数",
        "新文": "新闻",
        "资询": "资讯",
        "航般": "航班",
        "比塞": "比赛",
        "比份": "比分",
        "考秦": "考勤",
        "打咔": "打卡",
        "请加": "请假",
        "假班": "加班",
        "工时": "工时",
        "调休": "调休",
        "年架": "年假",
        "早退": "早退",
        "池到": "迟到",
        "旷工": "旷工",
        "订丹": "订单",
        "消售": "销售",
        "消售额": "销售额",
        "客护": "客户",
        "营受": "营收",
        "页积": "业绩",
        "合通": "合同",
        "工姿": "工资",
        "薪资": "薪资",
        "报消": "报销",
        "入值": "入职",
        "理职": "离职",
        "赚正": "转正",
        "试岗期": "试用期",
        "文档": "文档",
        "文件": "文件",
        "知识库": "知识库",
        "查寻": "查询",
        "搜所": "搜索",
        "收索": "搜索",
        "检所": "检索",
        "总接": "总结",
        "概阔": "概括",
        "概术": "概述",
        "解试": "解释",
        "说明": "说明",
    }

    _llm_client = None

    CONFIDENCE_CALIBRATION: Dict[str, float] = {
        "kb_metadata_pattern": 0.95,
        "has_file_context": 0.95,
        "kb_context_pattern": 0.92,
        "kb_document_context": 0.92,
        "document_pattern": 0.90,
        "follow_up_pattern": 0.88,
        "chitchat_pattern": 0.88,
        "action_keyword_with_kb": 0.88,
        "realtime_keyword": 0.85,
        "knowledge_negative_tool": 0.85,
        "chitchat_negative_tool": 0.85,
        "business_keyword": 0.82,
        "business_pattern": 0.82,
        "action_keyword": 0.78,
        "knowledge_pattern": 0.78,
        "tool_intent_pattern": 0.72,
        "llm_semantic": 0.70,
        "multi_step": 0.60,
        "short_non_question": 0.50,
        "default_to_knowledge": 0.30,
        "空查询": 0.00,
    }

    @classmethod
    def set_llm_client(cls, llm_client):
        """
        设置LLM客户端实例

        Args:
            llm_client: LLM客户端实例，用于第三层语义理解
        """
        cls._llm_client = llm_client

    @classmethod
    def _get_prompt_manager(cls):
        """获取PromptManager单例"""
        from app.utils.helpers import get_prompt_manager as _gpm
        return _gpm()

    @classmethod
    def _calibrate_confidence(cls, confidence: float, reason: str, query: str) -> float:
        """
        置信度校准

        基于识别原因的可靠性等级和查询上下文对置信度进行校准：
        1. 使用预定义的校准映射表作为基准值
        2. 查询长度过短时降低置信度（信息不足）
        3. 查询包含多个匹配信号时提升置信度

        Args:
            confidence: 原始置信度（通常由匹配规则直接给出）
            reason: 识别原因，用于查表获取基准置信度
            query: 用户查询文本，用于长度校验

        Returns:
            校准后的置信度，范围[0.0, 1.0]
        """
        calibrated = cls.CONFIDENCE_CALIBRATION.get(reason, confidence)

        if len(query.strip()) <= 3 and reason not in ("空查询", "chitchat_pattern"):
            calibrated *= 0.85

        return round(min(max(calibrated, 0.0), 1.0), 2)

    @classmethod
    def _correct_spelling(cls, query: str) -> Tuple[str, bool]:
        """
        拼写纠错预处理

        基于常见同音字/形近字映射表对查询文本进行纠错。
        仅替换映射表中存在的错误词，不改变其他文本内容。

        Args:
            query: 原始查询文本

        Returns:
            (纠正后的文本, 是否进行了纠正) 元组
        """
        corrected = query
        has_correction = False

        for wrong, right in cls.SPELL_CORRECTION_MAP.items():
            if wrong != right and wrong in corrected:
                corrected = corrected.replace(wrong, right)
                has_correction = True

        if has_correction:
            logger.debug("Spell correction: '%s' -> '%s'", query, corrected)

        return corrected, has_correction

    @classmethod
    def _record_and_return(
        cls,
        intent: IntentType,
        meta: Dict,
        detect_start: float,
        used_llm: bool = False,
        query: str = "",
    ) -> Tuple[IntentType, Dict]:
        """
        统一记录指标并返回结果

        避免在每个return点重复代码，统一处理：
        1. 计算识别延迟
        2. 校准置信度
        3. 记录指标到IntentMetrics
        4. 返回结果

        Args:
            intent: 识别出的意图类型
            meta: 元信息字典（包含reason、confidence等）
            detect_start: 识别开始时间戳（用于计算延迟）
            used_llm: 是否使用了LLM
            query: 用户查询文本（用于置信度校准）

        Returns:
            (意图类型, 元信息字典) 元组
        """
        _latency_ms = (time.monotonic() - detect_start) * 1000
        reason = meta.get("reason", "unknown")
        original_confidence = meta.get("confidence", 0.0)
        calibrated_confidence = cls._calibrate_confidence(original_confidence, reason, query)
        meta["confidence"] = calibrated_confidence
        meta["original_confidence"] = original_confidence
        IntentMetrics.record(
            intent, reason, calibrated_confidence, _latency_ms, used_llm=used_llm,
        )
        return intent, meta

    @classmethod
    def detect(cls, query: str, has_files: bool = False, knowledge_base_id: Optional[str] = None) -> Tuple[IntentType, Dict]:
        """
        意图识别主入口 - 三级递进识别

        处理流程：
        1. 空查询检测 -> 返回UNKNOWN
        2. 拼写纠错预处理
        3. 第一层：上下文与否定模式（防止误判，最高优先级）
        4. 第二层：关键词与语义模式匹配（快速精确匹配）
        5. 第三层：LLM语义理解（兜底）
        6. 默认返回KNOWLEDGE_QA

        Args:
            query: 用户查询文本
            has_files: 是否包含文件上下文（上传文件时为True）
            knowledge_base_id: 知识库ID，存在时提升知识库相关查询的优先级

        Returns:
            (意图类型, 元信息字典) 元组
            元信息包含：
            - reason: 识别原因
            - confidence: 校准后置信度
            - original_confidence: 原始置信度
            - tool_name: 推荐工具名（仅TOOL_CALL时）
            - is_kb_metadata: 是否为知识库元数据查询
        """
        _detect_start = time.monotonic()

        if not query or not query.strip():
            return cls._record_and_return(
                IntentType.UNKNOWN, {"reason": "空查询", "confidence": 0.0}, _detect_start, query="",
            )

        query, was_corrected = cls._correct_spelling(query)

        result = cls._layer1_context_and_negation(query, has_files, knowledge_base_id)
        if result is not None:
            return cls._record_and_return(result[0], result[1], _detect_start, query=query)

        result = cls._layer2_keyword_and_pattern(query, knowledge_base_id)
        if result is not None:
            return cls._record_and_return(result[0], result[1], _detect_start, query=query)

        result = cls._layer3_llm(query, knowledge_base_id)
        if result is not None:
            return cls._record_and_return(result[0], result[1], _detect_start, used_llm=True, query=query)

        return cls._record_and_return(
            IntentType.KNOWLEDGE_QA, {"reason": "default_to_knowledge", "confidence": 0.3}, _detect_start, query=query,
        )

    @classmethod
    def _layer1_context_and_negation(cls, query: str, has_files: bool, knowledge_base_id: Optional[str] = None) -> Optional[Tuple[IntentType, Dict]]:
        """
        第一层：上下文与否定模式检测

        最高优先级，防止后续层误判。检测顺序按优先级排列：

        检测顺序：
        1. 知识库上下文模式（KB_CONTEXT_PATTERNS）- 最高优先级
           如"查一下知识库"、"从知识库找"等
        2. 知识库元数据模式（KB_METADATA_PATTERNS）
           如"有几个文档"、"文档列表"等，返回is_kb_metadata=True标记
        3. 文档上下文模式（DOCUMENT_PATTERNS）
           如"文件说了什么"、"文档内容"等
        4. 文件上传标记（has_files=True）
           用户上传文件时直接走RAG
        5. 知识库选择标记（knowledge_base_id存在）
           用户选择了知识库时直接走RAG，严格从知识库检索
        6. 追问模式（FOLLOW_UP_PATTERNS）
           如"总结一下"、"详细说"等
        7. 否定工具模式（NEGATIVE_TOOL_PATTERNS）
           如"什么是天气"是知识查询而非工具调用
        8. 闲聊否定工具模式（CHITCHAT_NEGATIVE_PATTERNS）
           如"不用搜索"、"随便聊聊"等

        Args:
            query: 用户查询文本
            has_files: 是否包含文件上下文
            knowledge_base_id: 知识库ID

        Returns:
            匹配成功返回(意图类型, 元信息)元组，否则返回None
        """
        for pattern in cls.KB_CONTEXT_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "kb_context_pattern",
                    "confidence": 0.92,
                }

        if knowledge_base_id:
            for pattern in cls.DOCUMENT_PATTERNS:
                if re.search(pattern, query, re.IGNORECASE):
                    return IntentType.KNOWLEDGE_QA, {
                        "reason": "kb_document_context",
                        "confidence": 0.92,
                    }
        for pattern in cls.KB_METADATA_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "kb_metadata_pattern",
                    "confidence": 0.95,
                    "is_kb_metadata": True,
                }

        for pattern in cls.DOCUMENT_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "document_pattern",
                    "confidence": 0.9,
                }

        if has_files:
            return IntentType.KNOWLEDGE_QA, {
                "reason": "has_file_context",
                "confidence": 0.95,
            }

        if knowledge_base_id:
            return IntentType.KNOWLEDGE_QA, {
                "reason": "kb_selected",
                "confidence": 0.93,
            }

        for pattern in cls.FOLLOW_UP_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "follow_up_pattern",
                    "confidence": 0.9,
                }

        for pattern in cls.NEGATIVE_TOOL_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "knowledge_negative_tool",
                    "confidence": 0.85,
                }

        for pattern in cls.CHITCHAT_NEGATIVE_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.CHITCHAT, {
                    "reason": "chitchat_negative_tool",
                    "confidence": 0.85,
                }

        return None

    @classmethod
    def _layer2_keyword_and_pattern(cls, query: str, knowledge_base_id: Optional[str] = None) -> Optional[Tuple[IntentType, Dict]]:
        """
        第二层：关键词与语义模式匹配

        先执行关键词精确匹配（速度快），再执行语义模式匹配（处理复合表达）。
        当knowledge_base_id存在时，操作性关键词（"帮我查"、"搜索"）路由到RAG而非Agent，
        因为用户在知识库上下文中明确期望从知识库检索。

        检测顺序（按优先级）：
        1. 实时性关键词匹配（_match_realtime_keywords）
           天气、股票等 -> TOOL_CALL
        2. 操作性关键词匹配（ACTION_KEYWORDS）
           有知识库上下文 -> KNOWLEDGE_QA，否则 -> TOOL_CALL
        3. 企业业务关键词匹配（BUSINESS_KEYWORDS）
           考勤、订单等 -> KNOWLEDGE_QA
        4. 知识查询模式匹配（KNOWLEDGE_PATTERNS）
           "什么是"、"为什么"等 -> KNOWLEDGE_QA
        5. 闲聊模式匹配（CHITCHAT_PATTERNS）
           打招呼、感谢等 -> CHITCHAT
        6. 工具意图语义模式匹配（TOOL_INTENT_PATTERNS）
           "明天天气怎么样"等复合表达 -> TOOL_CALL
        7. 多步骤指示器匹配（MULTI_STEP_INDICATORS）
           "然后"、"接着"等 -> TOOL_CALL
        8. 企业业务语义模式匹配（BUSINESS_PATTERNS）
           "请几天假"等 -> KNOWLEDGE_QA
        9. 短文本非疑问句检测
           长度<=10且无疑问词 -> CHITCHAT

        Args:
            query: 用户查询文本
            knowledge_base_id: 知识库ID

        Returns:
            匹配成功返回(意图类型, 元信息)元组，否则返回None
        """

        tool_name, matched_keyword, confidence = cls._match_realtime_keywords(query)
        if tool_name:
            if knowledge_base_id:
                logger.debug("Realtime keyword matched but kb selected: %s -> RAG", matched_keyword)
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "realtime_keyword_with_kb",
                    "matched_keyword": matched_keyword,
                    "confidence": 0.88,
                }
            logger.debug("Realtime keyword matched: %s -> %s (confidence=%.2f)", matched_keyword, tool_name, confidence)
            return IntentType.TOOL_CALL, {
                "reason": "realtime_keyword",
                "tool_name": tool_name,
                "matched_keyword": matched_keyword,
                "confidence": confidence,
            }

        for pattern in cls.ACTION_KEYWORDS:
            if pattern in query:
                if knowledge_base_id:
                    logger.debug("Action keyword matched but kb selected: %s -> RAG", pattern)
                    return IntentType.KNOWLEDGE_QA, {
                        "reason": "action_keyword_with_kb",
                        "matched_keyword": pattern,
                        "confidence": 0.88,
                    }
                tool_name = cls._infer_tool_from_context(query)
                logger.debug("Action keyword matched: %s -> %s", pattern, tool_name)
                return IntentType.TOOL_CALL, {
                    "reason": "action_keyword",
                    "tool_name": tool_name,
                    "matched_keyword": pattern,
                    "confidence": 0.8,
                }

        for keyword in cls.BUSINESS_KEYWORDS:
            if keyword in query:
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "business_keyword",
                    "confidence": 0.85,
                }

        for pattern in cls.KNOWLEDGE_PATTERNS:
            if re.search(pattern, query):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "knowledge_pattern",
                    "confidence": 0.8,
                }

        for pattern in cls.CHITCHAT_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.CHITCHAT, {
                    "reason": "chitchat_pattern",
                    "confidence": 0.9,
                }

        for pattern in cls.TOOL_INTENT_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                if knowledge_base_id:
                    logger.debug("Tool intent pattern matched but kb selected: %s -> RAG", pattern)
                    return IntentType.KNOWLEDGE_QA, {
                        "reason": "tool_intent_pattern_with_kb",
                        "matched_pattern": pattern,
                        "confidence": 0.85,
                    }
                tool_name = cls._infer_tool_from_context(query)
                logger.debug("Tool intent pattern matched: %s -> %s", pattern, tool_name)
                return IntentType.TOOL_CALL, {
                    "reason": "tool_intent_pattern",
                    "matched_pattern": pattern,
                    "tool_name": tool_name,
                    "confidence": 0.75,
                }

        for indicator in cls.MULTI_STEP_INDICATORS:
            if re.search(indicator, query):
                if knowledge_base_id:
                    logger.debug("Multi step indicator matched but kb selected: %s -> RAG", indicator)
                    return IntentType.KNOWLEDGE_QA, {
                        "reason": "multi_step_with_kb",
                        "indicator": indicator,
                        "confidence": 0.8,
                    }
                return IntentType.TOOL_CALL, {
                    "reason": "multi_step",
                    "indicator": indicator,
                    "tool_name": "web_search",
                    "confidence": 0.6,
                }

        for pattern in cls.BUSINESS_PATTERNS:
            if re.search(pattern, query):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "business_pattern",
                    "confidence": 0.85,
                }

        if len(query.strip()) <= 10:
            has_question = any(c in query for c in "?？吗呢吧")
            if not has_question:
                return IntentType.CHITCHAT, {
                    "reason": "short_non_question",
                    "confidence": 0.5,
                }

        return None

    @classmethod
    def _layer3_llm(cls, query: str, knowledge_base_id: Optional[str] = None) -> Optional[Tuple[IntentType, Dict]]:
        """
        第三层：LLM语义理解（兜底）

        仅对第一层和第二层均未命中的查询调用LLM。
        目标：将LLM调用率控制在~10%以内。

        Args:
            query: 用户查询文本
            knowledge_base_id: 知识库ID，存在时提示LLM优先考虑知识库问答

        Returns:
            匹配成功返回(意图类型, 元信息)元组，否则返回None
        """
        return cls._llm_detect(query, knowledge_base_id)

    @classmethod
    def _match_realtime_keywords(cls, query: str) -> Tuple[Optional[str], Optional[str], float]:
        """
        匹配实时性关键词

        消歧策略：
        - web_search类关键词（天气/新闻/股价等）：直接匹配为TOOL_CALL，
          因为这些信息天然需要实时数据源
        - crm_sales/oa_attendance类关键词（订单/考勤等）：需要额外上下文确认，
          仅当查询中同时包含操作性关键词（如"帮我查"、"查一下"）时才判定为TOOL_CALL，
          否则归入KNOWLEDGE_QA，因为用户可能只是在询问相关知识

        知识库上下文优先：
        - 如果查询中明确提到"知识库"，即使包含实时性关键词也不走工具调用

        Args:
            query: 用户查询文本

        Returns:
            (工具名, 匹配关键词, 置信度) 元组
            未匹配时返回 (None, None, 0.0)
        """
        kb_indicators = ["知识库", "库里", "文档库"]
        has_kb_context = any(indicator in query for indicator in kb_indicators)
        if has_kb_context:
            return None, None, 0.0

        for tool_name, keywords in cls.REALTIME_KEYWORDS.items():
            for keyword in keywords:
                if keyword in query:
                    if tool_name == "web_search":
                        confidence = 0.9
                        return tool_name, keyword, confidence

                    has_action_context = any(action in query for action in cls.ACTION_KEYWORDS)
                    if has_action_context:
                        confidence = 0.85
                        return tool_name, keyword, confidence

        return None, None, 0.0

    @classmethod
    def _infer_tool_from_context(cls, query: str) -> str:
        """
        从查询上下文推断工具名称

        遍历REALTIME_KEYWORDS，返回第一个匹配的工具名。
        如果没有匹配，默认返回"web_search"。

        Args:
            query: 用户查询文本

        Returns:
            工具名称字符串
        """
        for tool_name, keywords in cls.REALTIME_KEYWORDS.items():
            for keyword in keywords:
                if keyword in query:
                    return tool_name
        return "web_search"

    @classmethod
    def _llm_detect(cls, query: str, knowledge_base_id: Optional[str] = None) -> Optional[Tuple[IntentType, Dict]]:
        """
        使用LLM进行意图识别

        处理流程：
        1. 检查LLM客户端是否可用
        2. 尝试从PromptManager加载意图识别Prompt模板
        3. 如果PromptManager不可用，使用默认Prompt
        4. 调用LLM获取意图识别结果
        5. 解析JSON响应，返回对应的意图类型

        Args:
            query: 用户查询文本
            knowledge_base_id: 知识库ID，存在时提示LLM优先考虑知识库问答

        Returns:
            匹配成功返回(意图类型, 元信息)元组，否则返回None
        """
        if cls._llm_client is None:
            return None

        try:
            prompt = None
            pm = cls._get_prompt_manager()
            if pm:
                try:
                    prompt = pm.render(
                        "agent.intent_detection",
                        {"query": query, "has_knowledge_base": bool(knowledge_base_id)},
                    )
                except Exception as e:
                    logger.warning("PromptManager render failed for intent_detection: %s", str(e))
            if not prompt:
                kb_hint = ""
                if knowledge_base_id:
                    kb_hint = (
                        "\n重要提示：用户当前已选择知识库，应优先从知识库中检索回答，"
                        "除非查询明确需要实时数据（如当前天气、最新新闻），否则应判定为knowledge_qa。\n"
                    )
                prompt = (
                    f"判断以下用户查询的意图类型，只需返回JSON：\n\n"
                    f'用户查询："{query}"\n'
                    f"{kb_hint}\n"
                    f"意图类型：\n"
                    f"- tool_call: 需要实时数据或外部工具（天气/新闻/搜索/CRM/OA等）\n"
                    f"- knowledge_qa: 知识性问答，可基于已有知识回答\n"
                    f"- chitchat: 闲聊打招呼\n\n"
                    f'返回：{{"intent": "tool_call/knowledge_qa/chitchat", "reason": "原因", "tool_name": "工具名(仅tool_call)"}}\n'
                    f"tool_name: web_search/crm_sales/oa_attendance"
                )

            messages = [{"role": "user", "content": prompt}]
            result = cls._llm_client.chat(messages, temperature=0.1, max_tokens=200)

            content = result.get("content", "")
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                intent_str = parsed.get("intent", "")

                if intent_str == "tool_call":
                    return IntentType.TOOL_CALL, {
                        "reason": "llm_semantic",
                        "llm_reason": parsed.get("reason", ""),
                        "tool_name": parsed.get("tool_name", "web_search"),
                        "confidence": 0.7,
                    }
                elif intent_str == "chitchat":
                    return IntentType.CHITCHAT, {
                        "reason": "llm_semantic",
                        "llm_reason": parsed.get("reason", ""),
                        "confidence": 0.7,
                    }
                elif intent_str == "knowledge_qa":
                    return IntentType.KNOWLEDGE_QA, {
                        "reason": "llm_semantic",
                        "llm_reason": parsed.get("reason", ""),
                        "confidence": 0.7,
                    }

        except Exception as e:
            logger.warning("LLM intent detection failed: %s", str(e))

        return None
