"""
判例智能匹配引擎

实现基于案由、事实要素和语义相似度的判例匹配，支持：
1. 案由分类匹配：基于案由向量索引的初步筛选
2. 事实要素提取：从案件描述中提取关键事实要素
3. 语义相似度计算：基于文本嵌入的相似度排序
4. LLM辅助匹配：对模糊案件进行语义推理匹配

技术指标：
- Top-10判例相关率>70%
"""

import hashlib
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional

from app.core.legal_ontology import LegalOntology
from app.services.base import SingletonService
from app.utils.logger import logger


SAMPLE_CASES = [
    {
        "case_id": "CASE001",
        "case_cause": "sales_contract_dispute",
        "case_cause_label": "买卖合同纠纷",
        "title": "A公司诉B公司买卖合同纠纷案",
        "facts": "原告A公司与被告B公司签订设备采购合同，约定B公司向A公司采购设备一批，总价款200万元。A公司按约交付设备后，B公司以设备存在质量问题为由拒绝支付尾款80万元。经鉴定，设备质量符合合同约定标准。",
        "dispute_focus": "设备质量是否符合合同约定，B公司是否有权拒绝支付尾款",
        "legal_basis": ["《民法典》第626条", "《民法典》第621条"],
        "judgment_result": "支持原告A公司诉请，判令B公司支付尾款80万元及逾期利息",
        "court": "北京市朝阳区人民法院",
        "judgment_date": "2024-03-15",
        "case_number": "(2024)京0105民初1234号",
    },
    {
        "case_id": "CASE002",
        "case_cause": "labor_contract_dispute",
        "case_cause_label": "劳动合同纠纷",
        "title": "张某诉C公司劳动合同纠纷案",
        "facts": "原告张某于2022年1月入职被告C公司，签订3年期劳动合同，约定月薪15000元。2023年6月，C公司以张某严重违反规章制度为由解除劳动合同。张某主张C公司违法解除，要求支付赔偿金。C公司未能提供充分证据证明张某存在严重违纪行为。",
        "dispute_focus": "C公司解除劳动合同是否合法，是否应支付赔偿金",
        "legal_basis": ["《劳动合同法》第39条", "《劳动合同法》第48条", "《劳动合同法》第87条"],
        "judgment_result": "认定C公司违法解除劳动合同，判令支付赔偿金45000元",
        "court": "上海市浦东新区人民法院",
        "judgment_date": "2024-05-20",
        "case_number": "(2024)沪0115民初5678号",
    },
    {
        "case_id": "CASE003",
        "case_cause": "tech_contract_dispute",
        "case_cause_label": "技术合同纠纷",
        "title": "D公司诉E公司技术开发合同纠纷案",
        "facts": "原告D公司与被告E公司签订软件开发合同，约定E公司委托D公司开发ERP系统，开发费用100万元。D公司完成开发并交付后，E公司以软件未通过验收为由拒绝支付开发费。合同约定验收标准为满足需求文档中的功能清单，D公司提交的证据显示已实现全部功能。",
        "dispute_focus": "软件是否通过验收，E公司是否有权拒绝支付开发费",
        "legal_basis": ["《民法典》第877条", "《民法典》第878条"],
        "judgment_result": "支持D公司诉请，判令E公司支付开发费100万元",
        "court": "深圳市南山区人民法院",
        "judgment_date": "2024-07-10",
        "case_number": "(2024)粤0305民初9012号",
    },
    {
        "case_id": "CASE004",
        "case_cause": "non_compete_dispute",
        "case_cause_label": "竞业限制争议",
        "title": "F公司诉李某竞业限制纠纷案",
        "facts": "被告李某原为原告F公司技术总监，离职时与F公司签订竞业限制协议，约定竞业限制期限2年，每月补偿金3000元。李某离职后3个月内入职竞争对手G公司。F公司要求李某支付违约金50万元。李某主张补偿金过低，竞业限制协议无效。",
        "dispute_focus": "竞业限制补偿金标准是否合法，竞业限制协议是否有效",
        "legal_basis": ["《劳动合同法》第23条", "《劳动合同法》第24条"],
        "judgment_result": "认定竞业限制协议有效但补偿金偏低，酌定李某支付违约金20万元",
        "court": "杭州市余杭区人民法院",
        "judgment_date": "2024-08-22",
        "case_number": "(2024)浙0110民初3456号",
    },
    {
        "case_id": "CASE005",
        "case_cause": "lease_contract_dispute",
        "case_cause_label": "租赁合同纠纷",
        "title": "H诉I公司房屋租赁合同纠纷案",
        "facts": "原告H将自有商铺出租给被告I公司，租期5年，月租金2万元。I公司自第3年起以经营困难为由拖欠租金6个月。H发出解除合同通知并要求I公司搬离，I公司拒绝搬离并继续经营。",
        "dispute_focus": "H是否有权解除租赁合同，I公司是否应支付拖欠租金及违约金",
        "legal_basis": ["《民法典》第722条", "《民法典》第563条"],
        "judgment_result": "支持H解除合同诉请，判令I公司支付拖欠租金12万元及违约金2万元",
        "court": "广州市天河区人民法院",
        "judgment_date": "2024-06-18",
        "case_number": "(2024)粤0106民初7890号",
    },
    {
        "case_id": "CASE006",
        "case_cause": "ip_tort",
        "case_cause_label": "知识产权侵权纠纷",
        "title": "J公司诉K公司专利侵权纠纷案",
        "facts": "原告J公司拥有一项发明专利，发现被告K公司生产销售的产品落入其专利保护范围。J公司要求K公司停止侵权并赔偿损失。K公司主张其使用的是现有技术，不构成侵权。",
        "dispute_focus": "K公司产品是否落入J公司专利保护范围，现有技术抗辩是否成立",
        "legal_basis": ["《专利法》第11条", "《专利法》第67条"],
        "judgment_result": "认定K公司构成侵权，判令停止侵权并赔偿损失30万元",
        "court": "北京知识产权法院",
        "judgment_date": "2024-09-05",
        "case_number": "(2024)京73民初2345号",
    },
    {
        "case_id": "CASE007",
        "case_cause": "purchase_contract_dispute",
        "case_cause_label": "采购合同纠纷",
        "title": "L公司诉M公司采购合同纠纷案",
        "facts": "原告L公司与被告M公司签订原材料采购合同，约定M公司向L公司采购原材料500吨，单价5000元/吨，总价250万元。L公司交付货物后，M公司以市场价格下跌为由要求降价10%，并仅支付200万元。合同中未约定价格调整机制。",
        "dispute_focus": "M公司是否有权要求降价，L公司是否有权要求支付剩余货款",
        "legal_basis": ["《民法典》第514条", "《民法典》第577条"],
        "judgment_result": "支持L公司诉请，判令M公司支付剩余货款50万元及逾期利息",
        "court": "苏州市工业园区人民法院",
        "judgment_date": "2024-04-12",
        "case_number": "(2024)苏0591民初4567号",
    },
    {
        "case_id": "CASE008",
        "case_cause": "entrust_dispute",
        "case_cause_label": "委托合同纠纷",
        "title": "N诉P公司委托理财合同纠纷案",
        "facts": "原告N与被告P公司签订委托理财合同，委托P公司管理其证券账户资金100万元，约定年化收益不低于8%，超出部分P公司提取20%作为管理费。一年后账户亏损30万元，P公司以市场波动为由拒绝赔偿。合同中P公司承诺保本保收益。",
        "dispute_focus": "P公司保本保收益承诺是否有效，P公司是否应赔偿亏损",
        "legal_basis": ["《民法典》第929条", "《证券法》第135条"],
        "judgment_result": "认定保本保收益条款无效，但P公司存在重大过失，判令赔偿20万元",
        "court": "成都市武侯区人民法院",
        "judgment_date": "2024-10-08",
        "case_number": "(2024)川0107民初6789号",
    },
]


class CaseMatcher(SingletonService):
    """
    判例智能匹配引擎

    采用三层匹配策略：
    1. 案由匹配：基于案由分类的初步筛选
    2. 关键词匹配：基于TF-IDF关键词的相似度计算
    3. LLM语义匹配：基于LLM的语义推理匹配
    """

    def initialize(self):
        self._ontology = LegalOntology()
        self._llm_client = None
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception:
            logger.warning("LLMClient not available, LLM-based matching disabled")

        self._case_database = list(SAMPLE_CASES)
        self._case_index = self._build_case_index()
        logger.info("CaseMatcher initialized with %d sample cases", len(self._case_database))

    def _build_case_index(self) -> Dict[str, Any]:
        """构建判例索引"""
        index = {
            "by_cause": {},
            "by_keywords": {},
            "idf": {},
        }

        all_documents = []
        for case in self._case_database:
            cause = case.get("case_cause", "")
            if cause not in index["by_cause"]:
                index["by_cause"][cause] = []
            index["by_cause"][cause].append(case["case_id"])

            doc_text = f"{case.get('title', '')} {case.get('facts', '')} {case.get('dispute_focus', '')}"
            all_documents.append((case["case_id"], doc_text))

        doc_count = len(all_documents)
        term_doc_count = Counter()
        for _, doc_text in all_documents:
            terms = self._tokenize(doc_text)
            unique_terms = set(terms)
            for term in unique_terms:
                term_doc_count[term] += 1

        for term, count in term_doc_count.items():
            index["idf"][term] = math.log((doc_count + 1) / (count + 1)) + 1

        for case_id, doc_text in all_documents:
            terms = self._tokenize(doc_text)
            tf = Counter(terms)
            tfidf = {}
            for term, freq in tf.items():
                idf = index["idf"].get(term, 1.0)
                tfidf[term] = freq * idf
            index["by_keywords"][case_id] = tfidf

        return index

    def _tokenize(self, text: str) -> List[str]:
        """中文文本分词（基于字符级n-gram）"""
        text = re.sub(r"[^\u4e00-\u9fff\u3400-\u4dbf]", "", text)
        tokens = []
        for n in [2, 3, 4]:
            for i in range(len(text) - n + 1):
                tokens.append(text[i:i+n])
        return tokens

    def match_cases(
        self,
        query: str,
        case_cause: Optional[str] = None,
        top_k: int = 10,
    ) -> Dict[str, Any]:
        """
        匹配相关判例

        Args:
            query: 案件描述或合同文本
            case_cause: 案由类型，为None时自动识别
            top_k: 返回前K个最相关判例

        Returns:
            匹配结果，包含匹配判例列表和要素提取结果
        """
        if not query or not query.strip():
            return {"error": "查询文本为空", "matches": [], "elements": {}}

        if case_cause is None:
            case_cause = self._detect_case_cause(query)

        elements = self._extract_case_elements(query)

        cause_matches = self._match_by_cause(case_cause)
        keyword_matches = self._match_by_keywords(query)

        combined_scores = self._combine_scores(cause_matches, keyword_matches)

        sorted_matches = sorted(
            combined_scores.items(), key=lambda x: x[1], reverse=True
        )

        results = []
        for case_id, score in sorted_matches[:top_k]:
            case = self._get_case_by_id(case_id)
            if case:
                results.append({
                    **case,
                    "relevance_score": round(score, 4),
                    "relevance_level": self._score_to_level(score),
                })

        if self._llm_client and not self._llm_client._mock_mode:
            results = self._llm_rerank(query, results, top_k)

        return {
            "detected_case_cause": case_cause,
            "detected_case_cause_label": self._ontology.get_all_case_cause_labels().get(
                case_cause, "未知"
            ),
            "elements": elements,
            "matches": results,
            "total_matches": len(results),
        }

    def _detect_case_cause(self, text: str) -> str:
        """
        自动识别案由

        基于关键词匹配识别案件类型。
        """
        cause_keywords = {
            "sales_contract_dispute": ["买卖", "销售", "购买", "出售", "交付", "货款"],
            "purchase_contract_dispute": ["采购", "进货", "订购", "原材料", "供应商"],
            "labor_contract_dispute": ["劳动", "用工", "聘用", "解雇", "辞退", "工资"],
            "tech_contract_dispute": ["技术开发", "软件开发", "技术转让", "技术服务", "验收"],
            "lease_contract_dispute": ["租赁", "出租", "承租", "租金", "租期"],
            "non_compete_dispute": ["竞业限制", "竞业禁止", "同业竞争", "竞业补偿"],
            "ip_tort": ["专利", "商标", "著作权", "侵权", "知识产权"],
            "entrust_dispute": ["委托", "代理", "受托", "居间", "理财"],
        }

        best_cause = "contract_dispute"
        best_score = 0

        for cause, keywords in cause_keywords.items():
            score = sum(1 for kw in keywords if kw in text)
            if score > best_score:
                best_score = score
                best_cause = cause

        return best_cause

    def _extract_case_elements(self, text: str) -> Dict[str, Any]:
        """
        从案件描述中提取关键事实要素

        基于规则提取当事人、金额、日期等要素。
        """
        elements = {
            "parties": self._extract_parties(text),
            "amounts": self._extract_amounts(text),
            "dates": self._extract_dates(text),
            "keywords": self._extract_legal_keywords(text),
        }

        return elements

    def _extract_parties(self, text: str) -> List[str]:
        """提取当事人名称"""
        parties = []

        company_pattern = re.compile(
            r"[\u4e00-\u9fff]{2,10}(?:公司|集团|企业|工厂|研究所|研究院)"
        )
        parties.extend(company_pattern.findall(text))

        person_pattern = re.compile(r"(?:原告|被告|上诉人|被上诉人|申请人|被申请人)([\u4e00-\u9fff]{2,4})")
        persons = person_pattern.findall(text)
        parties.extend(persons)

        return list(set(parties))[:10]

    def _extract_amounts(self, text: str) -> List[str]:
        """提取金额信息"""
        amount_pattern = re.compile(
            r"\d[\d,，.]*\s*(?:万|亿)?元|"
            r"[一二三四五六七八九十百千万亿]+[万]?元"
        )
        return list(set(amount_pattern.findall(text)))[:10]

    def _extract_dates(self, text: str) -> List[str]:
        """提取日期信息"""
        date_pattern = re.compile(
            r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日|"
            r"\d{4}[/-]\d{1,2}[/-]\d{1,2}"
        )
        return list(set(date_pattern.findall(text)))[:10]

    def _extract_legal_keywords(self, text: str) -> List[str]:
        """提取法律关键词"""
        legal_keywords = [
            "违约", "赔偿", "解除", "终止", "担保", "保证",
            "抵押", "质押", "知识产权", "保密", "竞业限制",
            "不可抗力", "管辖", "仲裁", "逾期", "撤销",
            "无效", "效力", "履行", "交付", "验收",
        ]
        return [kw for kw in legal_keywords if kw in text]

    def _match_by_cause(self, case_cause: str) -> Dict[str, float]:
        """基于案由的匹配"""
        scores = {}
        cause_cases = self._case_index["by_cause"].get(case_cause, [])

        for case_id in cause_cases:
            scores[case_id] = 0.4

        for cause, cases in self._case_index["by_cause"].items():
            if cause != case_cause and cause.split("_")[0] == case_cause.split("_")[0]:
                for case_id in cases:
                    scores[case_id] = scores.get(case_id, 0) + 0.2

        return scores

    def _match_by_keywords(self, query: str) -> Dict[str, float]:
        """基于TF-IDF关键词的匹配"""
        query_terms = self._tokenize(query)
        query_tf = Counter(query_terms)
        query_tfidf = {}
        for term, freq in query_tf.items():
            idf = self._case_index["idf"].get(term, 1.0)
            query_tfidf[term] = freq * idf

        scores = {}
        for case_id, case_tfidf in self._case_index["by_keywords"].items():
            score = self._cosine_similarity(query_tfidf, case_tfidf)
            if score > 0:
                scores[case_id] = score

        return scores

    def _cosine_similarity(
        self, vec_a: Dict[str, float], vec_b: Dict[str, float]
    ) -> float:
        """计算两个TF-IDF向量的余弦相似度"""
        common_terms = set(vec_a.keys()) & set(vec_b.keys())
        if not common_terms:
            return 0.0

        dot_product = sum(vec_a[t] * vec_b[t] for t in common_terms)
        norm_a = math.sqrt(sum(v ** 2 for v in vec_a.values()))
        norm_b = math.sqrt(sum(v ** 2 for v in vec_b.values()))

        if norm_a == 0 or norm_b == 0:
            return 0.0

        return dot_product / (norm_a * norm_b)

    def _combine_scores(
        self,
        cause_scores: Dict[str, float],
        keyword_scores: Dict[str, float],
    ) -> Dict[str, float]:
        """合并案由匹配和关键词匹配的分数"""
        combined = {}
        all_case_ids = set(cause_scores.keys()) | set(keyword_scores.keys())

        for case_id in all_case_ids:
            cause_score = cause_scores.get(case_id, 0.0)
            keyword_score = keyword_scores.get(case_id, 0.0)
            combined[case_id] = 0.3 * cause_score + 0.7 * keyword_score

        return combined

    def _score_to_level(self, score: float) -> str:
        """将匹配分数转换为相关度等级"""
        if score >= 0.6:
            return "高度相关"
        elif score >= 0.3:
            return "相关"
        elif score >= 0.1:
            return "一般相关"
        else:
            return "弱相关"

    def _get_case_by_id(self, case_id: str) -> Optional[Dict[str, Any]]:
        """根据ID获取判例"""
        for case in self._case_database:
            if case["case_id"] == case_id:
                return case.copy()
        return None

    def _llm_rerank(
        self,
        query: str,
        matches: List[Dict[str, Any]],
        top_k: int,
    ) -> List[Dict[str, Any]]:
        """基于LLM的语义重排序"""
        if not matches:
            return matches

        case_summaries = []
        for i, m in enumerate(matches[:5]):
            case_summaries.append(
                f"{i+1}. {m.get('title', '')} - {m.get('facts', '')[:100]}"
            )

        prompt = f"""请根据以下案件描述，对判例列表按相关性重新排序。

案件描述：{query[:500]}

判例列表：
{chr(10).join(case_summaries)}

请返回排序后的序号列表，格式如：[3, 1, 5, 2, 4]"""

        try:
            import json
            response = self._llm_client.chat(prompt)
            ranking = json.loads(response)
            if isinstance(ranking, list) and len(ranking) > 0:
                reranked = []
                for idx in ranking[:top_k]:
                    if 1 <= idx <= len(matches):
                        reranked.append(matches[idx - 1])
                for m in matches:
                    if m not in reranked:
                        reranked.append(m)
                return reranked[:top_k]
        except Exception as e:
            logger.warning("LLM reranking failed: %s", str(e))

        return matches[:top_k]

    def add_case(self, case_data: Dict[str, Any]) -> str:
        """
        添加判例到数据库

        Args:
            case_data: 判例数据

        Returns:
            判例ID
        """
        case_id = case_data.get("case_id") or f"CASE{hashlib.md5(str(case_data).encode()).hexdigest()[:8].upper()}"
        case_data["case_id"] = case_id
        self._case_database.append(case_data)
        self._case_index = self._build_case_index()
        logger.info("Added case: %s", case_id)
        return case_id

    def get_all_cases(self) -> List[Dict[str, Any]]:
        """获取所有判例"""
        return list(self._case_database)
