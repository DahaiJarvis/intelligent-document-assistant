"""
意图识别模块

================================================================================
模块概述
================================================================================
本模块负责分析用户查询的意图类型，为SmartRouter智能路由提供决策依据。
通过三级递进识别策略，在保证识别准确率的同时，将LLM调用率从~40%降至~10%，
大幅提升响应速度并降低成本。

================================================================================
意图类型说明
================================================================================
- KNOWLEDGE_QA: 知识库问答，使用RAG检索回答
  适用场景：概念解释、原理说明、文档内容查询等
  路由目标：DeepFusionRetriever → LLM生成

- TOOL_CALL: 工具调用，使用Agent执行工具
  适用场景：实时信息查询（天气、股价）、企业系统操作（CRM、OA）
  路由目标：Agent执行工具调用

- CHITCHAT: 闲聊，直接使用LLM生成回复
  适用场景：打招呼、感谢、告别等社交对话
  路由目标：LLM直接回复

- UNKNOWN: 未知意图，默认走RAG路径
  适用场景：空查询或无法识别的查询
  路由目标：默认走KNOWLEDGE_QA路径

================================================================================
三级递进识别策略
================================================================================

第一层 - 上下文与否定模式（最高优先级，防止误判）：
  优先级最高的检测层，用于防止后续层误判。
  1. 空查询检测 - 直接返回UNKNOWN
  2. 拼写纠错预处理 - 修正常见同音字/形近字错误
  3. 知识库元数据模式匹配 - 如"有几个文档"、"文档列表"
  4. 文档上下文模式匹配 - 如"文件说了什么"、"文档内容"
  5. 文件上下文标记 - has_files=True时直接走RAG
  6. 追问模式匹配 - 如"总结一下"、"详细说"
  7. 否定工具模式 - 如"什么是天气"是知识查询而非工具调用
  8. 闲聊否定工具模式 - 如"不用搜索"、"随便聊聊"

第二层 - 关键词匹配（快速精确匹配，O(n)遍历）：
  快速精确匹配，覆盖大部分常见查询。
  9. 实时性关键词匹配 - 天气、股票等 → TOOL_CALL
  10. 操作性关键词匹配 - "帮我查"、"搜索" → TOOL_CALL
  11. 企业业务关键词匹配 - 考勤、订单 → KNOWLEDGE_QA
  12. 知识查询模式匹配 - "什么是"、"为什么" → KNOWLEDGE_QA
  13. 闲聊模式匹配 - 打招呼、感谢 → CHITCHAT
  14. 工具意图语义模式匹配 - "明天天气怎么样"等复合表达 → TOOL_CALL
  15. 多步骤指示器匹配 - "然后"、"接着" → TOOL_CALL
  16. 短文本非疑问句检测 - 长度<=10且无疑问词 → CHITCHAT

第三层 - LLM语义理解（兜底，仅对上述规则均未命中的查询调用）：
  仅对前两层均未命中的查询调用LLM进行语义理解。
  目标：将LLM调用率控制在~10%以内。

================================================================================
使用示例
================================================================================
    from app.core.intent_detector import IntentDetector, IntentType

    # 基础用法
    intent, meta = IntentDetector.detect("什么是机器学习")
    # intent = IntentType.KNOWLEDGE_QA
    # meta = {"reason": "knowledge_pattern", "confidence": 0.78}

    # 带知识库上下文
    intent, meta = IntentDetector.detect("今天天气怎么样", knowledge_base_id="kb_001")
    # 有知识库时，实时性关键词会路由到RAG而非工具调用

    # 带文件上下文
    intent, meta = IntentDetector.detect("总结一下", has_files=True)
    # 有文件时直接走RAG路径

    # 获取统计信息
    stats = IntentMetrics.get_stats()
    # {"total_calls": 100, "llm_call_rate": 0.08, ...}
"""

import json
import re
import time
from enum import Enum
from typing import Dict, List, Optional, Tuple

from app.utils.logger import logger


class IntentType(Enum):
    """
    意图类型枚举

    定义系统支持的所有意图类型，用于智能路由决策。

    Attributes:
        KNOWLEDGE_QA: 知识库问答意图，走RAG检索路径
        TOOL_CALL: 工具调用意图，走Agent执行路径
        CHITCHAT: 闲聊意图，走LLM直接回复路径
        UNKNOWN: 未知意图，默认走RAG路径
    """
    KNOWLEDGE_QA = "knowledge_qa"
    TOOL_CALL = "tool_call"
    CHITCHAT = "chitchat"
    UNKNOWN = "unknown"


class IntentMetrics:
    """
    意图识别指标采集器

    用于采集和分析意图识别的性能指标，支持：
    - 各意图类型的识别次数和占比
    - 各识别原因的分布
    - 识别延迟分布
    - LLM调用率统计

    设计模式：单例模式，使用类变量存储统计数据

    使用方式：
        IntentMetrics.record(intent, reason, confidence, latency_ms, used_llm)
        stats = IntentMetrics.get_stats()
        IntentMetrics.reset()  # 重置统计

    Attributes:
        _stats: 类变量，存储统计数据的字典
    """

    # 统计数据存储，使用类变量实现单例
    _stats = {
        "total_calls": 0,        # 总调用次数
        "intent_counts": {},     # 各意图类型的计数 {intent_name: count}
        "reason_counts": {},     # 各识别原因的计数 {reason: count}
        "llm_calls": 0,          # LLM调用次数
        "total_latency_ms": 0.0, # 总延迟（毫秒）
    }

    @classmethod
    def record(cls, intent: IntentType, reason: str, confidence: float, latency_ms: float, used_llm: bool = False):
        """
        记录一次意图识别结果

        将识别结果记录到统计数据中，用于后续分析。

        Args:
            intent: 识别出的意图类型（KNOWLEDGE_QA/TOOL_CALL/CHITCHAT/UNKNOWN）
            reason: 识别原因，如"realtime_keyword"、"knowledge_pattern"等
                    用于分析各规则的命中情况
            confidence: 置信度分数，范围0.0-1.0
            latency_ms: 本次识别耗时（毫秒），用于性能监控
            used_llm: 是否使用了LLM进行语义理解，用于计算LLM调用率
        """
        cls._stats["total_calls"] += 1

        # 更新意图类型计数
        intent_name = intent.value
        cls._stats["intent_counts"][intent_name] = cls._stats["intent_counts"].get(intent_name, 0) + 1

        # 更新识别原因计数
        cls._stats["reason_counts"][reason] = cls._stats["reason_counts"].get(reason, 0) + 1

        # 累加延迟
        cls._stats["total_latency_ms"] += latency_ms

        # 如果使用了LLM，增加LLM调用计数
        if used_llm:
            cls._stats["llm_calls"] += 1

    @classmethod
    def get_stats(cls) -> Dict:
        """
        获取当前统计信息

        计算并返回意图识别的各项统计指标。

        Returns:
            统计字典，包含以下字段：
            - total_calls: 总调用次数
            - intent_distribution: 各意图类型的分布 {intent_name: count}
            - reason_distribution: 各识别原因的分布 {reason: count}
            - avg_latency_ms: 平均延迟（毫秒）
            - llm_call_rate: LLM调用率（0.0-1.0），目标控制在0.1以内
        """
        total = cls._stats["total_calls"]
        if total == 0:
            return {"total_calls": 0}

        # 计算平均延迟
        avg_latency = cls._stats["total_latency_ms"] / total

        # 计算LLM调用率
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
        """
        重置统计信息

        清空所有计数器，用于重新开始统计。
        通常在测试或监控周期开始时调用。
        """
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

    本类是意图识别的核心入口，通过三级递进策略实现高效准确的意图识别。

    三级识别架构：
    ┌─────────────────────────────────────────────────────────────┐
    │  第一层：上下文与否定模式（_layer1_context_and_negation）      │
    │  - 最高优先级，防止后续层误判                                 │
    │  - 检测知识库上下文、文档上下文、追问模式、否定模式            │
    │  - 特点：需要优先检测，避免"什么是天气"被误判为工具调用        │
    ├─────────────────────────────────────────────────────────────┤
    │  第二层：关键词与语义模式（_layer2_keyword_and_pattern）       │
    │  - 快速精确匹配，覆盖大部分常见查询                           │
    │  - 关键词匹配（in）：O(n)遍历，速度极快                       │
    │  - 语义模式匹配（正则）：处理复合表达                         │
    ├─────────────────────────────────────────────────────────────┤
    │  第三层：LLM语义理解（_layer3_llm）                           │
    │  - 兜底策略，仅对前两层均未命中的查询调用                     │
    │  - 目标：将LLM调用率控制在~10%以内                           │
    └─────────────────────────────────────────────────────────────┘

    关键优化点：
    - 关键词与语义模式明确分层，关键词优先（速度快）
    - TOOL_INTENT_PATTERNS仅保留复合表达，简单关键词统一由REALTIME_KEYWORDS处理
    - 否定模式前置，避免误判
    - 置信度评分，为路由决策提供细粒度依据
    """

    # =========================================================================
    # 实时性关键词映射表
    # =========================================================================
    # 按工具类型分组，用于识别需要实时数据或外部工具的查询
    # 设计思路：
    # - web_search: 需要联网搜索的实时信息（天气、新闻、股价等）
    # - crm_sales: CRM/销售系统相关查询（订单、客户、销售额等）
    # - oa_attendance: OA/考勤系统相关查询（打卡、请假、加班等）
    # 匹配策略：
    # - web_search类关键词直接匹配为TOOL_CALL（天然需要实时数据）
    # - crm_sales/oa_attendance类关键词需要额外操作性关键词确认
    REALTIME_KEYWORDS: Dict[str, List[str]] = {
        # web_search工具关键词：需要联网获取实时信息
        "web_search": [
            # 时间相关
            "最新", "今天", "最近", "新闻", "实时", "当前", "现在",
            "明天", "后天", "昨天", "本周", "上周", "下周", "这周",
            # 天气相关
            "天气", "气温", "温度", "下雨", "下雪", "台风", "暴雨",
            # 金融相关
            "汇率", "股价", "股票", "基金", "行情", "指数", "涨跌",
            # 热点相关
            "热搜", "热点", "事件", "发生了", "出了什么",
            # 价格相关
            "油价", "金价", "房价", "物价",
            # 交通相关
            "航班", "高铁", "火车", "机票",
            # 体育相关
            "比赛", "赛事", "比分", "积分榜",
        ],
        # crm_sales工具关键词：CRM/销售系统相关
        "crm_sales": [
            "订单", "销售额", "客户", "销售数据", "营收", "业绩", "合同",
            "订单状态", "订单查询", "客户信息", "销售报表",
        ],
        # oa_attendance工具关键词：OA/考勤系统相关
        "oa_attendance": [
            "考勤", "打卡", "请假", "加班", "出勤", "工时",
            "调休", "年假", "事假", "病假",
            "早退", "迟到", "旷工", "缺勤", "漏打卡",
        ],
    }

    # =========================================================================
    # 企业业务关键词列表
    # =========================================================================
    # 用于识别企业内部业务相关查询，路由到KNOWLEDGE_QA
    # 这些关键词通常表示用户在询问企业内部知识或流程
    BUSINESS_KEYWORDS: List[str] = [
        # 考勤相关
        "考勤", "打卡", "加班", "出勤", "工时",
        "调休", "年假", "事假", "病假",
        "早退", "迟到", "旷工", "缺勤", "漏打卡",
        # 销售相关
        "订单", "销售额", "客户", "营收", "业绩", "合同",
        # 人事相关
        "工资", "薪资", "报销", "补贴", "社保",
        "入职", "离职", "转正", "试用期",
    ]

    # 企业业务语义模式（正则表达式）
    # 用于匹配更复杂的业务相关表达
    BUSINESS_PATTERNS: List[str] = [
        r"请.*假",      # 匹配"请几天假"、"请年假"等
        r"休.*假",      # 匹配"休假几天"、"休息假"等
        r"几.*天.*假",  # 匹配"几天假"、"多少天假"等
    ]

    # =========================================================================
    # 操作性关键词列表
    # =========================================================================
    # 用于识别用户希望执行某种操作的意图，路由到TOOL_CALL
    # 当有知识库上下文时，这些关键词会路由到KNOWLEDGE_QA
    ACTION_KEYWORDS: List[str] = [
        # 查询操作
        "帮我查", "查一下", "搜索", "搜一下", "查查", "查询",
        # 查找操作
        "帮我找", "找一下", "看看", "看一下",
        # 计算操作
        "帮我算", "计算", "算一下",
        # 生成操作
        "帮我生成", "生成一份", "帮我写", "帮我制作",
    ]

    # =========================================================================
    # 工具意图语义模式
    # =========================================================================
    # 用于匹配需要工具调用的复合表达
    # 仅保留复合表达，简单关键词统一由REALTIME_KEYWORDS处理
    TOOL_INTENT_PATTERNS = [
        # 天气相关复合表达
        r"几度",              # "今天几度"
        r"下雨吗",            # "明天下雨吗"
        r"下雪吗",            # "后天下雪吗"
        r"明天.*[咋怎好]样",  # "明天天气怎么样"
        r"明天.*如何",        # "明天天气如何"
        r"后天.*[咋怎好]样",  # "后天天气怎么样"
        r"后天.*如何",        # "后天天气如何"
        r"今天.*[咋怎好]样",  # "今天天气怎么样"
        r"今天.*如何",        # "今天天气如何"
        r"最近.*吗",          # "最近有新闻吗"
        r"有没有.*新闻",      # "有没有最新新闻"
        # 价格相关
        r"油价",              # "今天油价"
        r"金价",              # "最新金价"
        # 交通相关
        r"航班",              # "今天航班"
        # 体育相关
        r"比赛",              # "今天比赛"
        r"比分",              # "最新比分"
        r"积分",              # "积分榜"
    ]

    # =========================================================================
    # 知识查询模式
    # =========================================================================
    # 用于识别知识性问答意图，路由到KNOWLEDGE_QA
    KNOWLEDGE_PATTERNS = [
        # 概念解释
        r"什么是",        # "什么是机器学习"
        r"如何理解",      # "如何理解深度学习"
        r"怎么理解",      # "怎么理解神经网络"
        # 原因解释
        r"为什么",        # "为什么需要机器学习"
        r"解释",          # "解释一下RAG"
        r"说明一下",      # "说明一下这个概念"
        r"介绍一下",      # "介绍一下Transformer"
        # 定义相关
        r"定义是",        # "机器学习的定义是"
        r"原理",          # "RAG的原理"
        # 对比分析
        r"有什么区别",    # "RAG和Fine-tuning有什么区别"
        r"有什么不同",    # "两者有什么不同"
        r"对比.*和",      # "对比RAG和Fine-tuning"
        r"比较.*和",      # "比较两种方案"
        # 总结分析
        r"分析一下",      # "分析一下这个方案"
        r"总结一下",      # "总结一下主要内容"
        r"概括",          # "概括核心观点"
        r"概述",          # "概述主要内容"
    ]

    # =========================================================================
    # 追问模式
    # =========================================================================
    # 用于识别用户对上一轮回答的追问，路由到KNOWLEDGE_QA
    # 追问通常需要复用上一轮的上下文
    FOLLOW_UP_PATTERNS = [
        # 摘要相关
        r"摘要",          # "给我摘要"
        r"总结",          # "总结一下"
        r"概括",          # "概括一下"
        r"简述",          # "简述一下"
        r"简要说",        # "简要说一下"
        # 详细相关
        r"详细说",        # "详细说一下"
        r"详细点",        # "说详细点"
        r"展开说",        # "展开说一下"
        r"展开讲",        # "展开讲一下"
        r"具体点",        # "说具体点"
        # 重述相关
        r"再说一遍",      # "再说一遍"
        r"重新说",        # "重新说一下"
        r"换个说法",      # "换个说法"
        # 长度相关
        r"太长了",        # "太长了"
        r"太长",          # "太长"
        r"内容太长",      # "内容太长了"
        r"精简",          # "精简一下"
        r"提炼",          # "提炼要点"
        r"归纳",          # "归纳一下"
        r"梳理",          # "梳理一下"
        # 重点相关
        r"重点",          # "重点是什么"
        r"核心要点",      # "核心要点"
        r"关键信息",      # "关键信息"
        r"主要.*内容",    # "主要内容"
        # 上下文引用
        r"刚才.*说",      # "刚才说的"
        r"上面.*说",      # "上面说的"
        r"前面.*说",      # "前面说的"
        r"上一.*问题",    # "上一个问题"
        # 继续相关
        r"接着.*说",      # "接着说"
        r"继续",          # "继续"
        r"还有呢",        # "还有呢"
        r"然后呢",        # "然后呢"
    ]

    # =========================================================================
    # 文档上下文模式
    # =========================================================================
    # 用于识别用户针对上传文档的查询，路由到KNOWLEDGE_QA
    DOCUMENT_PATTERNS = [
        # 文档相关名词
        r"文件",          # "文件内容"
        r"文档",          # "文档说了什么"
        r"资料",          # "资料内容"
        r"上传的",        # "上传的文件"
        r"附件",          # "附件内容"
        # 多文档相关
        r"两个文件",      # "两个文件对比"
        r"这几个",        # "这几个文件"
        r"这几个文件",    # "这几个文件"
        r"这些文档",      # "这些文档"
        # 文档内容引用
        r"文件.*说",      # "文件说了什么"
        r"文档.*说",      # "文档说了什么"
        r"文件.*内容",    # "文件内容是什么"
        r"文档.*内容",    # "文档内容"
        r"文件.*提到",    # "文件提到了什么"
        r"文档.*提到",    # "文档提到了什么"
        # 内容查询
        r"说了什么",      # "说了什么"
        r"讲了什么",      # "讲了什么"
        r"写了什么",      # "写了什么"
    ]

    # =========================================================================
    # 知识库上下文模式
    # =========================================================================
    # 用于识别用户明确要在知识库中查询的意图，路由到KNOWLEDGE_QA
    KB_CONTEXT_PATTERNS = [
        # 知识库操作
        r"知识库.*查",    # "查一下知识库"
        r"知识库.*找",    # "在知识库找"
        r"知识库.*搜",    # "搜索知识库"
        r"库里.*查",      # "库里查一下"
        r"库里.*找",      # "库里找一下"
        r"库里.*搜",      # "库里搜一下"
        r"知识库.*问",    # "问知识库"
        # 知识库引用
        r"在知识库",      # "在知识库中查找"
        r"从知识库",      # "从知识库获取"
        r"查.*知识库",    # "查知识库"
        r"找.*知识库",    # "找知识库"
        r"搜.*知识库",    # "搜知识库"
        r"问.*知识库",    # "问知识库"
        r"查.*库里",      # "查库里"
        r"找.*库里",      # "找库里"
        r"搜.*库里",      # "搜库里"
        r"问.*库里",      # "问库里"
        r"知识库.*里",    # "知识库里有什么"
        r"知识库.*中",    # "知识库中的内容"
    ]

    # =========================================================================
    # 知识库元数据模式
    # =========================================================================
    # 用于识别用户查询知识库元数据的意图，如文档数量、文档列表等
    # 返回is_kb_metadata=True标记，用于特殊处理
    KB_METADATA_PATTERNS = [
        # 文档数量查询
        r"几个文档",      # "有几个文档"
        r"多少文档",      # "有多少文档"
        r"多少个文档",    # "有多少个文档"
        r"有几.*文档",    # "有几个文档"
        r"有多少.*文档",  # "有多少个文档"
        r"文档数量",      # "文档数量"
        r"文档数",        # "文档数"
        # 文档列表查询
        r"有哪些文档",    # "有哪些文档"
        r"有什么文档",    # "有什么文档"
        r"文档列表",      # "文档列表"
        r"文档清单",      # "文档清单"
        r"包含.*文档",    # "包含哪些文档"
        # 知识库文档相关
        r"知识库.*文档",  # "知识库有哪些文档"
        r"库里.*文档",    # "库里有什么文档"
        r"里面.*文档",    # "里面有什么文档"
        # 文件数量查询
        r"几个文件",      # "有几个文件"
        r"多少文件",      # "有多少文件"
        r"有多少.*文件",  # "有多少个文件"
        r"有哪些文件",    # "有哪些文件"
        r"文件列表",      # "文件列表"
        r"文件数量",      # "文件数量"
        # 知识库信息查询
        r"知识库.*介绍",  # "知识库介绍"
        r"知识库.*概况",  # "知识库概况"
        r"知识库.*信息",  # "知识库信息"
        r"知识库.*概述",  # "知识库概述"
    ]

    # =========================================================================
    # 闲聊模式
    # =========================================================================
    # 用于识别社交对话意图，路由到CHITCHAT
    # 使用正则表达式精确匹配常见闲聊表达
    CHITCHAT_PATTERNS = [
        # 打招呼
        r"^(你好|hi|hello|hey|嗨|哈喽)\s*[!！。.？?]*$",
        # 感谢
        r"^(谢谢|感谢|thanks|thx)\s*[!！。.？?]*$",
        # 告别
        r"^(再见|拜拜|bye|goodbye)\s*[!！。.？?]*$",
        # 身份询问
        r"^(你是谁|你叫什么|你的名字)\s*[?？]*$",
        # 问候
        r"^(早上好|下午好|晚上好|早安|晚安)\s*[!！。.？?]*$",
        # 礼貌用语
        r"^(辛苦了|打扰了|不好意思)\s*[!！。.？?]*$",
        # 确认回复
        r"^(好的|明白|知道了|收到|ok)\s*[!！。.]*$",
        # 日期询问
        r"星期几",        # "今天星期几"
        r"几号",          # "今天几号"
    ]

    # =========================================================================
    # 否定工具模式
    # =========================================================================
    # 用于防止误判：某些查询虽然包含实时性关键词，但实际是知识查询
    # 例如："什么是天气"是询问天气的概念，而非查询当前天气
    NEGATIVE_TOOL_PATTERNS = [
        r"什么是.*天气",  # "什么是天气" - 询问概念
        r"天气.*原理",    # "天气形成的原理" - 询问原理
        r"天气.*形成",    # "天气如何形成" - 询问过程
        r"什么是.*股票",  # "什么是股票" - 询问概念
        r"股票.*原理",    # "股票的原理" - 询问原理
        r"什么是.*汇率",  # "什么是汇率" - 询问概念
    ]

    # =========================================================================
    # 闲聊否定工具模式
    # =========================================================================
    # 用于识别用户明确表示不想使用工具的意图，路由到CHITCHAT
    CHITCHAT_NEGATIVE_PATTERNS = [
        r"不想.*搜索",    # "不想搜索"
        r"不想.*查",      # "不想查"
        r"随便聊聊",      # "随便聊聊"
        r"只是聊聊",      # "只是聊聊"
        r"不用搜索",      # "不用搜索"
        r"不用查",        # "不用查"
    ]

    # =========================================================================
    # 多步骤指示器
    # =========================================================================
    # 用于识别用户需要执行多个步骤的意图，路由到TOOL_CALL
    # 多步骤任务通常需要Agent来协调执行
    MULTI_STEP_INDICATORS = [
        r"然后",          # "先查天气，然后..."
        r"接着",          # "接着查一下"
        r"之后",          # "查完之后"
        r"并且",          # "查天气并且查新闻"
        r"同时",          # "同时查一下"
        r"还需要",        # "还需要查一下"
        r"帮我.*并",      # "帮我查天气并订票"
        r"先.*再",        # "先查天气再决定"
        r"不仅.*还",      # "不仅查天气还要查新闻"
    ]

    # =========================================================================
    # 拼写纠错映射表
    # =========================================================================
    # 用于修正用户输入中的常见同音字/形近字错误
    # 提高意图识别的准确性
    SPELL_CORRECTION_MAP = {
        # 天气相关
        "天汽": "天气", "天起": "天气",
        "汽温": "气温", "温渡": "温度",
        "下与": "下雨",
        "台封": "台风",
        # 金融相关
        "汇绿": "汇率",
        "骨票": "股票", "骨价": "股价",
        "基今": "基金",
        "行请": "行情",
        # 新闻相关
        "新文": "新闻", "资询": "资讯",
        # 交通相关
        "航般": "航班",
        # 体育相关
        "比塞": "比赛", "比份": "比分",
        # 考勤相关
        "考秦": "考勤", "打咔": "打卡",
        "请加": "请假", "假班": "加班",
        "年架": "年假",
        "池到": "迟到",
        # 销售相关
        "订丹": "订单",
        "消售": "销售", "消售额": "销售额",
        "客护": "客户",
        "营受": "营收", "页积": "业绩",
        "合通": "合同",
        # 人事相关
        "工姿": "工资",
        "报消": "报销",
        "入值": "入职", "理职": "离职",
        "赚正": "转正", "试岗期": "试用期",
        # 文档相关
        "查寻": "查询",
        "搜所": "搜索", "收索": "搜索", "检所": "检索",
        "总接": "总结",
        "概阔": "概括", "概术": "概述",
        "解试": "解释",
    }

    # LLM客户端实例（类变量，延迟初始化）
    _llm_client = None

    # =========================================================================
    # 置信度校准映射表
    # =========================================================================
    # 根据识别原因的可靠性等级设置基准置信度
    # 用于对原始置信度进行校准，提供更准确的置信度评估
    CONFIDENCE_CALIBRATION: Dict[str, float] = {
        # 高可靠性（0.90+）：规则匹配非常精确
        "kb_metadata_pattern": 0.95,      # 知识库元数据模式
        "has_file_context": 0.95,         # 文件上下文标记
        "kb_context_pattern": 0.92,       # 知识库上下文模式
        "kb_document_context": 0.92,      # 知识库文档上下文
        "document_pattern": 0.90,         # 文档上下文模式
        # 中高可靠性（0.80-0.90）：规则匹配较精确
        "follow_up_pattern": 0.88,        # 追问模式
        "chitchat_pattern": 0.88,         # 闲聊模式
        "action_keyword_with_kb": 0.88,   # 有知识库的操作性关键词
        "realtime_keyword": 0.85,         # 实时性关键词
        "knowledge_negative_tool": 0.85,  # 否定工具模式
        "chitchat_negative_tool": 0.85,   # 闲聊否定工具模式
        "business_keyword": 0.82,         # 企业业务关键词
        "business_pattern": 0.82,         # 企业业务模式
        # 中等可靠性（0.70-0.80）：规则匹配一般
        "action_keyword": 0.78,           # 操作性关键词
        "knowledge_pattern": 0.78,        # 知识查询模式
        "tool_intent_pattern": 0.72,      # 工具意图模式
        "llm_semantic": 0.70,             # LLM语义理解
        # 低可靠性（<0.70）：规则匹配不确定
        "multi_step": 0.60,               # 多步骤指示器
        "short_non_question": 0.50,       # 短文本非疑问句
        "default_to_knowledge": 0.30,     # 默认知识问答
        "空查询": 0.00,                   # 空查询
    }

    @classmethod
    def set_llm_client(cls, llm_client):
        """
        设置LLM客户端实例

        用于第三层语义理解，支持延迟初始化。

        Args:
            llm_client: LLM客户端实例，需实现chat()方法
        """
        cls._llm_client = llm_client

    @classmethod
    def _get_prompt_manager(cls):
        """
        获取PromptManager单例

        用于加载意图识别的Prompt模板。

        Returns:
            PromptManager实例，获取失败返回None
        """
        from app.utils.helpers import get_prompt_manager as _gpm
        return _gpm()

    @classmethod
    def _calibrate_confidence(cls, confidence: float, reason: str, query: str) -> float:
        """
        置信度校准

        基于识别原因的可靠性等级和查询上下文对置信度进行校准。

        校准策略：
        1. 使用预定义的校准映射表作为基准值
        2. 查询长度过短时降低置信度（信息不足）
        3. 确保置信度在[0.0, 1.0]范围内

        Args:
            confidence: 原始置信度（通常由匹配规则直接给出）
            reason: 识别原因，用于查表获取基准置信度
            query: 用户查询文本，用于长度校验

        Returns:
            校准后的置信度，范围[0.0, 1.0]
        """
        # 从映射表获取基准置信度
        calibrated = cls.CONFIDENCE_CALIBRATION.get(reason, confidence)

        # 查询过短时降低置信度（信息不足，难以准确判断）
        if len(query.strip()) <= 3 and reason not in ("空查询", "chitchat_pattern"):
            calibrated *= 0.85

        # 确保置信度在有效范围内
        return round(min(max(calibrated, 0.0), 1.0), 2)

    @classmethod
    def _correct_spelling(cls, query: str) -> Tuple[str, bool]:
        """
        拼写纠错预处理

        基于常见同音字/形近字映射表对查询文本进行纠错。
        仅替换映射表中存在的错误词，不改变其他文本内容。

        纠错策略：
        - 遍历映射表，查找并替换错误词
        - 记录是否进行了纠正，用于日志追踪

        Args:
            query: 原始查询文本

        Returns:
            (纠正后的文本, 是否进行了纠正) 元组
        """
        corrected = query
        has_correction = False

        # 遍历映射表进行纠错
        for wrong, right in cls.SPELL_CORRECTION_MAP.items():
            # 跳过相同的键值对
            if wrong != right and wrong in corrected:
                corrected = corrected.replace(wrong, right)
                has_correction = True

        # 记录纠错日志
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
        # 计算识别延迟（毫秒）
        _latency_ms = (time.monotonic() - detect_start) * 1000

        # 获取识别原因
        reason = meta.get("reason", "unknown")
        original_confidence = meta.get("confidence", 0.0)

        # 校准置信度
        calibrated_confidence = cls._calibrate_confidence(original_confidence, reason, query)

        # 更新元信息
        meta["confidence"] = calibrated_confidence
        meta["original_confidence"] = original_confidence

        # 记录指标
        IntentMetrics.record(
            intent, reason, calibrated_confidence, _latency_ms, used_llm=used_llm,
        )

        return intent, meta

    @classmethod
    def detect(cls, query: str, has_files: bool = False, knowledge_base_id: Optional[str] = None) -> Tuple[IntentType, Dict]:
        """
        意图识别主入口 - 三级递进识别

        按优先级依次执行三层识别，任一层匹配成功即返回。

        处理流程：
        1. 空查询检测 → 返回UNKNOWN
        2. 拼写纠错预处理
        3. 第一层：上下文与否定模式（防止误判，最高优先级）
        4. 第二层：关键词与语义模式匹配（快速精确匹配）
        5. 第三层：LLM语义理解（兜底）
        6. 默认返回KNOWLEDGE_QA

        Args:
            query: 用户查询文本
            has_files: 是否包含文件上下文（上传文件时为True）
                      当为True时，直接路由到KNOWLEDGE_QA
            knowledge_base_id: 知识库ID，存在时提升知识库相关查询的优先级
                              当存在时，操作性关键词会路由到KNOWLEDGE_QA而非TOOL_CALL

        Returns:
            (意图类型, 元信息字典) 元组
            元信息包含：
            - reason: 识别原因，如"realtime_keyword"、"knowledge_pattern"等
            - confidence: 校准后置信度，范围0.0-1.0
            - original_confidence: 原始置信度
            - tool_name: 推荐工具名（仅TOOL_CALL时存在）
            - is_kb_metadata: 是否为知识库元数据查询（仅知识库元数据模式时存在）
            - matched_keyword: 匹配的关键词（部分模式时存在）
            - matched_pattern: 匹配的模式（部分模式时存在）
        """
        # 记录开始时间，用于计算延迟
        _detect_start = time.monotonic()

        # 边界检查：空查询直接返回UNKNOWN
        if not query or not query.strip():
            return cls._record_and_return(
                IntentType.UNKNOWN, {"reason": "空查询", "confidence": 0.0}, _detect_start, query="",
            )

        # 拼写纠错预处理
        query, was_corrected = cls._correct_spelling(query)

        # 第一层：上下文与否定模式（最高优先级）
        result = cls._layer1_context_and_negation(query, has_files, knowledge_base_id)
        if result is not None:
            return cls._record_and_return(result[0], result[1], _detect_start, query=query)

        # 第二层：关键词与语义模式匹配
        result = cls._layer2_keyword_and_pattern(query, knowledge_base_id)
        if result is not None:
            return cls._record_and_return(result[0], result[1], _detect_start, query=query)

        # 第三层：LLM语义理解（兜底）
        result = cls._layer3_llm(query, knowledge_base_id)
        if result is not None:
            return cls._record_and_return(result[0], result[1], _detect_start, used_llm=True, query=query)

        # 默认返回KNOWLEDGE_QA
        return cls._record_and_return(
            IntentType.KNOWLEDGE_QA, {"reason": "default_to_knowledge", "confidence": 0.3}, _detect_start, query=query,
        )

    @classmethod
    def _layer1_context_and_negation(cls, query: str, has_files: bool, knowledge_base_id: Optional[str] = None) -> Optional[Tuple[IntentType, Dict]]:
        """
        第一层：上下文与否定模式检测

        最高优先级，防止后续层误判。
        按优先级顺序检测，任一模式匹配成功即返回。

        检测顺序（按优先级）：
        1. 知识库上下文模式（KB_CONTEXT_PATTERNS）
           如"查一下知识库"、"从知识库找"等
           → KNOWLEDGE_QA

        2. 知识库元数据模式（KB_METADATA_PATTERNS）
           如"有几个文档"、"文档列表"等
           → KNOWLEDGE_QA，返回is_kb_metadata=True标记

        3. 文档上下文模式（DOCUMENT_PATTERNS）
           如"文件说了什么"、"文档内容"等
           → KNOWLEDGE_QA

        4. 文件上传标记（has_files=True）
           用户上传文件时直接走RAG
           → KNOWLEDGE_QA

        5. 知识库选择标记（knowledge_base_id存在）
           用户选择了知识库时直接走RAG，严格从知识库检索
           → KNOWLEDGE_QA

        6. 追问模式（FOLLOW_UP_PATTERNS）
           如"总结一下"、"详细说"等
           → KNOWLEDGE_QA

        7. 否定工具模式（NEGATIVE_TOOL_PATTERNS）
           如"什么是天气"是知识查询而非工具调用
           → KNOWLEDGE_QA

        8. 闲聊否定工具模式（CHITCHAT_NEGATIVE_PATTERNS）
           如"不用搜索"、"随便聊聊"等
           → CHITCHAT

        Args:
            query: 用户查询文本
            has_files: 是否包含文件上下文
            knowledge_base_id: 知识库ID

        Returns:
            匹配成功返回(意图类型, 元信息)元组，否则返回None
        """
        # 1. 知识库上下文模式（最高优先级）
        for pattern in cls.KB_CONTEXT_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "kb_context_pattern",
                    "confidence": 0.92,
                }

        # 2. 知识库文档上下文模式（有知识库时优先检测）
        if knowledge_base_id:
            for pattern in cls.DOCUMENT_PATTERNS:
                if re.search(pattern, query, re.IGNORECASE):
                    return IntentType.KNOWLEDGE_QA, {
                        "reason": "kb_document_context",
                        "confidence": 0.92,
                    }

        # 3. 知识库元数据模式
        for pattern in cls.KB_METADATA_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "kb_metadata_pattern",
                    "confidence": 0.95,
                    "is_kb_metadata": True,  # 特殊标记，用于知识库元数据查询
                }

        # 4. 文档上下文模式（无知识库时）
        for pattern in cls.DOCUMENT_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "document_pattern",
                    "confidence": 0.9,
                }

        # 5. 文件上传标记
        if has_files:
            return IntentType.KNOWLEDGE_QA, {
                "reason": "has_file_context",
                "confidence": 0.95,
            }

        # 6. 知识库选择标记
        if knowledge_base_id:
            return IntentType.KNOWLEDGE_QA, {
                "reason": "kb_selected",
                "confidence": 0.93,
            }

        # 7. 追问模式
        for pattern in cls.FOLLOW_UP_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "follow_up_pattern",
                    "confidence": 0.9,
                }

        # 8. 否定工具模式
        for pattern in cls.NEGATIVE_TOOL_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "knowledge_negative_tool",
                    "confidence": 0.85,
                }

        # 9. 闲聊否定工具模式
        for pattern in cls.CHITCHAT_NEGATIVE_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.CHITCHAT, {
                    "reason": "chitchat_negative_tool",
                    "confidence": 0.85,
                }

        # 未匹配任何模式
        return None

    @classmethod
    def _layer2_keyword_and_pattern(cls, query: str, knowledge_base_id: Optional[str] = None) -> Optional[Tuple[IntentType, Dict]]:
        """
        第二层：关键词与语义模式匹配

        先执行关键词精确匹配（速度快），再执行语义模式匹配（处理复合表达）。

        知识库上下文优先：
        当knowledge_base_id存在时，操作性关键词（"帮我查"、"搜索"）路由到KNOWLEDGE_QA而非TOOL_CALL，
        因为用户在知识库上下文中明确期望从知识库检索。

        检测顺序（按优先级）：
        1. 实时性关键词匹配（_match_realtime_keywords）
           天气、股票等 → TOOL_CALL（有知识库时 → KNOWLEDGE_QA）

        2. 操作性关键词匹配（ACTION_KEYWORDS）
           有知识库上下文 → KNOWLEDGE_QA，否则 → TOOL_CALL

        3. 企业业务关键词匹配（BUSINESS_KEYWORDS）
           考勤、订单等 → KNOWLEDGE_QA

        4. 知识查询模式匹配（KNOWLEDGE_PATTERNS）
           "什么是"、"为什么"等 → KNOWLEDGE_QA

        5. 闲聊模式匹配（CHITCHAT_PATTERNS）
           打招呼、感谢等 → CHITCHAT

        6. 工具意图语义模式匹配（TOOL_INTENT_PATTERNS）
           "明天天气怎么样"等复合表达 → TOOL_CALL（有知识库时 → KNOWLEDGE_QA）

        7. 多步骤指示器匹配（MULTI_STEP_INDICATORS）
           "然后"、"接着"等 → TOOL_CALL（有知识库时 → KNOWLEDGE_QA）

        8. 企业业务语义模式匹配（BUSINESS_PATTERNS）
           "请几天假"等 → KNOWLEDGE_QA

        9. 短文本非疑问句检测
           长度<=10且无疑问词 → CHITCHAT

        Args:
            query: 用户查询文本
            knowledge_base_id: 知识库ID

        Returns:
            匹配成功返回(意图类型, 元信息)元组，否则返回None
        """
        # 1. 实时性关键词匹配
        tool_name, matched_keyword, confidence = cls._match_realtime_keywords(query)
        if tool_name:
            # 有知识库上下文时，实时性关键词路由到RAG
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

        # 2. 操作性关键词匹配
        for pattern in cls.ACTION_KEYWORDS:
            if pattern in query:
                # 有知识库上下文时，操作性关键词路由到RAG
                if knowledge_base_id:
                    logger.debug("Action keyword matched but kb selected: %s -> RAG", pattern)
                    return IntentType.KNOWLEDGE_QA, {
                        "reason": "action_keyword_with_kb",
                        "matched_keyword": pattern,
                        "confidence": 0.88,
                    }
                # 推断工具名称
                tool_name = cls._infer_tool_from_context(query)
                logger.debug("Action keyword matched: %s -> %s", pattern, tool_name)
                return IntentType.TOOL_CALL, {
                    "reason": "action_keyword",
                    "tool_name": tool_name,
                    "matched_keyword": pattern,
                    "confidence": 0.8,
                }

        # 3. 企业业务关键词匹配
        for keyword in cls.BUSINESS_KEYWORDS:
            if keyword in query:
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "business_keyword",
                    "confidence": 0.85,
                }

        # 4. 知识查询模式匹配
        for pattern in cls.KNOWLEDGE_PATTERNS:
            if re.search(pattern, query):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "knowledge_pattern",
                    "confidence": 0.8,
                }

        # 5. 闲聊模式匹配
        for pattern in cls.CHITCHAT_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return IntentType.CHITCHAT, {
                    "reason": "chitchat_pattern",
                    "confidence": 0.9,
                }

        # 6. 工具意图语义模式匹配
        for pattern in cls.TOOL_INTENT_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                # 有知识库上下文时，工具意图模式路由到RAG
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

        # 7. 多步骤指示器匹配
        for indicator in cls.MULTI_STEP_INDICATORS:
            if re.search(indicator, query):
                # 有知识库上下文时，多步骤指示器路由到RAG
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

        # 8. 企业业务语义模式匹配
        for pattern in cls.BUSINESS_PATTERNS:
            if re.search(pattern, query):
                return IntentType.KNOWLEDGE_QA, {
                    "reason": "business_pattern",
                    "confidence": 0.85,
                }

        # 9. 短文本非疑问句检测
        if len(query.strip()) <= 10:
            # 检查是否包含疑问词
            has_question = any(c in query for c in "?？吗呢吧")
            if not has_question:
                return IntentType.CHITCHAT, {
                    "reason": "short_non_question",
                    "confidence": 0.5,
                }

        # 未匹配任何模式
        return None

    @classmethod
    def _layer3_llm(cls, query: str, knowledge_base_id: Optional[str] = None) -> Optional[Tuple[IntentType, Dict]]:
        """
        第三层：LLM语义理解（兜底）

        仅对第一层和第二层均未命中的查询调用LLM。
        目标：将LLM调用率控制在~10%以内。

        处理流程：
        1. 检查LLM客户端是否可用
        2. 调用_llm_detect进行语义理解
        3. 返回识别结果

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
        # 检查是否有知识库上下文指示词
        kb_indicators = ["知识库", "库里", "文档库"]
        has_kb_context = any(indicator in query for indicator in kb_indicators)
        if has_kb_context:
            # 有知识库上下文，不走工具调用
            return None, None, 0.0

        # 遍历实时性关键词映射表
        for tool_name, keywords in cls.REALTIME_KEYWORDS.items():
            for keyword in keywords:
                if keyword in query:
                    if tool_name == "web_search":
                        # web_search类关键词直接匹配
                        confidence = 0.9
                        return tool_name, keyword, confidence

                    # crm_sales/oa_attendance类关键词需要操作性关键词确认
                    has_action_context = any(action in query for action in cls.ACTION_KEYWORDS)
                    if has_action_context:
                        confidence = 0.85
                        return tool_name, keyword, confidence

        # 未匹配任何实时性关键词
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
            工具名称字符串（"web_search"/"crm_sales"/"oa_attendance"）
        """
        for tool_name, keywords in cls.REALTIME_KEYWORDS.items():
            for keyword in keywords:
                if keyword in query:
                    return tool_name
        # 默认返回web_search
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

        Prompt设计要点：
        - 明确意图类型定义
        - 提供判断标准
        - 要求结构化JSON输出
        - 知识库上下文提示

        Args:
            query: 用户查询文本
            knowledge_base_id: 知识库ID，存在时提示LLM优先考虑知识库问答

        Returns:
            匹配成功返回(意图类型, 元信息)元组，否则返回None
        """
        # 检查LLM客户端是否可用
        if cls._llm_client is None:
            return None

        try:
            # 尝试从PromptManager加载模板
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

            # 使用默认Prompt
            if not prompt:
                # 知识库上下文提示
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

            # 调用LLM
            messages = [{"role": "user", "content": prompt}]
            result = cls._llm_client.chat(messages, temperature=0.1, max_tokens=200)

            # 解析JSON响应
            content = result.get("content", "")
            if "{" in content and "}" in content:
                # 提取JSON部分
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                intent_str = parsed.get("intent", "")

                # 根据意图类型返回结果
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

        # LLM识别失败
        return None
