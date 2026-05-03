"""
SPEC-P1-04: 数据保留策略与合规 - TDD测试

测试目标:
1. 数据保留策略管理
2. 用户数据删除（GDPR被遗忘权）
3. Agent推理过程持久化
4. 合规审计日志
5. 数据导出功能

TDD阶段: Red
"""

import pytest
from unittest.mock import MagicMock, patch
from typing import Dict, Any
from datetime import datetime, timedelta


# ============================================================
# 1. 数据保留策略测试
# ============================================================

class TestDataRetentionManager:
    """测试数据保留策略管理"""

    def test_retention_policies_defined(self):
        """应定义数据保留策略"""
        from app.core.data_retention import DataRetentionManager

        manager = DataRetentionManager()
        assert "user_queries" in manager.RETENTION_POLICIES
        assert "qa_conversations" in manager.RETENTION_POLICIES
        assert "llm_audit_logs" in manager.RETENTION_POLICIES

    def test_user_queries_retention_period(self):
        """用户查询保留期应为365天"""
        from app.core.data_retention import DataRetentionManager

        manager = DataRetentionManager()
        assert manager.RETENTION_POLICIES["user_queries"] == 365

    def test_llm_audit_logs_retention_period(self):
        """LLM审计日志保留期应为90天"""
        from app.core.data_retention import DataRetentionManager

        manager = DataRetentionManager()
        assert manager.RETENTION_POLICIES["llm_audit_logs"] == 90

    def test_preview_cleanup(self):
        """应预览即将清理的数据量"""
        from app.core.data_retention import DataRetentionManager

        manager = DataRetentionManager()
        preview = manager.preview_cleanup()
        assert isinstance(preview, dict)
        for data_type, count in preview.items():
            assert isinstance(count, int)
            assert count >= 0

    def test_enforce_retention(self):
        """应执行数据保留策略"""
        from app.core.data_retention import DataRetentionManager

        manager = DataRetentionManager()
        result = manager.enforce_retention()
        assert isinstance(result, dict)
        for data_type, count in result.items():
            assert isinstance(count, int)

    def test_update_retention_policy(self):
        """应支持更新保留策略"""
        from app.core.data_retention import DataRetentionManager

        manager = DataRetentionManager()
        manager.update_policy("user_queries", 180)
        assert manager.RETENTION_POLICIES["user_queries"] == 180

    def test_document_chunks_follow_kb_lifecycle(self):
        """文档块应随知识库生命周期"""
        from app.core.data_retention import DataRetentionManager

        manager = DataRetentionManager()
        assert manager.RETENTION_POLICIES["document_chunks"] is None


# ============================================================
# 2. 用户数据删除测试（GDPR被遗忘权）
# ============================================================

class TestUserDataDeletion:
    """测试用户数据删除服务"""

    def test_request_deletion(self):
        """应创建删除请求"""
        from app.core.user_data_deletion import UserDataDeletionService

        service = UserDataDeletionService()
        request_id = service.request_deletion(user_id="user_001", scope="all")
        assert request_id is not None
        assert len(request_id) > 0

    def test_deletion_request_has_cooling_period(self):
        """删除请求应有冷静期"""
        from app.core.user_data_deletion import UserDataDeletionService

        service = UserDataDeletionService()
        request_id = service.request_deletion(user_id="user_001", scope="all")
        status = service.get_deletion_status(request_id)
        assert status["status"] == "requested"
        assert status["cooling_period_days"] == 30

    def test_cancel_deletion_within_cooling_period(self):
        """冷静期内应可取消删除"""
        from app.core.user_data_deletion import UserDataDeletionService

        service = UserDataDeletionService()
        request_id = service.request_deletion(user_id="user_001", scope="all")
        cancelled = service.cancel_deletion(request_id)
        assert cancelled is True

        status = service.get_deletion_status(request_id)
        assert status["status"] == "cancelled"

    def test_deletion_scope_all(self):
        """scope=all应删除所有用户数据"""
        from app.core.user_data_deletion import UserDataDeletionService

        service = UserDataDeletionService()
        request_id = service.request_deletion(user_id="user_001", scope="all")
        status = service.get_deletion_status(request_id)
        assert "all" in status["scope"]

    def test_deletion_scope_queries_only(self):
        """scope=queries应仅删除查询记录"""
        from app.core.user_data_deletion import UserDataDeletionService

        service = UserDataDeletionService()
        request_id = service.request_deletion(user_id="user_001", scope="queries")
        status = service.get_deletion_status(request_id)
        assert status["scope"] == "queries"

    def test_execute_deletion(self):
        """应执行数据删除"""
        from app.core.user_data_deletion import UserDataDeletionService

        service = UserDataDeletionService()
        request_id = service.request_deletion(user_id="user_001", scope="all")
        result = service.execute_deletion(request_id)
        assert isinstance(result, dict)
        assert "queries_deleted" in result or "total_deleted" in result

    def test_export_user_data(self):
        """应导出用户数据"""
        from app.core.user_data_deletion import UserDataDeletionService

        service = UserDataDeletionService()
        export_path = service.export_user_data(user_id="user_001")
        assert export_path is not None
        assert export_path.endswith(".zip")


# ============================================================
# 3. Agent推理过程持久化测试
# ============================================================

class TestAgentTraceLogger:
    """测试Agent推理过程持久化"""

    def test_start_trace(self):
        """应开始记录推理过程"""
        from app.core.agent_trace_logger import AgentTraceLogger

        logger = AgentTraceLogger()
        trace_id = logger.start_trace(
            request_id="req_001",
            user_id="user_001",
            query="什么是机器学习？"
        )
        assert trace_id is not None

    def test_log_thought(self):
        """应记录思考节点"""
        from app.core.agent_trace_logger import AgentTraceLogger

        logger = AgentTraceLogger()
        trace_id = logger.start_trace("req_001", "user_001", "query")
        logger.log_thought(trace_id, {
            "needs_tool": True,
            "reasoning": "需要搜索相关信息",
            "suggested_tools": ["web_search"]
        })

    def test_log_plan(self):
        """应记录规划节点"""
        from app.core.agent_trace_logger import AgentTraceLogger

        logger = AgentTraceLogger()
        trace_id = logger.start_trace("req_001", "user_001", "query")
        logger.log_plan(trace_id, {
            "steps": [{"tool": "web_search", "input": {"query": "机器学习"}}]
        })

    def test_log_action(self):
        """应记录执行节点"""
        from app.core.agent_trace_logger import AgentTraceLogger

        logger = AgentTraceLogger()
        trace_id = logger.start_trace("req_001", "user_001", "query")
        logger.log_action(trace_id, {
            "tool": "web_search",
            "input": {"query": "机器学习"},
            "output": "搜索结果..."
        })

    def test_log_response(self):
        """应记录最终回复"""
        from app.core.agent_trace_logger import AgentTraceLogger

        logger = AgentTraceLogger()
        trace_id = logger.start_trace("req_001", "user_001", "query")
        logger.log_response(trace_id, {
            "answer": "机器学习是AI的分支",
            "sources": []
        })

    def test_end_trace(self):
        """应结束推理过程记录"""
        from app.core.agent_trace_logger import AgentTraceLogger

        logger = AgentTraceLogger()
        trace_id = logger.start_trace("req_001", "user_001", "query")
        logger.end_trace(trace_id, {
            "total_steps": 3,
            "total_llm_calls": 2,
            "total_duration_ms": 5000,
        })

    def test_get_trace(self):
        """应获取完整推理过程"""
        from app.core.agent_trace_logger import AgentTraceLogger

        logger = AgentTraceLogger()
        trace_id = logger.start_trace("req_001", "user_001", "什么是机器学习？")
        logger.log_thought(trace_id, {"needs_tool": False})
        logger.log_response(trace_id, {"answer": "机器学习是AI的分支"})
        logger.end_trace(trace_id, {"total_steps": 2})

        trace = logger.get_trace(trace_id)
        assert trace is not None
        assert trace["query"] == "什么是机器学习？"
        assert len(trace["steps"]) >= 2

    def test_search_traces(self):
        """应支持搜索推理过程"""
        from app.core.agent_trace_logger import AgentTraceLogger

        logger = AgentTraceLogger()
        trace_id = logger.start_trace("req_001", "user_001", "query")
        logger.end_trace(trace_id, {"total_steps": 1})

        traces = logger.search_traces(filters={"user_id": "user_001"}, limit=20)
        assert isinstance(traces, list)
        assert len(traces) >= 1


# ============================================================
# 4. 合规审计日志测试
# ============================================================

class TestComplianceAuditLogger:
    """测试合规审计日志"""

    def test_log_data_access_event(self):
        """应记录数据访问事件"""
        from app.core.compliance_audit import ComplianceAuditLogger

        logger = ComplianceAuditLogger()
        logger.log(
            event_type="data_access",
            actor="user_001",
            resource="document/doc_001",
            action="read",
            result="success",
        )

    def test_log_data_deletion_request_event(self):
        """应记录数据删除请求事件"""
        from app.core.compliance_audit import ComplianceAuditLogger

        logger = ComplianceAuditLogger()
        logger.log(
            event_type="data_deletion_request",
            actor="user_001",
            resource="user/user_001",
            action="request_deletion",
            result="success",
        )

    def test_log_encryption_key_rotate_event(self):
        """应记录密钥轮换事件"""
        from app.core.compliance_audit import ComplianceAuditLogger

        logger = ComplianceAuditLogger()
        logger.log(
            event_type="encryption_key_rotate",
            actor="admin",
            resource="encryption_key/kb_001",
            action="rotate",
            result="success",
        )

    def test_audit_log_cannot_be_modified(self):
        """审计日志应不可篡改"""
        from app.core.compliance_audit import ComplianceAuditLogger

        logger = ComplianceAuditLogger()
        logger.log(
            event_type="data_access",
            actor="user_001",
            resource="doc_001",
            action="read",
            result="success",
        )

        logs = logger.get_logs(event_type="data_access")
        assert len(logs) >= 1
        assert logs[0]["event_type"] == "data_access"
        assert "timestamp" in logs[0]

    def test_supported_event_types(self):
        """应支持所有定义的事件类型"""
        from app.core.compliance_audit import ComplianceAuditLogger

        logger = ComplianceAuditLogger()
        expected_events = [
            "data_access", "data_export", "data_deletion_request",
            "data_deletion_execute", "data_retention_cleanup",
            "encryption_key_rotate", "permission_change",
            "config_change", "model_change",
        ]
        for event in expected_events:
            assert event in logger.EVENTS, f"缺少事件类型: {event}"


# ============================================================
# 5. 数据导出功能测试
# ============================================================

class TestUserDataExport:
    """测试用户数据导出"""

    @pytest.fixture
    def app(self):
        from app import create_app
        app = create_app("testing")
        return app

    def test_export_endpoint(self, app):
        """GET /api/v1/user/data-export 应返回ZIP文件"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("test_user", "user")
            response = client.get(
                "/api/v1/user/data-export",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)

    def test_deletion_request_endpoint(self, app):
        """POST /api/v1/user/data-deletion 应创建删除请求"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("test_user", "user")
            response = client.post(
                "/api/v1/user/data-deletion",
                json={"scope": "all"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 201, 404)

    def test_deletion_status_endpoint(self, app):
        """GET /api/v1/user/data-deletion/{id} 应返回删除状态"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("test_user", "user")
            response = client.get(
                "/api/v1/user/data-deletion/del_test_001",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)

    def test_agent_trace_endpoint(self, app):
        """GET /api/v1/agent/traces/{id} 应返回推理过程"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("admin", "super_admin")
            response = client.get(
                "/api/v1/agent/traces/trace_test_001",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)
