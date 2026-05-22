"""
准确性追踪器 - 声明级验证结果的持久化存储与聚合统计

功能：
1. 存储每次答案验证的声明级结果到数据库
2. 按时间维度聚合准确性指标（日/周/月）
3. 追踪幻觉热力分布（哪些类型的声明容易产生幻觉）
4. 提供可视化数据接口

闭环设计：
    验证结果 → 追踪存储 → 趋势分析 → 告警触发 → 策略调整
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class AccuracyTracker:
    """
    准确性追踪器 - 持久化验证结果并提供聚合统计

    使用方式：
        tracker = AccuracyTracker()
        tracker.record_verification(
            message_id="msg_123",
            session_id="sess_456",
            query="什么是机器学习",
            answer="机器学习是AI的分支",
            verification_result={...},
        )
        stats = tracker.get_accuracy_trend(days=7)
    """

    def record_verification(
        self,
        message_id: str,
        session_id: str,
        query: str,
        answer: str,
        verification_result: Dict[str, Any],
        kb_id: str = "",
    ) -> Optional[str]:
        """
        记录一次答案验证结果

        Returns:
            记录ID
        """
        try:
            from app.extensions import db
            from app.models.accuracy_record import AccuracyRecord

            record = AccuracyRecord(
                message_id=message_id,
                session_id=session_id,
                kb_id=kb_id,
                user_query=query[:500],
                answer=answer[:2000],
                faithfulness=verification_result.get("faithfulness", 0.0),
                hallucination_rate=verification_result.get("hallucination_rate", 0.0),
                total_claims=verification_result.get("total_claims", 0),
                supported_count=verification_result.get("supported_count", 0),
                unsupported_count=verification_result.get("unsupported_count", 0),
                uncertain_count=verification_result.get("uncertain_count", 0),
                action=verification_result.get("action", ""),
                claims_detail=json.dumps(
                    verification_result.get("claims", []),
                    ensure_ascii=False,
                ),
                unsupported_claims=json.dumps(
                    verification_result.get("unsupported_claims", []),
                    ensure_ascii=False,
                ),
            )

            db.session.add(record)
            db.session.commit()

            self._update_daily_stats(record)

            logger.info(
                "记录验证结果: message_id=%s, faithfulness=%.3f, hallucination_rate=%.3f, action=%s",
                message_id,
                verification_result.get("faithfulness", 0.0),
                verification_result.get("hallucination_rate", 0.0),
                verification_result.get("action", ""),
            )

            return record.id

        except Exception as e:
            logger.error("记录验证结果失败: %s", str(e))
            try:
                from app.extensions import db
                db.session.rollback()
            except Exception:
                pass
            return None

    def _update_daily_stats(self, record) -> None:
        """更新每日统计"""
        try:
            from app.extensions import db
            from app.models.accuracy_record import AccuracyDailyStats

            today = datetime.now(timezone.utc).date()

            stats = AccuracyDailyStats.query.filter_by(stat_date=today).first()
            if stats is None:
                stats = AccuracyDailyStats(stat_date=today)
                db.session.add(stats)

            stats.total_verified += 1
            stats.total_claims += record.total_claims
            stats.total_supported += record.supported_count
            stats.total_unsupported += record.unsupported_count

            if record.faithfulness >= 0.8:
                stats.high_faithfulness_count += 1
            elif record.faithfulness >= 0.5:
                stats.medium_faithfulness_count += 1
            else:
                stats.low_faithfulness_count += 1

            if record.hallucination_rate >= 0.5:
                stats.high_hallucination_count += 1

            if record.action == "regenerate":
                stats.regenerate_count += 1
            elif record.action == "block_and_alert":
                stats.blocked_count += 1
            elif record.action == "flag_for_review":
                stats.flagged_count += 1

            stats.avg_faithfulness = (
                (stats.avg_faithfulness * (stats.total_verified - 1) + record.faithfulness)
                / stats.total_verified
            )
            stats.avg_hallucination_rate = (
                (stats.avg_hallucination_rate * (stats.total_verified - 1) + record.hallucination_rate)
                / stats.total_verified
            )

            if record.unsupported_claims:
                try:
                    unsupported = json.loads(record.unsupported_claims) if isinstance(record.unsupported_claims, str) else record.unsupported_claims
                    hallucination_patterns = stats.get_hallucination_patterns()
                    for claim in unsupported:
                        text = claim.get("text", "")
                        if text:
                            key = text[:50]
                            hallucination_patterns[key] = hallucination_patterns.get(key, 0) + 1
                    stats.set_hallucination_patterns(hallucination_patterns)
                except Exception:
                    pass

            db.session.commit()

        except Exception as e:
            logger.error("更新每日统计失败: %s", str(e))

    def get_accuracy_trend(self, days: int = 7, kb_id: str = "") -> Dict[str, Any]:
        """
        获取准确性趋势数据

        Args:
            days: 查询天数
            kb_id: 按知识库筛选（可选）

        Returns:
            趋势数据，包含每日faithfulness/hallucination_rate和总体统计
        """
        try:
            from app.models.accuracy_record import AccuracyDailyStats

            end_date = datetime.now(timezone.utc).date()
            start_date = end_date - timedelta(days=days - 1)

            query = AccuracyDailyStats.query.filter(
                AccuracyDailyStats.stat_date >= start_date,
                AccuracyDailyStats.stat_date <= end_date,
            )
            if kb_id:
                query = query.filter(AccuracyDailyStats.kb_id == kb_id)

            daily_stats = query.order_by(AccuracyDailyStats.stat_date).all()

            trend = []
            total_verified = 0
            total_faithfulness = 0.0
            total_hallucination = 0.0
            total_regenerate = 0
            total_blocked = 0
            total_flagged = 0

            for stat in daily_stats:
                trend.append({
                    "date": stat.stat_date.isoformat(),
                    "avg_faithfulness": round(stat.avg_faithfulness, 4),
                    "avg_hallucination_rate": round(stat.avg_hallucination_rate, 4),
                    "total_verified": stat.total_verified,
                    "high_faithfulness_count": stat.high_faithfulness_count,
                    "medium_faithfulness_count": stat.medium_faithfulness_count,
                    "low_faithfulness_count": stat.low_faithfulness_count,
                    "high_hallucination_count": stat.high_hallucination_count,
                    "regenerate_count": stat.regenerate_count,
                    "blocked_count": stat.blocked_count,
                    "flagged_count": stat.flagged_count,
                })
                total_verified += stat.total_verified
                total_faithfulness += stat.avg_faithfulness * stat.total_verified
                total_hallucination += stat.avg_hallucination_rate * stat.total_verified
                total_regenerate += stat.regenerate_count
                total_blocked += stat.blocked_count
                total_flagged += stat.flagged_count

            return {
                "period": {"start": start_date.isoformat(), "end": end_date.isoformat(), "days": days},
                "summary": {
                    "total_verified": total_verified,
                    "avg_faithfulness": round(total_faithfulness / total_verified, 4) if total_verified > 0 else 0.0,
                    "avg_hallucination_rate": round(total_hallucination / total_verified, 4) if total_verified > 0 else 0.0,
                    "total_regenerate": total_regenerate,
                    "total_blocked": total_blocked,
                    "total_flagged": total_flagged,
                },
                "trend": trend,
            }

        except Exception as e:
            logger.error("获取准确性趋势失败: %s", str(e))
            return {"period": {}, "summary": {}, "trend": []}

    def get_claim_details(
        self,
        message_id: str = "",
        session_id: str = "",
        action: str = "",
        min_hallucination: float = 0.0,
        page: int = 1,
        per_page: int = 20,
    ) -> Dict[str, Any]:
        """
        获取声明级验证详情

        支持按消息/会话/动作/幻觉率筛选
        """
        try:
            from app.models.accuracy_record import AccuracyRecord
            from app.extensions import db

            query = AccuracyRecord.query

            if message_id:
                query = query.filter(AccuracyRecord.message_id == message_id)
            if session_id:
                query = query.filter(AccuracyRecord.session_id == session_id)
            if action:
                query = query.filter(AccuracyRecord.action == action)
            if min_hallucination > 0:
                query = query.filter(AccuracyRecord.hallucination_rate >= min_hallucination)

            total = query.count()
            records = query.order_by(
                AccuracyRecord.created_at.desc()
            ).offset((page - 1) * per_page).limit(per_page).all()

            items = []
            for record in records:
                items.append({
                    "id": record.id,
                    "message_id": record.message_id,
                    "session_id": record.session_id,
                    "kb_id": record.kb_id,
                    "query": record.user_query,
                    "answer": record.answer[:200],
                    "faithfulness": record.faithfulness,
                    "hallucination_rate": record.hallucination_rate,
                    "total_claims": record.total_claims,
                    "supported_count": record.supported_count,
                    "unsupported_count": record.unsupported_count,
                    "action": record.action,
                    "claims": json.loads(record.claims_detail) if record.claims_detail else [],
                    "unsupported_claims": json.loads(record.unsupported_claims) if record.unsupported_claims else [],
                    "created_at": record.created_at.isoformat() if record.created_at else None,
                })

            return {
                "items": items,
                "total": total,
                "page": page,
                "per_page": per_page,
            }

        except Exception as e:
            logger.error("获取声明详情失败: %s", str(e))
            return {"items": [], "total": 0, "page": page, "per_page": per_page}

    def get_hallucination_hotspots(self, days: int = 30) -> Dict[str, Any]:
        """
        获取幻觉热力分布 - 识别高频幻觉模式

        分析哪些类型的声明最容易出现幻觉，帮助优化Prompt和检索策略
        """
        try:
            from app.models.accuracy_record import AccuracyDailyStats

            end_date = datetime.now(timezone.utc).date()
            start_date = end_date - timedelta(days=days - 1)

            stats_list = AccuracyDailyStats.query.filter(
                AccuracyDailyStats.stat_date >= start_date,
                AccuracyDailyStats.stat_date <= end_date,
            ).all()

            merged_patterns = {}
            for stat in stats_list:
                patterns = stat.get_hallucination_patterns()
                for key, count in patterns.items():
                    merged_patterns[key] = merged_patterns.get(key, 0) + count

            sorted_patterns = sorted(
                merged_patterns.items(), key=lambda x: x[1], reverse=True
            )[:20]

            return {
                "period_days": days,
                "hotspots": [
                    {"claim_prefix": k, "frequency": v} for k, v in sorted_patterns
                ],
                "total_patterns": len(merged_patterns),
            }

        except Exception as e:
            logger.error("获取幻觉热力分布失败: %s", str(e))
            return {"period_days": days, "hotspots": [], "total_patterns": 0}

    def get_accuracy_summary(self) -> Dict[str, Any]:
        """获取准确性概览 - 用于仪表盘顶部卡片"""
        try:
            from app.models.accuracy_record import AccuracyDailyStats
            from sqlalchemy import func

            today = datetime.now(timezone.utc).date()
            yesterday = today - timedelta(days=1)
            seven_days_ago = today - timedelta(days=6)

            today_stats = AccuracyDailyStats.query.filter_by(stat_date=today).first()
            yesterday_stats = AccuracyDailyStats.query.filter_by(stat_date=yesterday).first()

            week_stats = AccuracyDailyStats.query.filter(
                AccuracyDailyStats.stat_date >= seven_days_ago,
                AccuracyDailyStats.stat_date <= today,
            ).all()

            today_faithfulness = today_stats.avg_faithfulness if today_stats else 0.0
            yesterday_faithfulness = yesterday_stats.avg_faithfulness if yesterday_stats else 0.0
            faithfulness_change = today_faithfulness - yesterday_faithfulness

            week_total = sum(s.total_verified for s in week_stats)
            week_hallucination = sum(
                s.avg_hallucination_rate * s.total_verified for s in week_stats
            )
            week_avg_hallucination = week_hallucination / week_total if week_total > 0 else 0.0

            week_regenerate = sum(s.regenerate_count for s in week_stats)
            week_blocked = sum(s.blocked_count for s in week_stats)

            return {
                "today": {
                    "faithfulness": round(today_faithfulness, 4),
                    "verified_count": today_stats.total_verified if today_stats else 0,
                    "hallucination_rate": round(today_stats.avg_hallucination_rate, 4) if today_stats else 0.0,
                },
                "faithfulness_change": round(faithfulness_change, 4),
                "week": {
                    "avg_faithfulness": round(
                        sum(s.avg_faithfulness * s.total_verified for s in week_stats) / week_total, 4
                    ) if week_total > 0 else 0.0,
                    "avg_hallucination_rate": round(week_avg_hallucination, 4),
                    "total_verified": week_total,
                    "regenerate_count": week_regenerate,
                    "blocked_count": week_blocked,
                },
            }

        except Exception as e:
            logger.error("获取准确性概览失败: %s", str(e))
            return {"today": {}, "faithfulness_change": 0.0, "week": {}}
