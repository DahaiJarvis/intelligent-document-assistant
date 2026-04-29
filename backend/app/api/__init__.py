from flask import Blueprint

from app.api.qa import qa_bp
from app.api.knowledge_base import kb_bp
from app.api.user import user_bp
from app.api.auth import auth_bp
from app.api.monitoring import monitoring_bp
from app.api.graph import graph_bp
from app.api.admin import admin_bp
from app.api.workflow import workflow_bp
from app.api.multimodal import multimodal_bp
from app.api.financial import financial_bp
from app.api.legal import legal_bp
from app.api.compliance import compliance_bp
from app.api.collaboration import collaboration_bp
from app.api.gov_medical import gov_medical_bp
from app.api.platform import platform_bp


def register_blueprints(app):
    app.register_blueprint(qa_bp)
    app.register_blueprint(kb_bp)
    app.register_blueprint(user_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(monitoring_bp)
    app.register_blueprint(graph_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(workflow_bp)
    app.register_blueprint(multimodal_bp)
    app.register_blueprint(financial_bp)
    app.register_blueprint(legal_bp)
    app.register_blueprint(compliance_bp)
    app.register_blueprint(collaboration_bp)
    app.register_blueprint(gov_medical_bp)
    app.register_blueprint(platform_bp)
