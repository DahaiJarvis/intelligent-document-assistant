"""
权限服务模块

本模块管理知识库的多级权限控制，实现细粒度的访问控制。

权限层级：
1. 公司级知识库 (company): 组织内所有授权员工均可访问
2. 部门级知识库 (department): 仅限于特定部门的成员和授权人员使用
3. 个人知识库 (personal): 仅限个人所有者访问，系统管理员除外

权限类型：
- viewer: 只读权限，可查看和检索
- editor: 编辑权限，可上传/删除文档
- admin: 管理权限，可管理设置和成员

权限判断优先级：
1. super_admin 拥有所有权限
2. 知识库 owner 拥有所有权限
3. 公司级知识库：所有活跃用户至少有 viewer 权限
4. 部门级知识库：部门成员至少有 viewer 权限
5. 显式授权：检查 kb_permissions 表
"""

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy import desc, or_

from app.extensions import db
from app.models.knowledge_base import KnowledgeBase
from app.models.kb_permission import KBPermission
from app.models.department import Department, department_members
from app.models.user import User
from app.utils.logger import logger


class PermissionService:
    """
    权限服务 - 管理知识库的多级权限控制

    权限层级：
    1. 公司级知识库 (company): 组织内所有授权员工均可访问
    2. 部门级知识库 (department): 仅限于特定部门的成员和授权人员使用
    3. 个人知识库 (personal): 仅限个人所有者访问，系统管理员除外

    权限类型：
    - viewer: 只读权限，可查看和检索
    - editor: 编辑权限，可上传/删除文档
    - admin: 管理权限，可管理设置和成员
    """

    ACCESS_LEVELS = ("company", "department", "personal")
    PERMISSION_TYPES = ("viewer", "editor", "admin")

    @classmethod
    def check_kb_access(
        cls,
        user_id: str,
        kb_id: str,
        required_permission: str = "viewer",
        user_role: str = "user",
    ) -> bool:
        """
        检查用户是否有知识库的指定权限

        权限判断逻辑：
        1. super_admin 拥有所有权限
        2. 知识库 owner 拥有所有权限
        3. 公司级知识库：所有活跃用户至少有 viewer 权限
        4. 部门级知识库：部门成员至少有 viewer 权限
        5. 显式授权：检查 kb_permissions 表
        """
        if user_role == "super_admin":
            return True

        kb = KnowledgeBase.query.get(kb_id)
        if kb is None:
            return False

        if kb.owner_id == user_id:
            return True

        if kb.access_level == "company":
            if required_permission == "viewer":
                return True
            perm = KBPermission.query.filter_by(
                knowledge_base_id=kb_id, user_id=user_id
            ).first()
            if perm:
                return cls._permission_level(perm.permission) >= cls._permission_level(required_permission)
            return False

        if kb.access_level == "department":
            if kb.department_id:
                is_member = db.session.query(department_members).filter_by(
                    department_id=kb.department_id, user_id=user_id
                ).first()
                if is_member and required_permission == "viewer":
                    return True
                if is_member and required_permission in ("editor", "admin"):
                    perm = KBPermission.query.filter_by(
                        knowledge_base_id=kb_id, user_id=user_id
                    ).first()
                    if perm:
                        return cls._permission_level(perm.permission) >= cls._permission_level(required_permission)
                    return False

            perm = KBPermission.query.filter_by(
                knowledge_base_id=kb_id, user_id=user_id
            ).first()
            if perm:
                return cls._permission_level(perm.permission) >= cls._permission_level(required_permission)
            return False

        if kb.access_level == "personal":
            perm = KBPermission.query.filter_by(
                knowledge_base_id=kb_id, user_id=user_id
            ).first()
            if perm:
                return cls._permission_level(perm.permission) >= cls._permission_level(required_permission)
            return False

        return False

    @classmethod
    def get_accessible_kb_ids(cls, user_id: str, user_role: str = "user") -> List[str]:
        """获取用户可访问的所有知识库ID列表"""
        if user_role == "super_admin":
            return [kb.id for kb in KnowledgeBase.query.filter_by(status="active").all()]

        owned_kb_ids = {kb.id for kb in KnowledgeBase.query.filter_by(owner_id=user_id, status="active").all()}

        company_kb_ids = {kb.id for kb in KnowledgeBase.query.filter_by(access_level="company", status="active").all()}

        dept_ids = {d.department_id for d in db.session.query(department_members).filter_by(user_id=user_id).all()}
        dept_kb_ids = set()
        if dept_ids:
            dept_kb_ids = {
                kb.id
                for kb in KnowledgeBase.query.filter(
                    KnowledgeBase.access_level == "department",
                    KnowledgeBase.department_id.in_(dept_ids),
                    KnowledgeBase.status == "active",
                ).all()
            }

        explicit_kb_ids = {
            p.knowledge_base_id
            for p in KBPermission.query.filter_by(user_id=user_id).all()
        }

        all_ids = owned_kb_ids | company_kb_ids | dept_kb_ids | explicit_kb_ids
        return list(all_ids)

    @classmethod
    def grant_permission(
        cls,
        kb_id: str,
        user_id: str,
        permission: str,
        granted_by: str,
    ) -> Optional[Dict]:
        """授予用户知识库权限"""
        if permission not in cls.PERMISSION_TYPES:
            return None

        existing = KBPermission.query.filter_by(
            knowledge_base_id=kb_id, user_id=user_id
        ).first()

        if existing:
            existing.permission = permission
            existing.granted_by = granted_by
            existing.granted_at = datetime.now(timezone.utc)
            db.session.commit()
            return existing.to_dict()

        perm = KBPermission(
            id=str(uuid.uuid4()),
            knowledge_base_id=kb_id,
            user_id=user_id,
            permission=permission,
            granted_by=granted_by,
        )
        db.session.add(perm)
        db.session.commit()
        logger.info("Permission granted: kb=%s user=%s perm=%s by=%s", kb_id, user_id, permission, granted_by)
        return perm.to_dict()

    @classmethod
    def revoke_permission(cls, kb_id: str, user_id: str) -> bool:
        """撤销用户知识库权限"""
        perm = KBPermission.query.filter_by(
            knowledge_base_id=kb_id, user_id=user_id
        ).first()
        if perm is None:
            return False
        db.session.delete(perm)
        db.session.commit()
        logger.info("Permission revoked: kb=%s user=%s", kb_id, user_id)
        return True

    @classmethod
    def list_kb_permissions(cls, kb_id: str) -> List[Dict]:
        """列出知识库的所有权限"""
        perms = KBPermission.query.filter_by(knowledge_base_id=kb_id).all()
        return [p.to_dict() for p in perms]

    @classmethod
    def list_user_permissions(cls, user_id: str) -> List[Dict]:
        """列出用户的所有知识库权限"""
        perms = KBPermission.query.filter_by(user_id=user_id).all()
        return [p.to_dict() for p in perms]

    @staticmethod
    def _permission_level(permission: str) -> int:
        levels = {"viewer": 1, "editor": 2, "admin": 3}
        return levels.get(permission, 0)


class DepartmentService:
    """部门服务 - 管理部门CRUD和成员管理"""

    @classmethod
    def create_department(
        cls,
        name: str,
        description: str = "",
        parent_id: Optional[str] = None,
        manager_id: Optional[str] = None,
    ) -> Dict:
        dept = Department(
            name=name,
            description=description,
            parent_id=parent_id,
            manager_id=manager_id,
        )
        db.session.add(dept)
        db.session.commit()
        logger.info("Department created: %s (%s)", name, dept.id)
        return dept.to_dict()

    @classmethod
    def get_department(cls, dept_id: str) -> Optional[Dict]:
        dept = Department.query.get(dept_id)
        return dept.to_dict() if dept else None

    @classmethod
    def list_departments(
        cls, page: int = 1, per_page: int = 20, parent_id: Optional[str] = None
    ) -> Dict:
        query = Department.query.filter_by(status="active")
        if parent_id is not None:
            query = query.filter_by(parent_id=parent_id)
        query = query.order_by(desc(Department.created_at))
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        return {
            "departments": [d.to_dict() for d in pagination.items],
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        }

    @classmethod
    def update_department(cls, dept_id: str, **kwargs) -> Optional[Dict]:
        dept = Department.query.get(dept_id)
        if dept is None:
            return None
        updatable = ["name", "description", "parent_id", "manager_id"]
        for field in updatable:
            if field in kwargs:
                setattr(dept, field, kwargs[field])
        db.session.commit()
        return dept.to_dict()

    @classmethod
    def delete_department(cls, dept_id: str) -> bool:
        dept = Department.query.get(dept_id)
        if dept is None:
            return False
        dept.status = "deleted"
        db.session.commit()
        return True

    @classmethod
    def add_member(cls, dept_id: str, user_id: str) -> bool:
        existing = db.session.query(department_members).filter_by(
            department_id=dept_id, user_id=user_id
        ).first()
        if existing:
            return True
        db.session.execute(
            department_members.insert().values(
                department_id=dept_id, user_id=user_id
            )
        )
        db.session.commit()
        return True

    @classmethod
    def remove_member(cls, dept_id: str, user_id: str) -> bool:
        result = db.session.execute(
            department_members.delete().where(
                department_members.c.department_id == dept_id,
                department_members.c.user_id == user_id,
            )
        )
        db.session.commit()
        return result.rowcount > 0

    @classmethod
    def list_members(cls, dept_id: str, page: int = 1, per_page: int = 20) -> Dict:
        dept = Department.query.get(dept_id)
        if dept is None:
            return {"members": [], "total": 0, "page": page, "per_page": per_page}

        member_ids = [m.id for m in dept.members]
        if not member_ids:
            return {"members": [], "total": 0, "page": page, "per_page": per_page}

        query = User.query.filter(User.id.in_(member_ids))
        total = query.count()
        users = query.offset((page - 1) * per_page).limit(per_page).all()

        return {
            "members": [u.to_dict() for u in users],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @classmethod
    def list_user_departments(cls, user_id: str) -> List[Dict]:
        user = User.query.get(user_id)
        if not user:
            return []
        return [d.to_dict() for d in user.departments]
