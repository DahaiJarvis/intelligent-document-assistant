"""
质量评估数据库模型测试 - TDD驱动

覆盖范围：
1. QualityEvaluation模型CRUD
2. QualityReview模型CRUD
3. QualityDailyStats模型CRUD
4. ChatMessage扩展字段（feedback_reason/feedback_detail/conversation_rating/quality_score/quality_level/quality_details）
5. 模型间关联关系
6. 字段约束与默认值
"""

import pytest
from app import create_app
from app.extensions import db as _db


class TestQualityEvaluationModel:
    """QualityEvaluation模型测试"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        with self.app.app_context():
            _db.create_all()
            yield
            _db.session.remove()
            _db.drop_all()

    def _create_session_and_message(self):
        """创建测试用的session和message"""
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id", title="测试会话")
        _db.session.add(session)
        _db.session.flush()

        message = ChatMessage(
            session_id=session.id, role="assistant", content="测试回答内容"
        )
        _db.session.add(message)
        _db.session.commit()
        return session, message

    def test_create_quality_evaluation(self):
        """创建质量评估记录"""
        from app.models.quality_evaluation import QualityEvaluation

        session, message = self._create_session_and_message()

        evaluation = QualityEvaluation(
            message_id=message.id,
            session_id=session.id,
            overall_score=78.5,
            quality_level="B",
            accuracy_score=80,
            relevance_score=85,
            completeness_score=70,
            clarity_score=75,
            safety_score=100,
            eval_method="auto",
        )
        _db.session.add(evaluation)
        _db.session.commit()

        saved = QualityEvaluation.query.filter_by(message_id=message.id).first()
        assert saved is not None
        assert saved.overall_score == 78.5
        assert saved.quality_level == "B"

    def test_quality_evaluation_default_values(self):
        """默认值正确"""
        from app.models.quality_evaluation import QualityEvaluation

        session, message = self._create_session_and_message()

        evaluation = QualityEvaluation(
            message_id=message.id,
            session_id=session.id,
            overall_score=75.0,
            quality_level="B",
        )
        _db.session.add(evaluation)
        _db.session.commit()

        saved = QualityEvaluation.query.filter_by(message_id=message.id).first()
        assert saved.accuracy_score == 0
        assert saved.eval_method == "auto"
        assert saved.keyword_check_passed is True
        assert saved.sensitive_check_passed is True
        assert saved.action_taken == "normal"
        assert saved.keyword_flags == "[]"
        assert saved.sensitive_categories == "[]"

    def test_quality_evaluation_id_auto_generated(self):
        """ID自动生成UUID"""
        from app.models.quality_evaluation import QualityEvaluation

        session, message = self._create_session_and_message()

        evaluation = QualityEvaluation(
            message_id=message.id,
            session_id=session.id,
            overall_score=75.0,
            quality_level="B",
        )
        _db.session.add(evaluation)
        _db.session.commit()

        assert evaluation.id is not None
        assert len(evaluation.id) == 36

    def test_quality_evaluation_created_at_auto_set(self):
        """created_at自动设置"""
        from app.models.quality_evaluation import QualityEvaluation

        session, message = self._create_session_and_message()

        evaluation = QualityEvaluation(
            message_id=message.id,
            session_id=session.id,
            overall_score=75.0,
            quality_level="B",
        )
        _db.session.add(evaluation)
        _db.session.commit()

        assert evaluation.created_at is not None

    def test_quality_evaluation_eval_methods(self):
        """评估方法字段支持auto/llm_judge/manual/user_feedback"""
        from app.models.quality_evaluation import QualityEvaluation

        session, message = self._create_session_and_message()

        for method in ["auto", "llm_judge", "manual", "user_feedback"]:
            evaluation = QualityEvaluation(
                message_id=message.id,
                session_id=session.id,
                overall_score=75.0,
                quality_level="B",
                eval_method=method,
            )
            _db.session.add(evaluation)
            _db.session.commit()

            saved = QualityEvaluation.query.filter_by(id=evaluation.id).first()
            assert saved.eval_method == method

    def test_quality_evaluation_action_taken_values(self):
        """action_taken字段支持normal/flagged/degraded/blocked"""
        from app.models.quality_evaluation import QualityEvaluation

        session, message = self._create_session_and_message()

        for action in ["normal", "flagged", "degraded", "blocked", "rollback"]:
            evaluation = QualityEvaluation(
                message_id=message.id,
                session_id=session.id,
                overall_score=75.0,
                quality_level="B",
                action_taken=action,
            )
            _db.session.add(evaluation)
            _db.session.commit()

            saved = QualityEvaluation.query.filter_by(id=evaluation.id).first()
            assert saved.action_taken == action

    def test_quality_evaluation_quality_levels(self):
        """quality_level字段支持A/B/C/D/E"""
        from app.models.quality_evaluation import QualityEvaluation

        session, message = self._create_session_and_message()

        for level in ["A", "B", "C", "D", "E"]:
            evaluation = QualityEvaluation(
                message_id=message.id,
                session_id=session.id,
                overall_score=75.0,
                quality_level=level,
            )
            _db.session.add(evaluation)
            _db.session.commit()

            saved = QualityEvaluation.query.filter_by(id=evaluation.id).first()
            assert saved.quality_level == level

    def test_quality_evaluation_sub_metrics(self):
        """子指标字段正确存储"""
        from app.models.quality_evaluation import QualityEvaluation

        session, message = self._create_session_and_message()

        evaluation = QualityEvaluation(
            message_id=message.id,
            session_id=session.id,
            overall_score=78.5,
            quality_level="B",
            faithfulness=0.85,
            hallucination_rate=0.05,
            answer_relevance=0.82,
            intent_match=True,
            information_coverage=0.70,
            answer_completeness=0.75,
        )
        _db.session.add(evaluation)
        _db.session.commit()

        saved = QualityEvaluation.query.filter_by(message_id=message.id).first()
        assert saved.faithfulness == 0.85
        assert saved.hallucination_rate == 0.05
        assert saved.intent_match is True

    def test_quality_evaluation_pipeline_results(self):
        """Pipeline各步骤结果正确存储"""
        from app.models.quality_evaluation import QualityEvaluation

        session, message = self._create_session_and_message()

        evaluation = QualityEvaluation(
            message_id=message.id,
            session_id=session.id,
            overall_score=78.5,
            quality_level="B",
            keyword_check_passed=True,
            keyword_flags='["refusal"]',
            sensitive_check_passed=True,
            sensitive_categories='[]',
            semantic_similarity_aq=0.75,
            semantic_similarity_ac=0.65,
            semantic_similarity_cq=0.55,
        )
        _db.session.add(evaluation)
        _db.session.commit()

        saved = QualityEvaluation.query.filter_by(message_id=message.id).first()
        assert saved.semantic_similarity_aq == 0.75
        assert saved.semantic_similarity_ac == 0.65
        assert saved.semantic_similarity_cq == 0.55


class TestQualityReviewModel:
    """QualityReview模型测试"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        with self.app.app_context():
            _db.create_all()
            yield
            _db.session.remove()
            _db.drop_all()

    def _create_evaluation(self):
        """创建测试用的evaluation"""
        from app.models.chat import ChatSession, ChatMessage
        from app.models.quality_evaluation import QualityEvaluation

        session = ChatSession(user_id="test_user_id", title="测试会话")
        _db.session.add(session)
        _db.session.flush()

        message = ChatMessage(
            session_id=session.id, role="assistant", content="测试回答"
        )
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
        return evaluation, message

    def test_create_quality_review(self):
        """创建人工审核记录"""
        from app.models.quality_evaluation import QualityReview

        evaluation, message = self._create_evaluation()

        review = QualityReview(
            evaluation_id=evaluation.id,
            message_id=message.id,
            reviewer_id="reviewer_001",
            accuracy_score=4,
            relevance_score=5,
            completeness_score=3,
            clarity_score=4,
            safety_score=5,
            overall_score=80.0,
            quality_level="B",
        )
        _db.session.add(review)
        _db.session.commit()

        saved = QualityReview.query.filter_by(evaluation_id=evaluation.id).first()
        assert saved is not None
        assert saved.accuracy_score == 4
        assert saved.reviewer_id == "reviewer_001"

    def test_quality_review_score_range_1_to_5(self):
        """评分范围为1-5"""
        from app.models.quality_evaluation import QualityReview

        evaluation, message = self._create_evaluation()

        review = QualityReview(
            evaluation_id=evaluation.id,
            message_id=message.id,
            reviewer_id="reviewer_001",
            accuracy_score=1,
            relevance_score=5,
            completeness_score=3,
            clarity_score=2,
            safety_score=4,
            overall_score=60.0,
            quality_level="C",
        )
        _db.session.add(review)
        _db.session.commit()

        saved = QualityReview.query.filter_by(id=review.id).first()
        assert 1 <= saved.accuracy_score <= 5
        assert 1 <= saved.relevance_score <= 5

    def test_quality_review_issue_types(self):
        """issue_type支持预定义类型"""
        from app.models.quality_evaluation import QualityReview

        evaluation, message = self._create_evaluation()

        for issue_type in ["hallucination", "irrelevant", "incomplete", "unclear", "unsafe", "other"]:
            review = QualityReview(
                evaluation_id=evaluation.id,
                message_id=message.id,
                reviewer_id="reviewer_001",
                accuracy_score=3,
                relevance_score=3,
                completeness_score=3,
                clarity_score=3,
                safety_score=3,
                overall_score=60.0,
                quality_level="C",
                issue_type=issue_type,
            )
            _db.session.add(review)
            _db.session.commit()

            saved = QualityReview.query.filter_by(id=review.id).first()
            assert saved.issue_type == issue_type

    def test_quality_review_root_cause_values(self):
        """root_cause支持预定义值"""
        from app.models.quality_evaluation import QualityReview

        evaluation, message = self._create_evaluation()

        for root_cause in ["retrieval", "generation", "safety", "routing", "other"]:
            review = QualityReview(
                evaluation_id=evaluation.id,
                message_id=message.id,
                reviewer_id="reviewer_001",
                accuracy_score=3,
                relevance_score=3,
                completeness_score=3,
                clarity_score=3,
                safety_score=3,
                overall_score=60.0,
                quality_level="C",
                root_cause=root_cause,
            )
            _db.session.add(review)
            _db.session.commit()

            saved = QualityReview.query.filter_by(id=review.id).first()
            assert saved.root_cause == root_cause

    def test_quality_review_default_values(self):
        """默认值正确"""
        from app.models.quality_evaluation import QualityReview

        evaluation, message = self._create_evaluation()

        review = QualityReview(
            evaluation_id=evaluation.id,
            message_id=message.id,
            reviewer_id="reviewer_001",
            accuracy_score=3,
            relevance_score=3,
            completeness_score=3,
            clarity_score=3,
            safety_score=3,
            overall_score=60.0,
            quality_level="C",
        )
        _db.session.add(review)
        _db.session.commit()

        saved = QualityReview.query.filter_by(id=review.id).first()
        assert saved.review_round == 1
        assert saved.is_calibration is False
        assert saved.disagreement_with_auto == 0

    def test_quality_review_calibration_flag(self):
        """校准审核标记"""
        from app.models.quality_evaluation import QualityReview

        evaluation, message = self._create_evaluation()

        review = QualityReview(
            evaluation_id=evaluation.id,
            message_id=message.id,
            reviewer_id="reviewer_001",
            accuracy_score=3,
            relevance_score=3,
            completeness_score=3,
            clarity_score=3,
            safety_score=3,
            overall_score=60.0,
            quality_level="C",
            is_calibration=True,
            disagreement_with_auto=15.0,
        )
        _db.session.add(review)
        _db.session.commit()

        saved = QualityReview.query.filter_by(id=review.id).first()
        assert saved.is_calibration is True
        assert saved.disagreement_with_auto == 15.0


class TestQualityDailyStatsModel:
    """QualityDailyStats模型测试"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        with self.app.app_context():
            _db.create_all()
            yield
            _db.session.remove()
            _db.drop_all()

    def test_create_daily_stats(self):
        """创建每日统计记录"""
        from datetime import date
        from app.models.quality_evaluation import QualityDailyStats

        stats = QualityDailyStats(
            stat_date=date(2025, 5, 1),
            total_answers=100,
            auto_evaluated=100,
            level_a_count=25,
            level_b_count=45,
            level_c_count=20,
            level_d_count=8,
            level_e_count=2,
            avg_overall_score=78.5,
        )
        _db.session.add(stats)
        _db.session.commit()

        saved = QualityDailyStats.query.filter_by(stat_date=date(2025, 5, 1)).first()
        assert saved is not None
        assert saved.total_answers == 100
        assert saved.avg_overall_score == 78.5

    def test_daily_stats_default_values(self):
        """默认值正确"""
        from datetime import date
        from app.models.quality_evaluation import QualityDailyStats

        stats = QualityDailyStats(stat_date=date(2025, 5, 1))
        _db.session.add(stats)
        _db.session.commit()

        saved = QualityDailyStats.query.filter_by(stat_date=date(2025, 5, 1)).first()
        assert saved.total_answers == 0
        assert saved.auto_evaluated == 0
        assert saved.llm_judged == 0
        assert saved.manual_reviewed == 0
        assert saved.level_a_count == 0
        assert saved.avg_overall_score == 0
        assert saved.total_positive == 0
        assert saved.total_negative == 0
        assert saved.positive_rate == 0
        assert saved.blocked_count == 0
        assert saved.feedback_reason_distribution == "{}"

    def test_daily_stats_unique_date(self):
        """stat_date唯一约束"""
        from datetime import date
        from app.models.quality_evaluation import QualityDailyStats

        stats1 = QualityDailyStats(stat_date=date(2025, 5, 1), total_answers=50)
        _db.session.add(stats1)
        _db.session.commit()

        stats2 = QualityDailyStats(stat_date=date(2025, 5, 1), total_answers=100)
        _db.session.add(stats2)
        with pytest.raises(Exception):
            _db.session.commit()

    def test_daily_stats_feedback_fields(self):
        """用户反馈字段使用positive/negative命名"""
        from datetime import date
        from app.models.quality_evaluation import QualityDailyStats

        stats = QualityDailyStats(
            stat_date=date(2025, 5, 1),
            total_positive=80,
            total_negative=20,
            positive_rate=80.0,
        )
        _db.session.add(stats)
        _db.session.commit()

        saved = QualityDailyStats.query.filter_by(stat_date=date(2025, 5, 1)).first()
        assert saved.total_positive == 80
        assert saved.total_negative == 20
        assert saved.positive_rate == 80.0

    def test_daily_stats_dimension_averages(self):
        """五维度均值字段"""
        from datetime import date
        from app.models.quality_evaluation import QualityDailyStats

        stats = QualityDailyStats(
            stat_date=date(2025, 5, 1),
            avg_accuracy=75.2,
            avg_relevance=82.1,
            avg_completeness=70.5,
            avg_clarity=85.3,
            avg_safety=98.1,
        )
        _db.session.add(stats)
        _db.session.commit()

        saved = QualityDailyStats.query.filter_by(stat_date=date(2025, 5, 1)).first()
        assert saved.avg_accuracy == 75.2
        assert saved.avg_relevance == 82.1


class TestChatMessageExtendedFields:
    """ChatMessage扩展字段测试"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        with self.app.app_context():
            _db.create_all()
            yield
            _db.session.remove()
            _db.drop_all()

    def test_feedback_reason_field(self):
        """feedback_reason字段"""
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id")
        _db.session.add(session)
        _db.session.flush()

        message = ChatMessage(
            session_id=session.id,
            role="assistant",
            content="测试回答",
            feedback="negative",
            feedback_reason="factual_error",
        )
        _db.session.add(message)
        _db.session.commit()

        saved = ChatMessage.query.filter_by(id=message.id).first()
        assert saved.feedback_reason == "factual_error"

    def test_feedback_detail_field(self):
        """feedback_detail字段"""
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id")
        _db.session.add(session)
        _db.session.flush()

        message = ChatMessage(
            session_id=session.id,
            role="assistant",
            content="测试回答",
            feedback="negative",
            feedback_detail="回答中存在事实错误",
        )
        _db.session.add(message)
        _db.session.commit()

        saved = ChatMessage.query.filter_by(id=message.id).first()
        assert saved.feedback_detail == "回答中存在事实错误"

    def test_conversation_rating_field(self):
        """conversation_rating字段"""
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id")
        _db.session.add(session)
        _db.session.flush()

        message = ChatMessage(
            session_id=session.id,
            role="assistant",
            content="测试回答",
            conversation_rating=4,
        )
        _db.session.add(message)
        _db.session.commit()

        saved = ChatMessage.query.filter_by(id=message.id).first()
        assert saved.conversation_rating == 4

    def test_quality_score_field(self):
        """quality_score字段"""
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id")
        _db.session.add(session)
        _db.session.flush()

        message = ChatMessage(
            session_id=session.id,
            role="assistant",
            content="测试回答",
            quality_score=78.5,
        )
        _db.session.add(message)
        _db.session.commit()

        saved = ChatMessage.query.filter_by(id=message.id).first()
        assert saved.quality_score == 78.5

    def test_quality_level_field(self):
        """quality_level字段"""
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id")
        _db.session.add(session)
        _db.session.flush()

        message = ChatMessage(
            session_id=session.id,
            role="assistant",
            content="测试回答",
            quality_level="B",
        )
        _db.session.add(message)
        _db.session.commit()

        saved = ChatMessage.query.filter_by(id=message.id).first()
        assert saved.quality_level == "B"

    def test_quality_details_field(self):
        """quality_details字段（JSON格式）"""
        import json
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id")
        _db.session.add(session)
        _db.session.flush()

        details = {
            "accuracy": 80,
            "relevance": 85,
            "completeness": 70,
            "clarity": 75,
            "safety": 100,
        }
        message = ChatMessage(
            session_id=session.id,
            role="assistant",
            content="测试回答",
            quality_details=json.dumps(details),
        )
        _db.session.add(message)
        _db.session.commit()

        saved = ChatMessage.query.filter_by(id=message.id).first()
        assert json.loads(saved.quality_details) == details

    def test_feedback_values_positive_negative(self):
        """feedback字段值为positive/negative"""
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id")
        _db.session.add(session)
        _db.session.flush()

        for feedback_val in ["positive", "negative"]:
            message = ChatMessage(
                session_id=session.id,
                role="assistant",
                content="测试回答",
                feedback=feedback_val,
            )
            _db.session.add(message)
            _db.session.commit()

            saved = ChatMessage.query.filter_by(id=message.id).first()
            assert saved.feedback == feedback_val
