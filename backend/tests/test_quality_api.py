"""
质量评估API接口测试 - TDD驱动

覆盖范围：
1. POST /api/v1/qa/feedback - 提交用户反馈（扩展现有接口）
2. POST /api/v1/qa/conversation-rating - 提交对话评分
3. GET /api/v1/monitoring/quality-stats - 查询质量评估结果
4. GET /api/v1/quality/review/pending - 获取待审核列表
5. POST /api/v1/quality/review/submit - 提交审核评分
6. GET /api/v1/quality/review/consistency - 审核一致性报告
7. 认证与权限控制
"""

import pytest
from app import create_app
from app.extensions import db as _db


class TestFeedbackAPI:
    """用户反馈API测试"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        with self.app.app_context():
            _db.create_all()
            self._ensure_super_admin()
            yield
            _db.session.remove()
            _db.drop_all()

    @staticmethod
    def _ensure_super_admin():
        import bcrypt
        from app.models.user import User

        admin = User.query.filter_by(role="super_admin").first()
        if admin is None:
            password_hash = bcrypt.hashpw("admin123".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
            admin = User(
                username="admin",
                email="admin@system.local",
                password_hash=password_hash,
                role="super_admin",
                is_active=True,
            )
            _db.session.add(admin)
            _db.session.commit()

    def _login(self, client, username="admin", password="admin123"):
        return client.post("/api/v1/auth/login", json={
            "username": username,
            "password": password,
        })

    def _create_message(self, client):
        """创建测试用的对话消息，返回message_id"""
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id", title="测试会话")
        _db.session.add(session)
        _db.session.flush()

        message = ChatMessage(
            session_id=session.id, role="assistant", content="测试回答内容"
        )
        _db.session.add(message)
        _db.session.commit()
        return message.id

    def test_submit_positive_feedback(self):
        """提交positive反馈"""
        client = self.app.test_client()
        self._login(client)

        message_id = self._create_message(client)

        resp = client.post("/api/v1/qa/feedback", json={
            "message_id": message_id,
            "feedback": "positive",
        })
        data = resp.get_json()
        assert data["code"] == 200
        assert data["data"]["feedback_recorded"] is True

    def test_submit_negative_feedback(self):
        """提交negative反馈"""
        client = self.app.test_client()
        self._login(client)

        message_id = self._create_message(client)

        resp = client.post("/api/v1/qa/feedback", json={
            "message_id": message_id,
            "feedback": "negative",
        })
        data = resp.get_json()
        assert data["code"] == 200
        assert data["data"]["feedback_recorded"] is True

    def test_submit_negative_feedback_with_reason(self):
        """提交negative反馈带原因"""
        client = self.app.test_client()
        self._login(client)

        message_id = self._create_message(client)

        resp = client.post("/api/v1/qa/feedback", json={
            "message_id": message_id,
            "feedback": "negative",
            "reason": "factual_error",
        })
        data = resp.get_json()
        assert data["code"] == 200

    def test_submit_feedback_with_reason_and_detail(self):
        """提交反馈带原因和详情（扩展字段）"""
        client = self.app.test_client()
        self._login(client)

        message_id = self._create_message(client)

        resp = client.post("/api/v1/qa/feedback", json={
            "message_id": message_id,
            "feedback": "negative",
            "reason": "factual_error",
            "detail": "回答中关于迪士尼开放时间的信息有误",
        })
        data = resp.get_json()
        assert data["code"] == 200

    def test_feedback_invalid_value(self):
        """feedback值不是positive/negative时返回400"""
        client = self.app.test_client()
        self._login(client)

        message_id = self._create_message(client)

        resp = client.post("/api/v1/qa/feedback", json={
            "message_id": message_id,
            "feedback": "like",
        })
        data = resp.get_json()
        assert data["code"] in (400, 422)

    def test_feedback_invalid_reason(self):
        """reason值不在预定义列表时返回400"""
        client = self.app.test_client()
        self._login(client)

        message_id = self._create_message(client)

        resp = client.post("/api/v1/qa/feedback", json={
            "message_id": message_id,
            "feedback": "negative",
            "reason": "invalid_reason",
        })
        data = resp.get_json()
        assert data["code"] in (400, 422)

    def test_feedback_unauthenticated(self):
        """未认证用户提交反馈返回401"""
        client = self.app.test_client()

        resp = client.post("/api/v1/qa/feedback", json={
            "message_id": "some_id",
            "feedback": "positive",
        })
        data = resp.get_json()
        assert data["code"] == 401

    def test_feedback_nonexistent_message(self):
        """不存在的message_id返回404"""
        client = self.app.test_client()
        self._login(client)

        resp = client.post("/api/v1/qa/feedback", json={
            "message_id": "nonexistent_id",
            "feedback": "positive",
        })
        data = resp.get_json()
        assert data["code"] in (404, 400)

    def test_feedback_reason_options(self):
        """reason字段支持预定义选项"""
        valid_reasons = ["factual_error", "irrelevant", "incomplete", "unclear", "unsafe", "other"]
        client = self.app.test_client()
        self._login(client)

        for reason in valid_reasons:
            message_id = self._create_message(client)
            resp = client.post("/api/v1/qa/feedback", json={
                "message_id": message_id,
                "feedback": "negative",
                "reason": reason,
            })
            data = resp.get_json()
            assert data["code"] == 200, f"reason={reason} should be accepted"


class TestConversationRatingAPI:
    """对话评分API测试"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        with self.app.app_context():
            _db.create_all()
            self._ensure_super_admin()
            yield
            _db.session.remove()
            _db.drop_all()

    @staticmethod
    def _ensure_super_admin():
        import bcrypt
        from app.models.user import User

        admin = User.query.filter_by(role="super_admin").first()
        if admin is None:
            password_hash = bcrypt.hashpw("admin123".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
            admin = User(
                username="admin",
                email="admin@system.local",
                password_hash=password_hash,
                role="super_admin",
                is_active=True,
            )
            _db.session.add(admin)
            _db.session.commit()

    def _login(self, client, username="admin", password="admin123"):
        return client.post("/api/v1/auth/login", json={
            "username": username,
            "password": password,
        })

    def test_submit_conversation_rating(self):
        """提交对话评分"""
        client = self.app.test_client()
        self._login(client)

        from app.models.chat import ChatSession

        session = ChatSession(user_id="test_user_id", title="测试会话")
        _db.session.add(session)
        _db.session.commit()

        resp = client.post("/api/v1/qa/conversation-rating", json={
            "session_id": session.id,
            "rating": 4,
        })
        data = resp.get_json()
        assert data["code"] == 200

    def test_conversation_rating_with_comment(self):
        """提交对话评分带评论"""
        client = self.app.test_client()
        self._login(client)

        from app.models.chat import ChatSession

        session = ChatSession(user_id="test_user_id", title="测试会话")
        _db.session.add(session)
        _db.session.commit()

        resp = client.post("/api/v1/qa/conversation-rating", json={
            "session_id": session.id,
            "rating": 3,
            "comment": "回答不够完整",
        })
        data = resp.get_json()
        assert data["code"] == 200

    def test_conversation_rating_range_1_to_5(self):
        """评分范围1-5"""
        client = self.app.test_client()
        self._login(client)

        from app.models.chat import ChatSession

        session = ChatSession(user_id="test_user_id", title="测试会话")
        _db.session.add(session)
        _db.session.commit()

        for rating in [1, 2, 3, 4, 5]:
            resp = client.post("/api/v1/qa/conversation-rating", json={
                "session_id": session.id,
                "rating": rating,
            })
            data = resp.get_json()
            assert data["code"] == 200, f"rating={rating} should be accepted"

    def test_conversation_rating_out_of_range(self):
        """评分超出1-5范围返回400"""
        client = self.app.test_client()
        self._login(client)

        from app.models.chat import ChatSession

        session = ChatSession(user_id="test_user_id", title="测试会话")
        _db.session.add(session)
        _db.session.commit()

        for invalid_rating in [0, 6, -1, 10]:
            resp = client.post("/api/v1/qa/conversation-rating", json={
                "session_id": session.id,
                "rating": invalid_rating,
            })
            data = resp.get_json()
            assert data["code"] in (400, 422), f"rating={invalid_rating} should be rejected"


class TestQualityStatsAPI:
    """质量评估结果查询API测试"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        with self.app.app_context():
            _db.create_all()
            self._ensure_super_admin()
            yield
            _db.session.remove()
            _db.drop_all()

    @staticmethod
    def _ensure_super_admin():
        import bcrypt
        from app.models.user import User

        admin = User.query.filter_by(role="super_admin").first()
        if admin is None:
            password_hash = bcrypt.hashpw("admin123".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
            admin = User(
                username="admin",
                email="admin@system.local",
                password_hash=password_hash,
                role="super_admin",
                is_active=True,
            )
            _db.session.add(admin)
            _db.session.commit()

    def _login(self, client, username="admin", password="admin123"):
        return client.post("/api/v1/auth/login", json={
            "username": username,
            "password": password,
        })

    def test_get_quality_stats(self):
        """管理员查询质量统计"""
        client = self.app.test_client()
        self._login(client)

        resp = client.get("/api/v1/monitoring/quality-stats?start_date=2025-04-01&end_date=2025-05-01")
        data = resp.get_json()
        assert data["code"] == 200
        assert "summary" in data["data"]
        assert "total_answers" in data["data"]["summary"]
        assert "avg_score" in data["data"]["summary"]
        assert "level_distribution" in data["data"]["summary"]

    def test_quality_stats_with_kb_filter(self):
        """按知识库筛选质量统计"""
        client = self.app.test_client()
        self._login(client)

        resp = client.get(
            "/api/v1/monitoring/quality-stats?start_date=2025-04-01&end_date=2025-05-01&kb_id=kb_001"
        )
        data = resp.get_json()
        assert data["code"] == 200

    def test_quality_stats_with_level_filter(self):
        """按质量等级筛选"""
        client = self.app.test_client()
        self._login(client)

        for level in ["A", "B", "C", "D", "E"]:
            resp = client.get(
                f"/api/v1/monitoring/quality-stats?start_date=2025-04-01&end_date=2025-05-01&level={level}"
            )
            data = resp.get_json()
            assert data["code"] == 200

    def test_quality_stats_requires_admin(self):
        """非管理员无法访问质量统计"""
        client = self.app.test_client()

        resp = client.get("/api/v1/monitoring/quality-stats?start_date=2025-04-01&end_date=2025-05-01")
        data = resp.get_json()
        assert data["code"] in (401, 403)

    def test_quality_stats_response_structure(self):
        """响应结构包含必要字段"""
        client = self.app.test_client()
        self._login(client)

        resp = client.get("/api/v1/monitoring/quality-stats?start_date=2025-04-01&end_date=2025-05-01")
        data = resp.get_json()
        assert data["code"] == 200
        summary = data["data"]["summary"]
        assert "total_answers" in summary
        assert "avg_score" in summary
        assert "level_distribution" in summary
        assert "positive_rate" in summary
        assert "hallucination_rate" in summary
        assert "trend" in data["data"]
        assert "dimension_scores" in data["data"]

    def test_quality_stats_missing_date_params(self):
        """缺少日期参数返回400"""
        client = self.app.test_client()
        self._login(client)

        resp = client.get("/api/v1/monitoring/quality-stats")
        data = resp.get_json()
        assert data["code"] in (400, 422)


class TestQualityReviewAPI:
    """人工审核API测试"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        with self.app.app_context():
            _db.create_all()
            self._ensure_super_admin()
            yield
            _db.session.remove()
            _db.drop_all()

    @staticmethod
    def _ensure_super_admin():
        import bcrypt
        from app.models.user import User

        admin = User.query.filter_by(role="super_admin").first()
        if admin is None:
            password_hash = bcrypt.hashpw("admin123".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
            admin = User(
                username="admin",
                email="admin@system.local",
                password_hash=password_hash,
                role="super_admin",
                is_active=True,
            )
            _db.session.add(admin)
            _db.session.commit()

    def _login(self, client, username="admin", password="admin123"):
        return client.post("/api/v1/auth/login", json={
            "username": username,
            "password": password,
        })

    def test_get_pending_reviews(self):
        """获取待审核列表"""
        client = self.app.test_client()
        self._login(client)

        resp = client.get("/api/v1/quality/review/pending")
        data = resp.get_json()
        assert data["code"] == 200
        assert "items" in data["data"] or "reviews" in data["data"]

    def test_get_pending_reviews_pagination(self):
        """待审核列表分页"""
        client = self.app.test_client()
        self._login(client)

        resp = client.get("/api/v1/quality/review/pending?page=1&per_page=10")
        data = resp.get_json()
        assert data["code"] == 200

    def test_get_pending_reviews_priority_filter(self):
        """按优先级筛选待审核列表"""
        client = self.app.test_client()
        self._login(client)

        for priority in ["high", "medium", "low"]:
            resp = client.get(f"/api/v1/quality/review/pending?priority={priority}")
            data = resp.get_json()
            assert data["code"] == 200

    def test_submit_review(self):
        """提交审核评分"""
        client = self.app.test_client()
        self._login(client)

        from app.models.chat import ChatSession, ChatMessage
        from app.models.quality_evaluation import QualityEvaluation

        session = ChatSession(user_id="test_user_id")
        _db.session.add(session)
        _db.session.flush()

        message = ChatMessage(session_id=session.id, role="assistant", content="测试回答")
        _db.session.add(message)
        _db.session.flush()

        evaluation = QualityEvaluation(
            message_id=message.id,
            session_id=session.id,
            overall_score=75.0,
            quality_level="B",
        )
        _db.session.add(evaluation)
        _db.session.commit()

        resp = client.post("/api/v1/quality/review/submit", json={
            "evaluation_id": evaluation.id,
            "accuracy_score": 4,
            "relevance_score": 5,
            "completeness_score": 3,
            "clarity_score": 4,
            "safety_score": 5,
            "review_notes": "回答基本准确但遗漏了关键条款",
            "issue_type": "incomplete",
            "root_cause": "retrieval",
        })
        data = resp.get_json()
        assert data["code"] == 200

    def test_submit_review_score_range_validation(self):
        """审核评分范围1-5校验"""
        client = self.app.test_client()
        self._login(client)

        resp = client.post("/api/v1/quality/review/submit", json={
            "evaluation_id": "test_id",
            "accuracy_score": 6,
            "relevance_score": 5,
            "completeness_score": 3,
            "clarity_score": 4,
            "safety_score": 5,
        })
        data = resp.get_json()
        assert data["code"] in (400, 422)

    def test_submit_review_issue_type_validation(self):
        """issue_type预定义值校验"""
        client = self.app.test_client()
        self._login(client)

        resp = client.post("/api/v1/quality/review/submit", json={
            "evaluation_id": "test_id",
            "accuracy_score": 3,
            "relevance_score": 3,
            "completeness_score": 3,
            "clarity_score": 3,
            "safety_score": 3,
            "issue_type": "invalid_type",
        })
        data = resp.get_json()
        assert data["code"] in (400, 422)

    def test_review_requires_admin(self):
        """审核接口需要管理员权限"""
        client = self.app.test_client()

        resp = client.get("/api/v1/quality/review/pending")
        data = resp.get_json()
        assert data["code"] in (401, 403)

    def test_get_consistency_report(self):
        """获取审核一致性报告"""
        client = self.app.test_client()
        self._login(client)

        resp = client.get("/api/v1/quality/review/consistency")
        data = resp.get_json()
        assert data["code"] == 200
        assert "kappa" in data["data"] or "cohen_kappa" in data["data"]
