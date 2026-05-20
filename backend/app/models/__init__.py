"""
数据模型模块

本模块定义了系统的所有数据库模型，使用SQLAlchemy ORM。

模型清单：
- User: 用户模型，支持RBAC权限控制（super_admin/admin/user）
- KnowledgeBase: 知识库模型，管理文档集合和检索配置
- Document: 文档模型，跟踪文档处理状态
- Tag: 标签模型，文档分类标签
- ChatSession: 对话会话模型，管理多轮对话
- ChatMessage: 对话消息模型，记录每轮对话详情
- TokenUsage: Token用量模型，记录LLM调用消耗
- AuditLog: 审计日志模型，记录系统操作
- ChunkRegistry: 分块注册表，记录文档分块的索引状态
- Department: 部门模型，组织架构
- KBPermission: 知识库权限模型，细粒度权限控制
- Workflow: 工作流模型
- DocumentPermission: 文档权限模型，内容级权限控制
"""

from app.models.user import User
from app.models.knowledge_base import KnowledgeBase
from app.models.document import Document, Tag, document_tags
from app.models.chat import ChatSession, ChatMessage, TokenUsage
from app.models.audit_log import AuditLog
from app.models.chunk_registry import ChunkRegistry
from app.models.department import Department, department_members
from app.models.kb_permission import KBPermission
from app.models.workflow import Workflow, WorkflowExecution
from app.models.document_permission import DocumentPermission, PermissionChangeLog
from app.models.accuracy_record import AccuracyRecord, AccuracyDailyStats

__all__ = [
    "User",
    "KnowledgeBase",
    "Document",
    "Tag",
    "document_tags",
    "ChatSession",
    "ChatMessage",
    "TokenUsage",
    "AuditLog",
    "ChunkRegistry",
    "Department",
    "department_members",
    "KBPermission",
    "Workflow",
    "WorkflowExecution",
    "DocumentPermission",
    "PermissionChangeLog",
    "AccuracyRecord",
    "AccuracyDailyStats",
]
