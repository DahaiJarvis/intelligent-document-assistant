"""
政务行业本体定义

定义政务领域核心概念、实体类型、关系类型、公文类型体系和审校规则，
为公文智能审校、政策文件解读提供领域知识支撑。

核心设计理念：
1. 本体驱动：以本体约束LLM输出，确保实体/关系识别的政务一致性
2. 规则可配：公文格式规范/错别字规则库支持热更新，无需重启服务
3. 三层架构：本体层(概念定义) + 规则层(确定性逻辑) + 推理层(LLM模糊判断)

覆盖范围：
- 8+公文类型：命令/决定/公告/通告/通知/通报/报告/请示/批复/意见/函/纪要
- 格式规范：GB/T 9704-2012党政机关公文格式
- 政策要素：申报条件/申报流程/申报材料/截止日期/主管部门
"""

from typing import Any, Dict, List, Optional
from app.utils.logger import logger


GOV_ENTITY_TYPES = {
    "gov_organization": {
        "label": "政府机关",
        "description": "各级党政机关、政府部门、事业单位",
        "examples": ["国务院", "北京市人民政府", "国家发展和改革委员会", "财政部"],
    },
    "gov_department": {
        "label": "职能部门",
        "description": "政府内设职能部门、办事机构",
        "examples": ["办公厅", "政策法规司", "规划发展处", "行政审批科"],
    },
    "policy_document": {
        "label": "政策文件",
        "description": "各类政策性文件，包括通知、意见、办法、规定等",
        "examples": ["关于促进科技创新的通知", "产业发展规划", "管理办法"],
    },
    "administrative_region": {
        "label": "行政区划",
        "description": "省、市、区县等行政区划",
        "examples": ["北京市", "上海市浦东新区", "广东省深圳市"],
    },
    "target_group": {
        "label": "适用对象",
        "description": "政策适用的企业、个人、组织等群体",
        "examples": ["高新技术企业", "小微企业", "科研人员", "退役军人"],
    },
    "fund_amount": {
        "label": "资金金额",
        "description": "补贴金额、资助额度、奖励金额等",
        "examples": ["100万元", "500万元", "不超过项目总投资的30%"],
    },
    "deadline": {
        "label": "截止日期",
        "description": "申报截止日期、政策有效期等",
        "examples": ["2024年12月31日", "自发布之日起30日内"],
    },
    "application_material": {
        "label": "申报材料",
        "description": "政策申报所需提交的材料清单",
        "examples": ["营业执照复印件", "财务审计报告", "项目可行性研究报告"],
    },
    "legal_basis": {
        "label": "法律依据",
        "description": "政策文件引用的法律法规、上级文件等",
        "examples": ["《中华人民共和国中小企业促进法》", "国发[2024]1号"],
    },
    "doc_number": {
        "label": "文号",
        "description": "公文的发文字号",
        "examples": ["国发[2024]1号", "京政发[2024]15号"],
    },
}

GOV_RELATION_TYPES = {
    "issues": {
        "label": "发布",
        "description": "政府机关发布政策文件",
        "source_types": ["gov_organization"],
        "target_types": ["policy_document"],
    },
    "implements": {
        "label": "执行",
        "description": "下级机关执行上级政策",
        "source_types": ["gov_organization"],
        "target_types": ["policy_document"],
    },
    "applies_to": {
        "label": "适用于",
        "description": "政策文件适用的对象群体",
        "source_types": ["policy_document"],
        "target_types": ["target_group"],
    },
    "provides_funding": {
        "label": "提供资金",
        "description": "政策文件提供的资金支持",
        "source_types": ["policy_document"],
        "target_types": ["fund_amount"],
    },
    "requires_material": {
        "label": "要求材料",
        "description": "政策申报要求的材料",
        "source_types": ["policy_document"],
        "target_types": ["application_material"],
    },
    "has_deadline": {
        "label": "截止日期",
        "description": "政策文件的申报截止日期",
        "source_types": ["policy_document"],
        "target_types": ["deadline"],
    },
    "based_on": {
        "label": "依据",
        "description": "政策文件依据的法律法规",
        "source_types": ["policy_document"],
        "target_types": ["legal_basis"],
    },
    "supervises": {
        "label": "主管",
        "description": "政府部门主管某项事务",
        "source_types": ["gov_organization", "gov_department"],
        "target_types": ["policy_document", "target_group"],
    },
    "located_in": {
        "label": "位于",
        "description": "组织机构所在行政区划",
        "source_types": ["gov_organization"],
        "target_types": ["administrative_region"],
    },
}

GOV_DOC_TYPES = {
    "order": {
        "label": "命令(令)",
        "description": "适用于依照有关法律公布行政法规和规章;宣布施行重大强制性行政措施;嘉奖有关单位及人员",
        "format_requirements": [
            "标题由发文机关名称+事由+文种组成",
            "令号编排于发文机关之下",
            "正文分段结构清晰",
        ],
        "key_elements": ["发文机关", "令号", "事由", "执行要求"],
    },
    "decision": {
        "label": "决定",
        "description": "适用于对重要事项作出决策和部署、奖惩有关单位和人员、变更或者撤销下级机关不适当的决定事项",
        "format_requirements": [
            "标题由发文机关名称+事由+文种组成",
            "正文分条列项，逻辑清晰",
            "重大决定需说明决策依据",
        ],
        "key_elements": ["发文机关", "决定事项", "执行要求", "生效时间"],
    },
    "announcement": {
        "label": "公告",
        "description": "适用于向国内外宣布重要事项或者法定事项",
        "format_requirements": [
            "标题由发文机关名称+文种组成",
            "正文简洁明了",
            "落款为发文机关名称和日期",
        ],
        "key_elements": ["发文机关", "公告事项", "生效时间"],
    },
    "notice": {
        "label": "通知",
        "description": "适用于发布、传达要求下级机关执行和有关单位周知或者执行的事项，批转、转发公文",
        "format_requirements": [
            "标题由发文机关名称+事由+文种组成",
            "正文包含通知缘由、通知事项、执行要求",
            "主送机关明确",
        ],
        "key_elements": ["发文机关", "主送机关", "通知事项", "执行要求", "文号"],
    },
    "opinion": {
        "label": "意见",
        "description": "适用于对重要问题提出见解和处理办法",
        "format_requirements": [
            "标题由发文机关名称+事由+文种组成",
            "正文分部分阐述，逻辑严密",
            "意见明确，措施具体",
        ],
        "key_elements": ["发文机关", "意见内容", "实施要求", "文号"],
    },
    "report": {
        "label": "报告",
        "description": "适用于向上级机关汇报工作、反映情况，回复上级机关的询问",
        "format_requirements": [
            "标题由发文机关名称+事由+文种组成",
            "正文包含报告缘由、报告内容",
            "不得夹带请示事项",
        ],
        "key_elements": ["发文机关", "主送机关", "报告事项", "文号"],
    },
    "request": {
        "label": "请示",
        "description": "适用于向上级机关请求指示、批准",
        "format_requirements": [
            "标题由发文机关名称+事由+文种组成",
            "正文包含请示缘由、请示事项",
            "一文一事",
            "不得抄送下级机关",
        ],
        "key_elements": ["发文机关", "主送机关", "请示事项", "文号"],
    },
    "reply": {
        "label": "批复",
        "description": "适用于答复下级机关请示事项",
        "format_requirements": [
            "标题由发文机关名称+事由+文种组成",
            "正文包含批复意见",
            "引用请示的文号",
        ],
        "key_elements": ["发文机关", "主送机关", "批复意见", "引用文号"],
    },
    "letter": {
        "label": "函",
        "description": "适用于不相隶属机关之间商洽工作、询问和答复问题、请求批准和答复审批事项",
        "format_requirements": [
            "标题由发文机关名称+事由+文种组成",
            "正文包含发函缘由、事项",
            "语气平和礼貌",
        ],
        "key_elements": ["发文机关", "主送机关", "函告事项", "文号"],
    },
    "minutes": {
        "label": "纪要",
        "description": "适用于记载会议主要情况和议定事项",
        "format_requirements": [
            "标题由会议名称+文种组成",
            "正文包含会议概况、议定事项",
            "参会人员列表完整",
        ],
        "key_elements": ["会议名称", "会议时间", "参会人员", "议定事项"],
    },
}

FORMAT_RULES = [
    {
        "rule_id": "GF001",
        "name": "标题格式",
        "category": "format",
        "severity": "high",
        "description": "公文标题应由发文机关名称、事由和文种组成",
        "check_logic": "检查标题是否包含发文机关、事由、文种三要素",
        "standard": "GB/T 9704-2012 第7.2条",
    },
    {
        "rule_id": "GF002",
        "name": "主送机关",
        "category": "format",
        "severity": "medium",
        "description": "公文应有明确的主送机关，除公告、通告等外",
        "check_logic": "检查除公告/通告外是否有主送机关",
        "standard": "GB/T 9704-2012 第7.3条",
    },
    {
        "rule_id": "GF003",
        "name": "发文字号",
        "category": "format",
        "severity": "high",
        "description": "公文应有发文字号，由发文机关代字、年份和序号组成",
        "check_logic": "检查是否包含发文字号，格式是否正确(机关代字[年份]序号)",
        "standard": "GB/T 9704-2012 第7.4条",
    },
    {
        "rule_id": "GF004",
        "name": "正文结构",
        "category": "format",
        "severity": "medium",
        "description": "公文正文应结构完整，层次分明",
        "check_logic": "检查正文是否分段，是否使用正确的层次序号(一/(一)/1/(1))",
        "standard": "GB/T 9704-2012 第7.5条",
    },
    {
        "rule_id": "GF005",
        "name": "发文机关署名",
        "category": "format",
        "severity": "high",
        "description": "公文应有发文机关署名",
        "check_logic": "检查是否有发文机关署名",
        "standard": "GB/T 9704-2012 第7.9条",
    },
    {
        "rule_id": "GF006",
        "name": "成文日期",
        "category": "format",
        "severity": "high",
        "description": "公文应有成文日期，用阿拉伯数字将年月日标全",
        "check_logic": "检查是否有成文日期，格式是否为YYYY年MM月DD日",
        "standard": "GB/T 9704-2012 第7.10条",
    },
    {
        "rule_id": "GF007",
        "name": "印章标识",
        "category": "format",
        "severity": "medium",
        "description": "公文应加盖印章(有特定要求除外)",
        "check_logic": "检查是否有印章标识或说明",
        "standard": "GB/T 9704-2012 第7.11条",
    },
    {
        "rule_id": "GF008",
        "name": "层次序号规范",
        "category": "format",
        "severity": "medium",
        "description": "公文层次序号应依次使用一/(一)/1/(1)",
        "check_logic": "检查层次序号是否按规范使用",
        "standard": "GB/T 9704-2012 第7.5条",
    },
    {
        "rule_id": "GF009",
        "name": "附件说明",
        "category": "format",
        "severity": "low",
        "description": "如有附件，应在正文下标注附件说明",
        "check_logic": "检查正文中提及附件时是否有附件说明",
        "standard": "GB/T 9704-2012 第7.6条",
    },
    {
        "rule_id": "GF010",
        "name": "抄送机关格式",
        "category": "format",
        "severity": "low",
        "description": "抄送机关应在版记部分标注",
        "check_logic": "检查抄送机关位置是否正确",
        "standard": "GB/T 9704-2012 第7.13条",
    },
]

TYPO_RULES = [
    {
        "rule_id": "TY001",
        "name": "常见错别字",
        "category": "typo",
        "severity": "high",
        "description": "公文常见错别字检测",
        "typo_map": {
            "按装": "安装",
            "甘败下风": "甘拜下风",
            "自暴自弃": "自暴自弃",
            "针贬": "针砭",
            "一愁莫展": "一筹莫展",
            "穿流不息": "川流不息",
            "精萃": "精粹",
            "渡假": "度假",
            "防碍": "妨碍",
            "幅射": "辐射",
            "天翻地复": "天翻地覆",
            "言简意骇": "言简意赅",
            "迫不急待": "迫不及待",
            "既使": "即使",
            "一如继往": "一如既往",
            "草管人命": "草菅人命",
            "挖墙角": "挖墙脚",
            "一诺千斤": "一诺千金",
            "不径而走": "不胫而走",
            "娇生贯养": "娇生惯养",
            "竭泽而鱼": "竭泽而渔",
            "金榜提题": "金榜题名",
            "走头无路": "走投无路",
            "趋之若骛": "趋之若鹜",
            "迁徒": "迁徙",
            "洁白无暇": "洁白无瑕",
            "九宵": "九霄",
            "宣泄": "宣泄",
            "寒喧": "寒暄",
            "弦律": "旋律",
            "冒然": "贸然",
            "凑和": "凑合",
            "脉博": "脉搏",
            "松驰": "松弛",
            "水笼头": "水龙头",
            "大才小用": "大材小用",
            "鼎立相助": "鼎力相助",
            "再接再励": "再接再厉",
            "老俩口": "老两口",
            "黄梁美梦": "黄粱美梦",
            "美仑美奂": "美轮美奂",
            "蛛丝蚂迹": "蛛丝马迹",
            "明查秋毫": "明察秋毫",
            "名符其实": "名副其实",
            "默守成规": "墨守成规",
            "沤心沥血": "呕心沥血",
            "凭心而论": "平心而论",
            "出奇不意": "出其不意",
            "修养生息": "休养生息",
            "山青水秀": "山清水秀",
            "谈笑风声": "谈笑风生",
            "人情事故": "人情世故",
            "有持无恐": "有恃无恐",
            "额首称庆": "额手称庆",
            "追朔": "追溯",
            "鬼计多端": "诡计多端",
            "金壁辉煌": "金碧辉煌",
            "坐想其成": "坐享其成",
            "一张一驰": "一张一弛",
            "世外桃园": "世外桃源",
            "不可思意": "不可思议",
            "按步就班": "按部就班",
            "记忆尤新": "记忆犹新",
            "仗义直言": "仗义执言",
            "至理明言": "至理名言",
            "原形必露": "原形毕露",
            "语无论次": "语无伦次",
            "相儒以沫": "相濡以沫",
            "旁证博引": "旁征博引",
            "历尽坚辛": "历尽艰辛",
            "真知卓见": "真知灼见",
            "远见卓识": "远见卓识",
            "直接了当": "直截了当",
            "中流抵柱": "中流砥柱",
            "震耳欲聋": "震耳欲聋",
            "仗义疏财": "仗义疏财",
            "置若惘闻": "置若罔闻",
            "坐阵指挥": "坐镇指挥",
        },
    },
    {
        "rule_id": "TY002",
        "name": "公文用语规范",
        "category": "colloquial",
        "severity": "medium",
        "description": "公文应使用规范书面语，避免口语化表达",
        "colloquial_map": {
            "为了要": "为",
            "关于要": "关于",
            "打算": "拟",
            "准备": "拟",
            "想": "拟",
            "现在": "现",
            "目前": "现",
            "以后": "今后",
            "不能": "不得",
            "不可以": "不得",
            "应该": "应",
            "必须得": "必须",
            "需要": "须",
            "如果": "如",
            "假如": "如",
            "但是": "但",
            "可是": "但",
            "所以": "故",
            "因此故": "故",
            "马上": "即",
            "立刻": "即",
            "告诉": "告知",
            "通知到": "通知",
            "安排一下": "安排",
            "商量": "商",
            "研究一下": "研究",
            "处理一下": "处理",
        },
    },
    {
        "rule_id": "TY003",
        "name": "数字用法规范",
        "category": "number_format",
        "severity": "medium",
        "description": "公文中数字使用应符合GB/T 15835规范",
        "check_logic": "检查数字使用是否规范，如年份应使用阿拉伯数字",
        "standard": "GB/T 15835-2011",
    },
]

POLICY_ELEMENTS = {
    "declaration_conditions": {
        "label": "申报条件",
        "description": "政策申报的资格条件和要求",
        "fields": [
            {"key": "entity_type", "label": "申报主体类型", "type": "text"},
            {"key": "registration_requirement", "label": "注册登记要求", "type": "text"},
            {"key": "operating_years", "label": "经营年限要求", "type": "text"},
            {"key": "revenue_requirement", "label": "营收要求", "type": "text"},
            {"key": "industry_requirement", "label": "行业要求", "type": "text"},
            {"key": "certification_requirement", "label": "资质认证要求", "type": "text"},
            {"key": "other_conditions", "label": "其他条件", "type": "text"},
        ],
    },
    "support_content": {
        "label": "支持内容",
        "description": "政策提供的具体支持措施",
        "fields": [
            {"key": "support_type", "label": "支持方式", "type": "text"},
            {"key": "support_amount", "label": "支持金额/比例", "type": "amount"},
            {"key": "support_duration", "label": "支持期限", "type": "text"},
            {"key": "support_quota", "label": "支持名额/额度", "type": "text"},
        ],
    },
    "declaration_process": {
        "label": "申报流程",
        "description": "政策申报的具体步骤和流程",
        "fields": [
            {"key": "declaration_method", "label": "申报方式", "type": "text"},
            {"key": "declaration_platform", "label": "申报平台", "type": "text"},
            {"key": "declaration_steps", "label": "申报步骤", "type": "list"},
            {"key": "review_process", "label": "审核流程", "type": "text"},
            {"key": "publicity_requirement", "label": "公示要求", "type": "text"},
        ],
    },
    "declaration_materials": {
        "label": "申报材料",
        "description": "申报所需提交的材料清单",
        "fields": [
            {"key": "required_materials", "label": "必备材料", "type": "list"},
            {"key": "optional_materials", "label": "可选材料", "type": "list"},
            {"key": "material_format", "label": "材料格式要求", "type": "text"},
            {"key": "submission_deadline", "label": "提交截止日期", "type": "date"},
        ],
    },
    "contact_info": {
        "label": "联系方式",
        "description": "政策咨询和申报的联系方式",
        "fields": [
            {"key": "competent_department", "label": "主管部门", "type": "text"},
            {"key": "contact_person", "label": "联系人", "type": "text"},
            {"key": "contact_phone", "label": "联系电话", "type": "text"},
            {"key": "contact_address", "label": "联系地址", "type": "text"},
            {"key": "online_platform", "label": "网上平台", "type": "text"},
        ],
    },
}


class GovOntology:
    """
    政务行业本体管理器

    提供政务领域本体查询、实体类型校验、关系类型校验、公文分类、
    格式规则查询、错别字规则查询、政策要素提取等功能。
    """

    def __init__(self):
        self._entity_types = GOV_ENTITY_TYPES
        self._relation_types = GOV_RELATION_TYPES
        self._doc_types = GOV_DOC_TYPES
        self._format_rules = FORMAT_RULES
        self._typo_rules = TYPO_RULES
        self._policy_elements = POLICY_ELEMENTS

    def get_entity_types(self) -> Dict[str, Any]:
        """获取政务实体类型体系"""
        return self._entity_types

    def get_relation_types(self) -> Dict[str, Any]:
        """获取政务关系类型体系"""
        return self._relation_types

    def get_doc_types(self) -> Dict[str, Any]:
        """获取公文类型体系"""
        return self._doc_types

    def get_format_rules(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        获取公文格式规范规则

        Args:
            category: 规则类别(format/typo/colloquial/number_format)，为None时返回全部

        Returns:
            格式规则列表
        """
        if category is None:
            return self._format_rules + self._typo_rules
        if category == "format":
            return self._format_rules
        return [r for r in self._typo_rules if r.get("category") == category]

    def get_typo_rules(self) -> List[Dict[str, Any]]:
        """获取错别字检测规则"""
        return self._typo_rules

    def get_policy_elements(self) -> Dict[str, Any]:
        """获取政策要素定义"""
        return self._policy_elements

    def validate_entity_type(self, entity_type: str) -> bool:
        """校验实体类型是否在政务本体中定义"""
        return entity_type in self._entity_types

    def validate_relation_type(self, relation_type: str) -> bool:
        """校验关系类型是否在政务本体中定义"""
        return relation_type in self._relation_types

    def classify_doc_type(self, text: str) -> Dict[str, Any]:
        """
        基于关键词匹配对公文文本进行类型分类

        Args:
            text: 公文文本

        Returns:
            分类结果，包含doc_type, confidence, matched_keywords
        """
        text_lower = text.lower()
        type_keywords = {
            "order": ["命令", "令"],
            "decision": ["决定"],
            "announcement": ["公告"],
            "notice": ["通知", "关于印发", "关于转发", "关于批转"],
            "opinion": ["意见", "指导意见", "实施意见", "若干意见"],
            "report": ["报告", "工作报告", "情况报告"],
            "request": ["请示"],
            "reply": ["批复", "同意"],
            "letter": ["函", "公函"],
            "minutes": ["纪要", "会议纪要"],
        }

        best_type = None
        best_score = 0
        matched_keywords = []

        for doc_type, keywords in type_keywords.items():
            score = sum(1 for kw in keywords if kw in text_lower)
            if score > best_score:
                best_score = score
                best_type = doc_type
                matched_keywords = [kw for kw in keywords if kw in text_lower]

        if best_type is None or best_score == 0:
            return {
                "doc_type": "unknown",
                "confidence": 0.0,
                "matched_keywords": [],
            }

        confidence = min(best_score / len(type_keywords[best_type]), 1.0)

        return {
            "doc_type": best_type,
            "doc_type_label": self._doc_types.get(best_type, {}).get("label", "未知"),
            "confidence": round(confidence, 2),
            "matched_keywords": matched_keywords,
        }

    def get_doc_key_elements(self, doc_type: str) -> List[str]:
        """
        获取指定公文类型的关键要素列表

        用于检测公文中是否缺失重要要素。
        """
        doc_def = self._doc_types.get(doc_type, {})
        return doc_def.get("key_elements", [])

    def get_doc_format_requirements(self, doc_type: str) -> List[str]:
        """获取指定公文类型的格式要求"""
        doc_def = self._doc_types.get(doc_type, {})
        return doc_def.get("format_requirements", [])

    def get_all_doc_type_labels(self) -> Dict[str, str]:
        """获取所有公文类型的标签映射"""
        return {type_key: type_def["label"] for type_key, type_def in self._doc_types.items()}

    def get_ner_prompt_context(self) -> str:
        """生成NER Prompt中的本体约束上下文"""
        lines = ["政务领域实体类型定义："]
        for type_key, type_def in self._entity_types.items():
            examples = "、".join(type_def["examples"][:3])
            lines.append(f"- {type_key}({type_def['label']}): {type_def['description']}，例如：{examples}")
        return "\n".join(lines)

    def get_re_prompt_context(self) -> str:
        """生成RE Prompt中的关系类型约束上下文"""
        lines = ["政务领域关系类型定义："]
        for rel_key, rel_def in self._relation_types.items():
            lines.append(f"- {rel_key}({rel_def['label']}): {rel_def['description']}")
        return "\n".join(lines)
