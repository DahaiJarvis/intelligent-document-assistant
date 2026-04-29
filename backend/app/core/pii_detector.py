"""
PII(个人身份信息)识别引擎

实现文档内容级别的个人身份信息识别，支持：
1. 身份证号识别：18位/15位身份证号，含校验位验证
2. 银行卡号识别：16-19位银行卡号，含Luhn校验
3. 手机号识别：11位中国大陆手机号
4. 邮箱识别：标准邮箱格式
5. 姓名识别：中文姓名（基于百家姓+常见名字模式）
6. 地址识别：中国地址模式
7. 护照号识别：中国护照号格式
8. 驾驶证号识别：驾驶证号格式

技术指标：
- 身份证/银行卡/手机号识别率>98%
- 误报率<5%
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from app.utils.logger import logger


class PIIDetector:
    """
    PII识别引擎

    采用正则匹配+校验算法的双重识别策略：
    1. 正则匹配：快速定位候选PII
    2. 校验算法：验证候选PII的合法性（身份证校验位、银行卡Luhn校验等）
    3. 上下文验证：基于上下文关键词降低误报率
    """

    PII_TYPES = {
        "id_card": {
            "label": "身份证号",
            "category": "identity",
            "risk_level": "high",
        },
        "bank_card": {
            "label": "银行卡号",
            "category": "financial",
            "risk_level": "high",
        },
        "phone": {
            "label": "手机号",
            "category": "contact",
            "risk_level": "medium",
        },
        "email": {
            "label": "邮箱",
            "category": "contact",
            "risk_level": "medium",
        },
        "name": {
            "label": "姓名",
            "category": "identity",
            "risk_level": "medium",
        },
        "address": {
            "label": "地址",
            "category": "location",
            "risk_level": "low",
        },
        "passport": {
            "label": "护照号",
            "category": "identity",
            "risk_level": "high",
        },
        "driver_license": {
            "label": "驾驶证号",
            "category": "identity",
            "risk_level": "high",
        },
    }

    # 身份证号前缀对应的省份代码
    PROVINCE_CODES = {
        "11", "12", "13", "14", "15",
        "21", "22", "23",
        "31", "32", "33", "34", "35", "36", "37",
        "41", "42", "43", "44", "45", "46",
        "50", "51", "52", "53", "54",
        "61", "62", "63", "64", "65",
        "71", "81", "82",
    }

    # 中国大陆手机号前缀
    PHONE_PREFIXES = {
        "130", "131", "132", "133", "134", "135", "136", "137", "138", "139",
        "145", "146", "147", "148", "149",
        "150", "151", "152", "153", "155", "156", "157", "158", "159",
        "165", "166", "167",
        "170", "171", "172", "173", "174", "175", "176", "177", "178",
        "180", "181", "182", "183", "184", "185", "186", "187", "188", "189",
        "190", "191", "192", "193", "195", "196", "197", "198", "199",
    }

    # 常见百家姓（前200个）
    COMMON_SURNAMES = (
        "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
        "戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史唐"
        "费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄"
        "和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁"
        "杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍"
        "虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚程"
        "嵇邢滑裴陆荣翁荀羊於惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗"
        "山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸司韶"
        "郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙池乔阴郁胥能苍双闻莘党翟谭贡"
        "劳逄姬申扶堵冉宰郦雍却璩桑桂濮牛寿通边扈燕冀郏浦尚农温别庄晏柴瞿阎充"
        "慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳"
        "沃利蔚越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相"
        "查后荆红游竺权逯盖益桓公"
    )

    # PII上下文关键词，用于提高识别准确率
    PII_CONTEXT_KEYWORDS = {
        "id_card": ["身份证", "证件号", "身份号", "公民身份", "ID", "身份"],
        "bank_card": ["银行卡", "卡号", "账号", "账户", "信用卡", "借记卡", "储蓄卡"],
        "phone": ["手机", "电话", "联系方式", "联系电话", "手机号", "电话号码", "致电"],
        "email": ["邮箱", "邮件", "email", "电子邮件", "E-mail"],
        "name": ["姓名", "名字", "先生", "女士", "同志", "负责人", "联系人", "法定代表人"],
        "address": ["地址", "住址", "住所", "居住地", "通讯地址", "联系地址"],
        "passport": ["护照", "护照号", "通行证"],
        "driver_license": ["驾驶证", "驾照", "驾驶号"],
    }

    def __init__(self):
        self._compile_patterns()
        logger.info("PIIDetector initialized with %d PII types", len(self.PII_TYPES))

    def _compile_patterns(self):
        """预编译所有正则模式"""
        self._id_card_18_pattern = re.compile(
            r"(?<![0-9a-zA-Z])([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])"
            r"(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])(?![0-9a-zA-Z])"
        )
        self._id_card_15_pattern = re.compile(
            r"(?<![0-9a-zA-Z])([1-9]\d{5}\d{2}(?:0[1-9]|1[0-2])"
            r"(?:0[1-9]|[12]\d|3[01])\d{3})(?![0-9a-zA-Z])"
        )
        self._bank_card_pattern = re.compile(
            r"(?<![0-9a-zA-Z])([3-6]\d{15,18})(?![0-9a-zA-Z])"
        )
        self._phone_pattern = re.compile(
            r"(?<![0-9a-zA-Z])(1[3-9]\d{9})(?![0-9a-zA-Z])"
        )
        self._email_pattern = re.compile(
            r"([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})"
        )
        self._passport_pattern = re.compile(
            r"(?<![0-9a-zA-Z])([EGDEH][0-9]{8})(?![0-9a-zA-Z])"
        )
        self._driver_license_pattern = re.compile(
            r"(?<![0-9a-zA-Z])(\d{12})(?![0-9a-zA-Z])"
        )
        self._address_pattern = re.compile(
            r"((?:[\u4e00-\u9fff]{2,6}(?:省|市|自治区|特别行政区))"
            r"(?:[\u4e00-\u9fff]{2,6}(?:市|区|县|自治州|盟))?"
            r"(?:[\u4e00-\u9fff]{2,10}(?:镇|乡|街道|路|街|巷|弄|胡同))?"
            r"(?:[\u4e00-\u9fff0-9]{1,20}(?:号|栋|幢|楼|室|单元))?)"
        )
        self._name_pattern = re.compile(
            r"([\u4e00-\u9fff]{2,4})"
        )

    def detect(self, text: str, pii_types: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        识别文本中的PII信息

        Args:
            text: 待识别文本
            pii_types: 指定识别的PII类型列表，为None时识别所有类型

        Returns:
            识别结果，包含PII列表和统计信息
        """
        if not text or not text.strip():
            return {"pii_items": [], "summary": {}, "text_length": 0}

        target_types = pii_types or list(self.PII_TYPES.keys())

        pii_items = []

        if "id_card" in target_types:
            pii_items.extend(self._detect_id_card(text))
        if "bank_card" in target_types:
            pii_items.extend(self._detect_bank_card(text))
        if "phone" in target_types:
            pii_items.extend(self._detect_phone(text))
        if "email" in target_types:
            pii_items.extend(self._detect_email(text))
        if "name" in target_types:
            pii_items.extend(self._detect_name(text))
        if "address" in target_types:
            pii_items.extend(self._detect_address(text))
        if "passport" in target_types:
            pii_items.extend(self._detect_passport(text))
        if "driver_license" in target_types:
            pii_items.extend(self._detect_driver_license(text))

        pii_items = self._deduplicate(pii_items)

        summary = self._generate_summary(pii_items)

        return {
            "pii_items": pii_items,
            "summary": summary,
            "text_length": len(text),
        }

    def _detect_id_card(self, text: str) -> List[Dict[str, Any]]:
        """识别18位和15位身份证号"""
        items = []

        for match in self._id_card_18_pattern.finditer(text):
            id_number = match.group(1)
            if self._validate_id_card_18(id_number):
                items.append({
                    "pii_type": "id_card",
                    "pii_label": self.PII_TYPES["id_card"]["label"],
                    "value": id_number,
                    "start": match.start(1),
                    "end": match.end(1),
                    "confidence": self._calc_id_card_confidence(text, match.start(1), match.end(1)),
                    "risk_level": "high",
                    "category": "identity",
                })

        for match in self._id_card_15_pattern.finditer(text):
            id_number = match.group(1)
            if self._validate_id_card_15(id_number):
                items.append({
                    "pii_type": "id_card",
                    "pii_label": self.PII_TYPES["id_card"]["label"],
                    "value": id_number,
                    "start": match.start(1),
                    "end": match.end(1),
                    "confidence": 0.85,
                    "risk_level": "high",
                    "category": "identity",
                })

        return items

    def _validate_id_card_18(self, id_number: str) -> bool:
        """验证18位身份证号的合法性"""
        if len(id_number) != 18:
            return False

        province_code = id_number[:2]
        if province_code not in self.PROVINCE_CODES:
            return False

        try:
            year = int(id_number[6:10])
            month = int(id_number[10:12])
            day = int(id_number[12:14])
            if year < 1900 or year > 2100:
                return False
            if month < 1 or month > 12:
                return False
            if day < 1 or day > 31:
                return False
        except ValueError:
            return False

        weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
        check_chars = "10X98765432"
        try:
            total = sum(int(id_number[i]) * weights[i] for i in range(17))
            check_char = check_chars[total % 11]
            return id_number[17].upper() == check_char
        except (ValueError, IndexError):
            return False

    def _validate_id_card_15(self, id_number: str) -> bool:
        """验证15位身份证号的合法性"""
        if len(id_number) != 15:
            return False

        province_code = id_number[:2]
        if province_code not in self.PROVINCE_CODES:
            return False

        try:
            month = int(id_number[8:10])
            day = int(id_number[10:12])
            if month < 1 or month > 12:
                return False
            if day < 1 or day > 31:
                return False
        except ValueError:
            return False

        return True

    def _calc_id_card_confidence(self, text: str, start: int, end: int) -> float:
        """基于上下文计算身份证号识别的置信度"""
        base_confidence = 0.95

        context_start = max(0, start - 50)
        context_end = min(len(text), end + 50)
        context = text[context_start:context_end]

        for keyword in self.PII_CONTEXT_KEYWORDS["id_card"]:
            if keyword in context:
                return min(base_confidence + 0.05, 1.0)

        return base_confidence

    def _detect_bank_card(self, text: str) -> List[Dict[str, Any]]:
        """识别银行卡号"""
        items = []

        for match in self._bank_card_pattern.finditer(text):
            card_number = match.group(1)
            if self._validate_bank_card(card_number):
                items.append({
                    "pii_type": "bank_card",
                    "pii_label": self.PII_TYPES["bank_card"]["label"],
                    "value": card_number,
                    "start": match.start(1),
                    "end": match.end(1),
                    "confidence": self._calc_bank_card_confidence(text, match.start(1), match.end(1)),
                    "risk_level": "high",
                    "category": "financial",
                })

        return items

    def _validate_bank_card(self, card_number: str) -> bool:
        """使用Luhn算法验证银行卡号"""
        if len(card_number) < 16 or len(card_number) > 19:
            return False

        if not card_number.isdigit():
            return False

        return self._luhn_check(card_number)

    @staticmethod
    def _luhn_check(number: str) -> bool:
        """Luhn校验算法"""
        digits = [int(d) for d in number]
        odd_digits = digits[-1::-2]
        even_digits = digits[-2::-2]

        total = sum(odd_digits)
        for d in even_digits:
            doubled = d * 2
            total += doubled - 9 if doubled > 9 else doubled

        return total % 10 == 0

    def _calc_bank_card_confidence(self, text: str, start: int, end: int) -> float:
        """基于上下文计算银行卡号识别的置信度"""
        base_confidence = 0.90

        context_start = max(0, start - 50)
        context_end = min(len(text), end + 50)
        context = text[context_start:context_end]

        for keyword in self.PII_CONTEXT_KEYWORDS["bank_card"]:
            if keyword in context:
                return min(base_confidence + 0.08, 1.0)

        return base_confidence

    def _detect_phone(self, text: str) -> List[Dict[str, Any]]:
        """识别中国大陆手机号"""
        items = []

        for match in self._phone_pattern.finditer(text):
            phone = match.group(1)
            if self._validate_phone(phone):
                items.append({
                    "pii_type": "phone",
                    "pii_label": self.PII_TYPES["phone"]["label"],
                    "value": phone,
                    "start": match.start(1),
                    "end": match.end(1),
                    "confidence": self._calc_phone_confidence(text, match.start(1), match.end(1)),
                    "risk_level": "medium",
                    "category": "contact",
                })

        return items

    def _validate_phone(self, phone: str) -> bool:
        """验证手机号的合法性"""
        if len(phone) != 11:
            return False
        prefix = phone[:3]
        return prefix in self.PHONE_PREFIXES

    def _calc_phone_confidence(self, text: str, start: int, end: int) -> float:
        """基于上下文计算手机号识别的置信度"""
        base_confidence = 0.92

        context_start = max(0, start - 50)
        context_end = min(len(text), end + 50)
        context = text[context_start:context_end]

        for keyword in self.PII_CONTEXT_KEYWORDS["phone"]:
            if keyword in context:
                return min(base_confidence + 0.06, 1.0)

        return base_confidence

    def _detect_email(self, text: str) -> List[Dict[str, Any]]:
        """识别邮箱地址"""
        items = []

        for match in self._email_pattern.finditer(text):
            email = match.group(1)
            items.append({
                "pii_type": "email",
                "pii_label": self.PII_TYPES["email"]["label"],
                "value": email,
                "start": match.start(1),
                "end": match.end(1),
                "confidence": 0.98,
                "risk_level": "medium",
                "category": "contact",
            })

        return items

    def _detect_name(self, text: str) -> List[Dict[str, Any]]:
        """识别中文姓名"""
        items = []

        for keyword in self.PII_CONTEXT_KEYWORDS["name"]:
            pattern = re.compile(
                re.escape(keyword) + r"[：:]\s*([\u4e00-\u9fff]{2,4})"
            )
            for match in pattern.finditer(text):
                name = match.group(1)
                if self._validate_name(name):
                    items.append({
                        "pii_type": "name",
                        "pii_label": self.PII_TYPES["name"]["label"],
                        "value": name,
                        "start": match.start(1),
                        "end": match.end(1),
                        "confidence": 0.90,
                        "risk_level": "medium",
                        "category": "identity",
                    })

        return items

    def _validate_name(self, name: str) -> bool:
        """验证中文姓名的合理性"""
        if len(name) < 2 or len(name) > 4:
            return False

        surname = name[0]
        if surname not in self.COMMON_SURNAMES:
            double_surname = name[:2]
            if double_surname not in ["欧阳", "司马", "上官", "诸葛", "东方", "皇甫", "尉迟", "公孙", "慕容", "端木"]:
                return False

        return True

    def _detect_address(self, text: str) -> List[Dict[str, Any]]:
        """识别中国地址"""
        items = []

        for match in self._address_pattern.finditer(text):
            address = match.group(1)
            if len(address) >= 6:
                items.append({
                    "pii_type": "address",
                    "pii_label": self.PII_TYPES["address"]["label"],
                    "value": address,
                    "start": match.start(1),
                    "end": match.end(1),
                    "confidence": 0.80,
                    "risk_level": "low",
                    "category": "location",
                })

        return items

    def _detect_passport(self, text: str) -> List[Dict[str, Any]]:
        """识别护照号"""
        items = []

        for match in self._passport_pattern.finditer(text):
            passport = match.group(1)
            context_start = max(0, match.start(1) - 50)
            context_end = min(len(text), match.end(1) + 50)
            context = text[context_start:context_end]

            has_context = any(kw in context for kw in self.PII_CONTEXT_KEYWORDS["passport"])
            if has_context:
                items.append({
                    "pii_type": "passport",
                    "pii_label": self.PII_TYPES["passport"]["label"],
                    "value": passport,
                    "start": match.start(1),
                    "end": match.end(1),
                    "confidence": 0.90,
                    "risk_level": "high",
                    "category": "identity",
                })

        return items

    def _detect_driver_license(self, text: str) -> List[Dict[str, Any]]:
        """识别驾驶证号"""
        items = []

        for match in self._driver_license_pattern.finditer(text):
            license_num = match.group(1)
            context_start = max(0, match.start(1) - 50)
            context_end = min(len(text), match.end(1) + 50)
            context = text[context_start:context_end]

            has_context = any(kw in context for kw in self.PII_CONTEXT_KEYWORDS["driver_license"])
            if has_context:
                items.append({
                    "pii_type": "driver_license",
                    "pii_label": self.PII_TYPES["driver_license"]["label"],
                    "value": license_num,
                    "start": match.start(1),
                    "end": match.end(1),
                    "confidence": 0.85,
                    "risk_level": "high",
                    "category": "identity",
                })

        return items

    def _deduplicate(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """去除重叠的PII识别结果"""
        if not items:
            return items

        items.sort(key=lambda x: (x["start"], -(x["end"] - x["start"])))

        deduplicated = []
        last_end = -1

        for item in items:
            if item["start"] >= last_end:
                deduplicated.append(item)
                last_end = item["end"]
            elif item.get("confidence", 0) > 0.95 and (item["end"] - item["start"]) > (last_end - item["start"]):
                if deduplicated:
                    deduplicated[-1] = item
                else:
                    deduplicated.append(item)
                last_end = item["end"]

        return deduplicated

    def _generate_summary(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """生成PII识别摘要"""
        type_counts = {}
        category_counts = {}
        risk_counts = {"high": 0, "medium": 0, "low": 0}

        for item in items:
            pii_type = item["pii_type"]
            type_counts[pii_type] = type_counts.get(pii_type, 0) + 1

            category = item.get("category", "other")
            category_counts[category] = category_counts.get(category, 0) + 1

            risk = item.get("risk_level", "medium")
            risk_counts[risk] = risk_counts.get(risk, 0) + 1

        overall_risk = "low"
        if risk_counts["high"] >= 2:
            overall_risk = "high"
        elif risk_counts["high"] >= 1 or risk_counts["medium"] >= 3:
            overall_risk = "medium"

        return {
            "total_count": len(items),
            "type_counts": type_counts,
            "category_counts": category_counts,
            "risk_counts": risk_counts,
            "overall_risk_level": overall_risk,
            "overall_risk_label": {"high": "高风险", "medium": "中风险", "low": "低风险"}.get(overall_risk, "低风险"),
        }

    def get_pii_types(self) -> Dict[str, Any]:
        """获取支持的PII类型定义"""
        return self.PII_TYPES
