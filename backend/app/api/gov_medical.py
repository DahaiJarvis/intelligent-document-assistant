"""
政务/医疗行业模块API

提供政务公文审校、政策文件解读、病历结构化、临床试验合规检查等接口。

接口列表：
1. POST /api/gov-medical/gov/review - 政务公文审校
2. POST /api/gov-medical/gov/review/batch - 批量公文审校
3. GET /api/gov-medical/gov/doc-types - 获取公文类型列表
4. GET /api/gov-medical/gov/format-rules - 获取格式规范规则
5. GET /api/gov-medical/gov/typo-rules - 获取错别字检测规则
6. POST /api/gov-medical/policy/interpret - 政策文件解读
7. GET /api/gov-medical/policy/types - 获取政策类型列表
8. GET /api/gov-medical/policy/elements - 获取政策要素定义
9. POST /api/gov-medical/medical/parse - 病历结构化
10. POST /api/gov-medical/medical/parse/batch - 批量病历结构化
11. GET /api/gov-medical/medical/record-types - 获取病历类型列表
12. GET /api/gov-medical/medical/record-fields - 获取病历字段定义
13. POST /api/gov-medical/clinical/check - 临床试验合规检查
14. GET /api/gov-medical/clinical/frameworks - 获取合规框架列表
15. GET /api/gov-medical/clinical/doc-types - 获取临床试验文档类型
16. GET /api/gov-medical/clinical/rules - 获取合规规则列表
"""

from flask import Blueprint, jsonify, request

from app.core.gov_doc_reviewer import GovDocReviewer
from app.core.policy_interpreter import PolicyInterpreterter
from app.core.medical_record_parser import MedicalRecordParser
from app.core.clinical_compliance import ClinicalCompliance
from app.security.auth import login_required
from app.utils.logger import logger

gov_medical_bp = Blueprint("gov_medical", __name__, url_prefix="/api/gov-medical")


@gov_medical_bp.route("/gov/review", methods=["POST"])
@login_required
def review_gov_doc():
    """
    政务公文审校

    请求体：
    {
        "text": "公文文本",
        "doc_type": "notification",  // 可选，为空时自动分类
        "check_categories": ["format", "typo", "colloquial", "number_format"]  // 可选
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    text = data["text"]
    doc_type = data.get("doc_type")
    check_categories = data.get("check_categories")

    try:
        reviewer = GovDocReviewer()
        result = reviewer.review_document(text, doc_type, check_categories)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        logger.error("Gov doc review failed: %s", str(e))
        return jsonify({"code": 500, "message": f"公文审校失败: {str(e)}"}), 500


@gov_medical_bp.route("/gov/review/batch", methods=["POST"])
@login_required
def review_gov_doc_batch():
    """
    批量公文审校

    请求体：
    {
        "documents": [
            {"text": "公文1文本", "doc_type": "notification"},
            {"text": "公文2文本"}
        ],
        "check_categories": ["format", "typo"]
    }
    """
    data = request.get_json()
    if not data or "documents" not in data:
        return jsonify({"code": 400, "message": "缺少documents参数"}), 400

    documents = data["documents"]
    check_categories = data.get("check_categories")

    try:
        reviewer = GovDocReviewer()
        results = []
        for doc in documents:
            text = doc.get("text", "")
            doc_type = doc.get("doc_type")
            result = reviewer.review_document(text, doc_type, check_categories)
            results.append(result)

        return jsonify({"code": 200, "data": {"results": results, "total": len(results)}})
    except Exception as e:
        logger.error("Batch gov doc review failed: %s", str(e))
        return jsonify({"code": 500, "message": f"批量审校失败: {str(e)}"}), 500


@gov_medical_bp.route("/gov/doc-types", methods=["GET"])
@login_required
def get_gov_doc_types():
    """获取公文类型列表"""
    try:
        reviewer = GovDocReviewer()
        doc_types = reviewer.get_doc_types()
        return jsonify({"code": 200, "data": doc_types})
    except Exception as e:
        logger.error("Get gov doc types failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取公文类型失败: {str(e)}"}), 500


@gov_medical_bp.route("/gov/format-rules", methods=["GET"])
@login_required
def get_format_rules():
    """获取格式规范规则"""
    try:
        reviewer = GovDocReviewer()
        rules = reviewer.get_format_rules()
        return jsonify({"code": 200, "data": rules})
    except Exception as e:
        logger.error("Get format rules failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取格式规则失败: {str(e)}"}), 500


@gov_medical_bp.route("/gov/typo-rules", methods=["GET"])
@login_required
def get_typo_rules():
    """获取错别字检测规则"""
    try:
        reviewer = GovDocReviewer()
        rules = reviewer.get_typo_rules()
        return jsonify({"code": 200, "data": rules})
    except Exception as e:
        logger.error("Get typo rules failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取错别字规则失败: {str(e)}"}), 500


@gov_medical_bp.route("/policy/interpret", methods=["POST"])
@login_required
def interpret_policy():
    """
    政策文件解读

    请求体：
    {
        "text": "政策文件文本",
        "policy_type": "subsidy"  // 可选，为空时自动分类
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    text = data["text"]
    policy_type = data.get("policy_type")

    try:
        interpreter = PolicyInterpreterter()
        result = interpreter.interpret_policy(text, policy_type)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        logger.error("Policy interpretation failed: %s", str(e))
        return jsonify({"code": 500, "message": f"政策解读失败: {str(e)}"}), 500


@gov_medical_bp.route("/policy/types", methods=["GET"])
@login_required
def get_policy_types():
    """获取政策类型列表"""
    try:
        interpreter = PolicyInterpreterter()
        types = interpreter.get_policy_types()
        return jsonify({"code": 200, "data": types})
    except Exception as e:
        logger.error("Get policy types failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取政策类型失败: {str(e)}"}), 500


@gov_medical_bp.route("/policy/elements", methods=["GET"])
@login_required
def get_policy_elements():
    """获取政策要素定义"""
    try:
        interpreter = PolicyInterpreterter()
        elements = interpreter.get_policy_elements()
        return jsonify({"code": 200, "data": elements})
    except Exception as e:
        logger.error("Get policy elements failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取政策要素失败: {str(e)}"}), 500


@gov_medical_bp.route("/medical/parse", methods=["POST"])
@login_required
def parse_medical_record():
    """
    病历结构化

    请求体：
    {
        "text": "病历文本",
        "record_type": "outpatient"  // 可选，为空时自动分类
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    text = data["text"]
    record_type = data.get("record_type")

    try:
        parser = MedicalRecordParser()
        result = parser.parse_record(text, record_type)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        logger.error("Medical record parsing failed: %s", str(e))
        return jsonify({"code": 500, "message": f"病历结构化失败: {str(e)}"}), 500


@gov_medical_bp.route("/medical/parse/batch", methods=["POST"])
@login_required
def parse_medical_record_batch():
    """
    批量病历结构化

    请求体：
    {
        "records": [
            {"text": "病历1文本", "record_type": "outpatient"},
            {"text": "病历2文本"}
        ]
    }
    """
    data = request.get_json()
    if not data or "records" not in data:
        return jsonify({"code": 400, "message": "缺少records参数"}), 400

    records = data["records"]

    try:
        parser = MedicalRecordParser()
        results = []
        for record in records:
            text = record.get("text", "")
            record_type = record.get("record_type")
            result = parser.parse_record(text, record_type)
            results.append(result)

        return jsonify({"code": 200, "data": {"results": results, "total": len(results)}})
    except Exception as e:
        logger.error("Batch medical record parsing failed: %s", str(e))
        return jsonify({"code": 500, "message": f"批量结构化失败: {str(e)}"}), 500


@gov_medical_bp.route("/medical/record-types", methods=["GET"])
@login_required
def get_record_types():
    """获取病历类型列表"""
    try:
        parser = MedicalRecordParser()
        types = parser.get_record_types()
        return jsonify({"code": 200, "data": types})
    except Exception as e:
        logger.error("Get record types failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取病历类型失败: {str(e)}"}), 500


@gov_medical_bp.route("/medical/record-fields", methods=["GET"])
@login_required
def get_record_fields():
    """
    获取病历字段定义

    查询参数：
    - record_type: 病历类型(outpatient/inpatient)，为空时返回全部
    """
    record_type = request.args.get("record_type")

    try:
        parser = MedicalRecordParser()
        fields = parser.get_record_fields(record_type)
        return jsonify({"code": 200, "data": fields})
    except Exception as e:
        logger.error("Get record fields failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取病历字段失败: {str(e)}"}), 500


@gov_medical_bp.route("/clinical/check", methods=["POST"])
@login_required
def check_clinical_compliance():
    """
    临床试验合规检查

    请求体：
    {
        "text": "临床试验文档文本",
        "framework": "NMPA_GCP",  // 可选，为空时检查全部框架
        "doc_type": "protocol"  // 可选，为空时自动分类
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    text = data["text"]
    framework = data.get("framework")
    doc_type = data.get("doc_type")

    try:
        checker = ClinicalCompliance()
        result = checker.check_compliance(text, framework, doc_type)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        logger.error("Clinical compliance check failed: %s", str(e))
        return jsonify({"code": 500, "message": f"合规检查失败: {str(e)}"}), 500


@gov_medical_bp.route("/clinical/frameworks", methods=["GET"])
@login_required
def get_clinical_frameworks():
    """获取合规框架列表"""
    try:
        checker = ClinicalCompliance()
        frameworks = checker.get_frameworks()
        return jsonify({"code": 200, "data": frameworks})
    except Exception as e:
        logger.error("Get clinical frameworks failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取合规框架失败: {str(e)}"}), 500


@gov_medical_bp.route("/clinical/doc-types", methods=["GET"])
@login_required
def get_clinical_doc_types():
    """获取临床试验文档类型"""
    try:
        checker = ClinicalCompliance()
        doc_types = checker.get_doc_types()
        return jsonify({"code": 200, "data": doc_types})
    except Exception as e:
        logger.error("Get clinical doc types failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取文档类型失败: {str(e)}"}), 500


@gov_medical_bp.route("/clinical/rules", methods=["GET"])
@login_required
def get_clinical_rules():
    """
    获取合规规则列表

    查询参数：
    - framework: 合规框架(FDA_21_CFR_Part11/NMPA_GCP)，为空时返回全部
    """
    framework = request.args.get("framework")

    try:
        from app.core.medical_ontology import MedicalOntology
        ontology = MedicalOntology()
        if framework:
            rules = ontology.get_compliance_rules(framework)
        else:
            rules = ontology.get_all_compliance_rules_flat()
        return jsonify({"code": 200, "data": rules})
    except Exception as e:
        logger.error("Get clinical rules failed: %s", str(e))
        return jsonify({"code": 500, "message": f"获取合规规则失败: {str(e)}"}), 500
