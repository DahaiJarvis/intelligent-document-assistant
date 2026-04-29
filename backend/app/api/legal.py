"""
法律行业模块API

提供合同版本对比、判例智能匹配、合同风险标注等接口。

接口列表：
1. POST /api/legal/contract/compare - 合同版本智能对比
2. POST /api/legal/case/match - 判例智能匹配
3. POST /api/legal/contract/annotate - 合同风险标注
4. GET /api/legal/ontology - 获取法律本体定义
5. GET /api/legal/contract-types - 获取合同类型列表
6. GET /api/legal/risk-rules - 获取风险规则列表
7. GET /api/legal/case-causes - 获取案由分类
8. GET /api/legal/cases - 获取判例列表
"""

from flask import Blueprint, jsonify, request

from app.security.auth import login_required

legal_bp = Blueprint("legal", __name__, url_prefix="/api/legal")


@legal_bp.route("/contract/compare", methods=["POST"])
@login_required
def compare_contract_versions():
    """
    合同版本智能对比

    请求体：
    {
        "old_text": "旧版合同文本",
        "new_text": "新版合同文本",
        "contract_type": "purchase_contract"  // 可选，为空时自动分类
    }

    返回：
    {
        "code": 200,
        "data": {
            "contract_type": "purchase_contract",
            "contract_type_label": "采购合同",
            "old_clause_count": 12,
            "new_clause_count": 14,
            "diffs": [...],
            "summary": {
                "total_changes": 5,
                "high_risk_count": 1,
                "medium_risk_count": 2,
                "low_risk_count": 2,
                "overall_risk_level": "medium",
                "overall_risk_label": "中风险"
            }
        }
    }
    """
    data = request.get_json(silent=True) or {}
    old_text = data.get("old_text", "")
    new_text = data.get("new_text", "")
    contract_type = data.get("contract_type")

    if not old_text or not old_text.strip():
        return jsonify({"code": 400, "message": "旧版合同文本不能为空"}), 400
    if not new_text or not new_text.strip():
        return jsonify({"code": 400, "message": "新版合同文本不能为空"}), 400

    try:
        from app.core.contract_version_comparator import ContractVersionComparator
        comparator = ContractVersionComparator.get_instance()
        result = comparator.compare_versions(old_text, new_text, contract_type)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": f"合同版本对比失败: {str(e)}"}), 500


@legal_bp.route("/case/match", methods=["POST"])
@login_required
def match_cases():
    """
    判例智能匹配

    请求体：
    {
        "query": "案件描述或合同文本",
        "case_cause": "sales_contract_dispute",  // 可选，为空时自动识别
        "top_k": 10  // 返回前K个最相关判例，默认10
    }

    返回：
    {
        "code": 200,
        "data": {
            "detected_case_cause": "sales_contract_dispute",
            "detected_case_cause_label": "买卖合同纠纷",
            "elements": {...},
            "matches": [...],
            "total_matches": 5
        }
    }
    """
    data = request.get_json(silent=True) or {}
    query = data.get("query", "")
    case_cause = data.get("case_cause")
    top_k = data.get("top_k", 10)

    if not query or not query.strip():
        return jsonify({"code": 400, "message": "查询文本不能为空"}), 400

    if not isinstance(top_k, int) or top_k < 1:
        top_k = 10
    top_k = min(top_k, 50)

    try:
        from app.core.case_matcher import CaseMatcher
        matcher = CaseMatcher.get_instance()
        result = matcher.match_cases(query, case_cause, top_k)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": f"判例匹配失败: {str(e)}"}), 500


@legal_bp.route("/contract/annotate", methods=["POST"])
@login_required
def annotate_contract_risks():
    """
    合同风险标注

    请求体：
    {
        "text": "合同文本内容",
        "contract_type": "purchase_contract"  // 可选，为空时自动分类
    }

    返回：
    {
        "code": 200,
        "data": {
            "contract_type": "purchase_contract",
            "contract_type_label": "采购合同",
            "clause_count": 15,
            "risk_items": [...],
            "missing_clauses": [...],
            "summary": {
                "overall_risk_level": "medium",
                "overall_risk_label": "中风险",
                "high_risk_count": 1,
                "medium_risk_count": 3,
                "low_risk_count": 1,
                "missing_clause_count": 2,
                "total_risk_count": 5
            }
        }
    }
    """
    data = request.get_json(silent=True) or {}
    text = data.get("text", "")
    contract_type = data.get("contract_type")

    if not text or not text.strip():
        return jsonify({"code": 400, "message": "合同文本不能为空"}), 400

    try:
        from app.core.contract_risk_annotator import ContractRiskAnnotator
        annotator = ContractRiskAnnotator.get_instance()
        result = annotator.annotate_risks(text, contract_type)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": f"合同风险标注失败: {str(e)}"}), 500


@legal_bp.route("/ontology", methods=["GET"])
@login_required
def get_ontology():
    """
    获取法律本体定义

    查询参数：
    - type: ontology类型(entity_types/relation_types/contract_types/risk_categories/risk_rules/case_cause_categories/case_element_schema/version_diff_types)
    """
    from app.core.legal_ontology import LegalOntology
    ontology = LegalOntology()

    ontology_type = request.args.get("type", "all")

    type_map = {
        "entity_types": ontology.get_entity_types,
        "relation_types": ontology.get_relation_types,
        "contract_types": ontology.get_contract_types,
        "risk_categories": ontology.get_risk_categories,
        "risk_rules": ontology.get_risk_rules,
        "case_cause_categories": ontology.get_case_cause_categories,
        "case_element_schema": ontology.get_case_element_schema,
        "version_diff_types": ontology.get_version_diff_types,
    }

    if ontology_type == "all":
        result = {
            "entity_types": ontology.get_entity_types(),
            "relation_types": ontology.get_relation_types(),
            "contract_types": ontology.get_contract_types(),
            "risk_categories": ontology.get_risk_categories(),
        }
    elif ontology_type in type_map:
        if ontology_type == "risk_rules":
            contract_type = request.args.get("contract_type")
            result = type_map[ontology_type](contract_type)
        else:
            result = type_map[ontology_type]()
    else:
        return jsonify({"code": 400, "message": f"不支持的本体类型: {ontology_type}"}), 400

    return jsonify({"code": 200, "data": result})


@legal_bp.route("/contract-types", methods=["GET"])
@login_required
def get_contract_types():
    """获取法律合同类型列表"""
    from app.core.legal_ontology import LegalOntology
    ontology = LegalOntology()
    result = ontology.get_all_contract_type_labels()
    return jsonify({"code": 200, "data": result})


@legal_bp.route("/risk-rules", methods=["GET"])
@login_required
def get_risk_rules():
    """
    获取法律风险规则列表

    查询参数：
    - contract_type: 按合同类型筛选（可选）
    """
    from app.core.legal_ontology import LegalOntology
    ontology = LegalOntology()
    contract_type = request.args.get("contract_type")
    result = ontology.get_risk_rules(contract_type)
    return jsonify({"code": 200, "data": result})


@legal_bp.route("/case-causes", methods=["GET"])
@login_required
def get_case_causes():
    """获取案由分类列表"""
    from app.core.legal_ontology import LegalOntology
    ontology = LegalOntology()
    result = ontology.get_all_case_cause_labels()
    return jsonify({"code": 200, "data": result})


@legal_bp.route("/cases", methods=["GET"])
@login_required
def get_cases():
    """获取判例列表"""
    from app.core.case_matcher import CaseMatcher
    matcher = CaseMatcher.get_instance()
    result = matcher.get_all_cases()
    return jsonify({"code": 200, "data": result})
