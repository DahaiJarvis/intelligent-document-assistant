"""
金融行业模块API

提供金融合同风险审查、财报智能解析、征信报告结构化等接口。

接口列表：
1. POST /api/financial/contract/analyze - 金融合同风险审查
2. POST /api/financial/report/parse - 财报智能解析
3. POST /api/financial/credit/parse - 征信报告结构化
4. GET /api/financial/ontology - 获取金融本体定义
5. GET /api/financial/contract-types - 获取合同类型列表
6. GET /api/financial/risk-rules - 获取风险规则列表
"""

from flask import Blueprint, jsonify, request

from app.security.auth import login_required

financial_bp = Blueprint("financial", __name__, url_prefix="/api/financial")


@financial_bp.route("/contract/analyze", methods=["POST"])
@login_required
def analyze_contract():
    """
    金融合同风险审查

    请求体：
    {
        "text": "合同文本内容",
        "contract_type": "loan_contract",  // 可选，为空时自动分类
        "perspective": "borrower"           // 审查视角: borrower(借款人) / lender(贷款人)
    }

    返回：
    {
        "code": 200,
        "data": {
            "contract_type": "loan_contract",
            "contract_type_label": "借款合同",
            "perspective": "borrower",
            "clause_count": 25,
            "risk_items": [...],
            "missing_clauses": [...],
            "summary": {
                "overall_risk_level": "high",
                "overall_risk_label": "高风险",
                "high_risk_count": 2,
                "medium_risk_count": 3,
                "low_risk_count": 1,
                "missing_clause_count": 1,
                "total_risk_count": 6
            }
        }
    }
    """
    data = request.get_json(silent=True) or {}
    text = data.get("text", "")
    contract_type = data.get("contract_type")
    perspective = data.get("perspective", "borrower")

    if not text or not text.strip():
        return jsonify({"code": 400, "message": "合同文本不能为空"}), 400

    if perspective not in ("borrower", "lender"):
        perspective = "borrower"

    try:
        from app.core.contract_risk_analyzer import ContractRiskAnalyzer
        analyzer = ContractRiskAnalyzer.get_instance()
        result = analyzer.analyze_contract(text, contract_type, perspective)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": f"合同风险审查失败: {str(e)}"}), 500


@financial_bp.route("/report/parse", methods=["POST"])
@login_required
def parse_financial_report():
    """
    财报智能解析

    请求体：
    {
        "text": "财务报告文本内容",
        "report_type": "balance_sheet,income_statement"  // 可选，为空时自动识别
    }

    返回：
    {
        "code": 200,
        "data": {
            "report_type": "balance_sheet,income_statement",
            "statements": {...},
            "ratios": {...},
            "anomalies": [...],
            "summary": {...}
        }
    }
    """
    data = request.get_json(silent=True) or {}
    text = data.get("text", "")
    report_type = data.get("report_type")

    if not text or not text.strip():
        return jsonify({"code": 400, "message": "财务报告文本不能为空"}), 400

    try:
        from app.core.financial_report_parser import FinancialReportParser
        parser = FinancialReportParser.get_instance()
        result = parser.parse_report(text, report_type)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": f"财报解析失败: {str(e)}"}), 500


@financial_bp.route("/credit/parse", methods=["POST"])
@login_required
def parse_credit_report():
    """
    征信报告结构化

    请求体：
    {
        "text": "征信报告文本内容",
        "report_type": "personal_credit"  // 可选: personal_credit / enterprise_credit，为空时自动识别
    }

    返回：
    {
        "code": 200,
        "data": {
            "report_type": "personal_credit",
            "report_type_label": "个人征信报告",
            "sections": {...},
            "assessment": {...},
            "risk_flags": [...]
        }
    }
    """
    data = request.get_json(silent=True) or {}
    text = data.get("text", "")
    report_type = data.get("report_type")

    if not text or not text.strip():
        return jsonify({"code": 400, "message": "征信报告文本不能为空"}), 400

    try:
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()
        result = parser.parse_credit_report(text, report_type)
        return jsonify({"code": 200, "data": result})
    except Exception as e:
        return jsonify({"code": 500, "message": f"征信报告解析失败: {str(e)}"}), 500


@financial_bp.route("/ontology", methods=["GET"])
@login_required
def get_ontology():
    """
    获取金融本体定义

    查询参数：
    - type: ontology类型(entity_types/relation_types/contract_types/risk_categories/risk_rules/statement_fields/financial_ratios/credit_report_fields)

    返回：
    {
        "code": 200,
        "data": {...}
    }
    """
    from app.core.financial_ontology import FinancialOntology
    ontology = FinancialOntology()

    ontology_type = request.args.get("type", "all")

    type_map = {
        "entity_types": ontology.get_entity_types,
        "relation_types": ontology.get_relation_types,
        "contract_types": ontology.get_contract_types,
        "risk_categories": ontology.get_risk_categories,
        "risk_rules": ontology.get_risk_rules,
        "statement_fields": ontology.get_statement_fields,
        "financial_ratios": ontology.get_financial_ratios,
        "credit_report_fields": ontology.get_credit_report_fields,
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
        elif ontology_type == "statement_fields":
            statement_type = request.args.get("statement_type")
            result = type_map[ontology_type](statement_type)
        elif ontology_type == "financial_ratios":
            category = request.args.get("category")
            result = type_map[ontology_type](category)
        elif ontology_type == "credit_report_fields":
            report_type = request.args.get("report_type")
            result = type_map[ontology_type](report_type)
        else:
            result = type_map[ontology_type]()
    else:
        return jsonify({"code": 400, "message": f"不支持的本体类型: {ontology_type}"}), 400

    return jsonify({"code": 200, "data": result})


@financial_bp.route("/contract-types", methods=["GET"])
@login_required
def get_contract_types():
    """
    获取合同类型列表

    返回所有金融合同类型及其子类型。
    """
    from app.core.financial_ontology import FinancialOntology
    ontology = FinancialOntology()
    result = ontology.get_all_contract_type_labels()
    return jsonify({"code": 200, "data": result})


@financial_bp.route("/risk-rules", methods=["GET"])
@login_required
def get_risk_rules():
    """
    获取风险规则列表

    查询参数：
    - contract_type: 按合同类型筛选（可选）
    """
    from app.core.financial_ontology import FinancialOntology
    ontology = FinancialOntology()
    contract_type = request.args.get("contract_type")
    result = ontology.get_risk_rules(contract_type)
    return jsonify({"code": 200, "data": result})
