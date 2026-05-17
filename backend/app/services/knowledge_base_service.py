"""
知识库服务模块

本模块管理知识库和文档的核心业务逻辑，是文档管理的中枢。

核心职责：
1. 知识库CRUD：创建、查询、更新、删除知识库
2. 文档管理：上传、解析、分块、索引文档
3. 增量更新：检测文档变化，只更新变化部分
4. 索引构建：构建向量索引、BM25索引和知识图谱
5. 权限感知：根据用户角色和权限返回可访问的知识库

文档处理流程：
1. 文件上传 -> 保存到磁盘
2. 文档解析 -> DocumentProcessor提取文本
3. 文本分块 -> 按策略（语义/固定/标题）切分
4. 向量化 -> EmbeddingManager生成向量
5. 索引构建 -> VectorStore + BM25Index + KnowledgeGraph
6. 事件发布 -> EventBus通知索引构建完成
"""

import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from flask import current_app
from sqlalchemy import desc, or_

from app.extensions import db
from app.models.knowledge_base import KnowledgeBase
from app.models.document import Document, Tag
from app.models.kb_permission import KBPermission
from app.models.department import Department, department_members
from app.core.document_processor import DocumentProcessor
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.utils.logger import logger
from app.utils.helpers import generate_hash, sanitize_filename, is_allowed_file


class KnowledgeBaseService:
    """
    知识库服务 - 管理知识库和文档的核心业务逻辑

    职责：
    1. 知识库CRUD：创建、查询、更新、删除知识库
    2. 文档管理：上传、解析、分块、索引文档
    3. 增量更新：检测文档变化，只更新变化部分
    4. 索引构建：构建向量索引、BM25索引和知识图谱
    5. 权限感知：根据用户角色和权限返回可访问的知识库
    """

    def __init__(self):
        self._processor = DocumentProcessor.get_instance()
        self._retriever = DeepFusionRetriever.get_instance()

    def create_knowledge_base(
        self,
        name: str,
        owner_id: str,
        description: str = "",
        chunk_strategy: str = "by_semantic",
        chunk_size: int = 512,
        chunk_overlap: int = 50,
        access_level: str = "personal",
        department_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        kb = KnowledgeBase(
            name=name,
            description=description,
            chunk_strategy=chunk_strategy,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            access_level=access_level,
            department_id=department_id,
            owner_id=owner_id,
        )
        db.session.add(kb)
        db.session.commit()
        logger.info("Created knowledge base: %s (%s) level=%s", name, kb.id, access_level)
        return kb.to_dict()

    def get_knowledge_base(self, kb_id: str) -> Optional[Dict]:
        kb = KnowledgeBase.query.get(kb_id)
        return kb.to_dict() if kb else None

    def list_knowledge_bases(
        self,
        owner_id: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
        user_role: str = "user",
    ) -> Dict:
        query = KnowledgeBase.query.filter_by(status="active")

        if user_role == "super_admin":
            pass
        elif user_role == "admin":
            if owner_id:
                user_depts = db.session.query(department_members).filter_by(
                    user_id=owner_id
                ).all()
                dept_ids = [d.department_id for d in user_depts]

                conditions = [
                    KnowledgeBase.owner_id == owner_id,
                    KnowledgeBase.access_level == "company",
                    KnowledgeBase.id.in_(
                        db.session.query(KBPermission.knowledge_base_id).filter_by(
                            user_id=owner_id
                        )
                    ),
                ]
                if dept_ids:
                    conditions.append(
                        KnowledgeBase.department_id.in_(dept_ids)
                    )
                else:
                    conditions.append(KnowledgeBase.access_level == "department")
                query = query.filter(or_(*conditions))
            else:
                query = query.filter(
                    or_(
                        KnowledgeBase.access_level == "company",
                        KnowledgeBase.access_level == "department",
                    )
                )
        else:
            if owner_id:
                user_depts = db.session.query(department_members).filter_by(
                    user_id=owner_id
                ).all()
                dept_ids = [d.department_id for d in user_depts]

                conditions = [
                    KnowledgeBase.owner_id == owner_id,
                    KnowledgeBase.access_level == "company",
                ]
                if dept_ids:
                    conditions.append(
                        KnowledgeBase.department_id.in_(dept_ids)
                    )
                conditions.append(
                    KnowledgeBase.id.in_(
                        db.session.query(KBPermission.knowledge_base_id).filter_by(
                            user_id=owner_id
                        )
                    )
                )
                query = query.filter(or_(*conditions))
            else:
                query = query.filter(
                    KnowledgeBase.access_level == "company"
                )

        query = query.order_by(desc(KnowledgeBase.updated_at))
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        result_kbs = []
        for kb in pagination.items:
            kb_dict = kb.to_dict()
            perm = KBPermission.query.filter_by(
                knowledge_base_id=kb.id, user_id=owner_id
            ).first() if owner_id else None
            kb_dict["user_permission"] = perm.permission if perm else (
                "admin" if kb.owner_id == owner_id or user_role in ("super_admin", "admin") else "viewer"
            )
            result_kbs.append(kb_dict)

        return {
            "knowledge_bases": result_kbs,
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        }

    def update_knowledge_base(self, kb_id: str, **kwargs) -> Optional[Dict]:
        kb = KnowledgeBase.query.get(kb_id)
        if kb is None:
            return None

        updatable_fields = [
            "name", "description", "chunk_strategy", "chunk_size",
            "chunk_overlap", "top_k", "similarity_threshold", "is_public",
            "access_level", "department_id",
        ]
        for field in updatable_fields:
            if field in kwargs:
                setattr(kb, field, kwargs[field])

        db.session.commit()
        return kb.to_dict()

    def delete_knowledge_base(self, kb_id: str) -> bool:
        """删除知识库及其关联的所有资源

        删除顺序：
        1. 删除知识库权限记录
        2. 删除关联文档的ChunkRegistry、向量索引、BM25索引
        3. 删除关联文档的文件和数据库记录
        4. 删除向量集合、BM25索引、知识图谱
        5. 删除知识库本身
        """
        kb = KnowledgeBase.query.get(kb_id)
        if kb is None:
            return False

        KBPermission.query.filter_by(knowledge_base_id=kb_id).delete()

        from app.models.chunk_registry import ChunkRegistry
        from app.core.vector_store import VectorStore
        from app.core.bm25_index import BM25Index
        from app.core.knowledge_graph import KnowledgeGraph

        vector_store = VectorStore.get_instance()
        bm25_index = BM25Index.get_instance()
        kg = KnowledgeGraph.get_instance()

        documents = Document.query.filter_by(knowledge_base_id=kb_id).all()
        for doc in documents:
            chunk_registries = ChunkRegistry.query.filter_by(document_id=doc.id).all()
            for cr in chunk_registries:
                if cr.vector_id:
                    try:
                        vector_store.delete_documents(kb_id, [cr.vector_id])
                    except Exception as e:
                        logger.warning("删除向量索引失败 doc=%s chunk=%s: %s", doc.id, cr.id, str(e))
                db.session.delete(cr)

            if doc.file_path and os.path.exists(doc.file_path):
                try:
                    os.remove(doc.file_path)
                except OSError as e:
                    logger.warning("删除文档文件失败 %s: %s", doc.file_path, str(e))

            db.session.delete(doc)

        try:
            vector_store.delete_collection(kb_id)
        except Exception as e:
            logger.warning("删除向量集合失败 kb=%s: %s", kb_id, str(e))

        bm25_index.delete_index(kb_id)
        kg.delete_graph(kb_id)

        db.session.delete(kb)
        db.session.commit()
        logger.info("Deleted knowledge base: %s (including %d documents)", kb_id, len(documents))
        return True

    def upload_document(
        self, kb_id: str, file_storage, user_id: str, folder_path: str = ""
    ) -> Optional[Dict]:
        kb = KnowledgeBase.query.get(kb_id)
        if kb is None:
            return None

        original_filename = file_storage.filename
        if not is_allowed_file(original_filename, current_app.config["ALLOWED_EXTENSIONS"]):
            return None

        safe_name = sanitize_filename(original_filename)
        file_ext = original_filename.rsplit(".", 1)[-1].lower() if "." in original_filename else "txt"
        stored_filename = f"{uuid.uuid4().hex}.{file_ext}"

        upload_dir = current_app.config["UPLOAD_DIR"]
        os.makedirs(upload_dir, exist_ok=True)
        file_path = os.path.join(upload_dir, stored_filename)

        file_storage.save(file_path)

        new_content_hash = generate_hash(file_path)

        existing_doc = Document.query.filter_by(
            knowledge_base_id=kb_id,
            original_filename=original_filename,
            folder_path=folder_path,
        ).first()

        if existing_doc:
            if existing_doc.content_hash == new_content_hash:
                if os.path.exists(file_path):
                    os.remove(file_path)
                return {
                    "id": existing_doc.id,
                    "status": "duplicate",
                    "message": f"文档 '{original_filename}' 已存在且内容未变化，已跳过",
                    "original_filename": original_filename,
                }

            if existing_doc.status == "processing":
                if os.path.exists(file_path):
                    os.remove(file_path)
                return {
                    "id": existing_doc.id,
                    "status": "processing",
                    "message": f"文档 '{original_filename}' 正在处理中，请等待当前处理完成后再上传",
                    "original_filename": original_filename,
                }

            if existing_doc.file_path and os.path.exists(existing_doc.file_path):
                os.remove(existing_doc.file_path)

            existing_doc.file_path = file_path
            existing_doc.filename = stored_filename
            existing_doc.file_size = os.path.getsize(file_path)
            existing_doc.content_hash = new_content_hash
            existing_doc.status = "processing"
            existing_doc.error_message = None
            existing_doc.index_version += 1

            try:
                from app.core.incremental_index_updater import IncrementalIndexUpdater
                updater = IncrementalIndexUpdater.get_instance()
                stats = updater.update_document_index(
                    knowledge_base_id=kb_id,
                    document_id=existing_doc.id,
                    file_path=file_path,
                    file_type=file_ext,
                    metadata={"document_id": existing_doc.id, "knowledge_base_id": kb_id, "filename": original_filename},
                )
                existing_doc.status = "completed"
                existing_doc.chunk_count = ChunkRegistry.query.filter_by(document_id=existing_doc.id).count()
                kb.total_chunks = max(0, kb.total_chunks - existing_doc.chunk_count) + existing_doc.chunk_count
                db.session.commit()
                logger.info("Document incrementally updated: %s (added=%d, modified=%d, deleted=%d)",
                            original_filename, stats.get("added", 0), stats.get("modified", 0), stats.get("deleted", 0))
            except Exception as e:
                existing_doc.status = "failed"
                existing_doc.error_message = str(e)
                db.session.commit()
                logger.error("Document incremental update failed: %s - %s", original_filename, str(e))

            return existing_doc.to_dict()

        doc = Document(
            knowledge_base_id=kb_id,
            filename=stored_filename,
            original_filename=original_filename,
            file_type=file_ext,
            file_size=os.path.getsize(file_path),
            file_path=file_path,
            folder_path=folder_path,
            content_hash=new_content_hash,
            status="processing",
        )
        db.session.add(doc)
        db.session.commit()

        from app.tasks import process_document
        process_document.delay(
            document_id=doc.id,
            knowledge_base_id=kb_id,
            file_path=file_path,
            file_type=file_ext,
            original_filename=original_filename,
            chunk_strategy=kb.chunk_strategy,
            chunk_size=kb.chunk_size,
            chunk_overlap=kb.chunk_overlap,
        )
        logger.info("Document submitted for processing: %s (task queued)", original_filename)

        return doc.to_dict()

    def delete_document(self, doc_id: str) -> bool:
        """删除文档及其关联的所有索引资源

        删除顺序：
        1. 删除ChunkRegistry记录及对应的向量索引
        2. 删除BM25索引中该文档的分块
        3. 删除知识图谱中该文档的实体和关系
        4. 删除文档文件
        5. 更新知识库统计信息
        6. 删除文档数据库记录
        """
        doc = Document.query.get(doc_id)
        if doc is None:
            return False

        kb_id = doc.knowledge_base_id
        kb = KnowledgeBase.query.get(kb_id)

        from app.models.chunk_registry import ChunkRegistry
        from app.core.vector_store import VectorStore
        from app.core.bm25_index import BM25Index
        from app.core.knowledge_graph import KnowledgeGraph

        vector_store = VectorStore.get_instance()

        chunk_registries = ChunkRegistry.query.filter_by(document_id=doc_id).all()
        vector_ids_to_delete = []
        bm25_doc_ids_to_delete = []
        for cr in chunk_registries:
            if cr.vector_id:
                vector_ids_to_delete.append(cr.vector_id)
                bm25_doc_ids_to_delete.append(cr.vector_id)
            db.session.delete(cr)

        if vector_ids_to_delete:
            try:
                vector_store.delete_documents(kb_id, vector_ids_to_delete)
            except Exception as e:
                logger.warning("删除文档向量索引失败 doc=%s: %s", doc_id, str(e))

        if bm25_doc_ids_to_delete:
            try:
                bm25 = BM25Index.get_instance()
                bm25.delete_documents(kb_id, bm25_doc_ids_to_delete)
            except Exception as e:
                logger.warning("删除文档BM25索引失败 doc=%s: %s", doc_id, str(e))

        try:
            kg = KnowledgeGraph.get_instance()
            kg.remove_document_entities(kb_id, doc_id)
        except Exception as e:
            logger.warning("删除文档知识图谱数据失败 doc=%s: %s", doc_id, str(e))

        if kb:
            kb.document_count = max(0, kb.document_count - 1)
            kb.total_chunks = max(0, kb.total_chunks - doc.chunk_count)

        if doc.file_path and os.path.exists(doc.file_path):
            os.remove(doc.file_path)

        db.session.delete(doc)
        db.session.commit()
        logger.info("Deleted document: %s (including %d chunks)", doc_id, len(chunk_registries))
        return True

    def reprocess_document(self, kb_id: str, doc_id: str) -> Dict:
        doc = Document.query.get(doc_id)
        if doc is None:
            raise ValueError("文档不存在")

        kb = KnowledgeBase.query.get(kb_id)

        from app.models.chunk_registry import ChunkRegistry as CR
        from app.core.vector_store import VectorStore

        vector_store = VectorStore.get_instance()

        old_chunk_count = doc.chunk_count or 0
        old_registries = CR.query.filter_by(document_id=doc_id).all()
        for cr in old_registries:
            if cr.vector_id:
                try:
                    vector_store.delete_document(kb_id, cr.vector_id)
                except Exception:
                    pass
            db.session.delete(cr)
        db.session.flush()

        processor = DocumentProcessor.get_instance()
        parsed = processor.parse_document(doc.file_path, doc.file_type)

        chunk_kwargs = {
            "text": parsed["text"],
            "strategy": kb.chunk_strategy if kb else "by_semantic",
            "chunk_size": kb.chunk_size if kb else 512,
            "chunk_overlap": kb.chunk_overlap if kb else 50,
            "metadata": {
                "document_id": doc_id,
                "knowledge_base_id": kb_id,
                "filename": doc.original_filename,
            },
        }
        if parsed.get("sections"):
            chunk_kwargs["sections"] = parsed["sections"]

        chunks = processor.chunk_text(**chunk_kwargs)

        chunk_docs = [
            {
                "id": f"{doc_id}_chunk_{i}",
                "content": chunk["content"],
                "metadata": chunk["metadata"],
            }
            for i, chunk in enumerate(chunks)
        ]

        retriever = DeepFusionRetriever.get_instance()
        retriever.build_index(kb_id, chunk_docs)

        for i, chunk in enumerate(chunks):
            content_hash = chunk.get("content_hash") or generate_hash(chunk.get("content", ""))
            reg = CR(
                id=str(uuid.uuid4()),
                document_id=doc_id,
                knowledge_base_id=kb_id,
                chunk_index=i,
                content_hash=content_hash,
                chunk_strategy=kb.chunk_strategy if kb else "by_semantic",
                index_status="indexed",
                vector_id=f"{doc_id}_chunk_{i}",
                bm25_indexed=True,
                kg_indexed=True,
            )
            db.session.add(reg)

        doc.chunk_count = len(chunks)
        doc.status = "completed"
        doc.error_message = None
        doc.index_version += 1

        if kb:
            kb.total_chunks = max(0, kb.total_chunks - old_chunk_count) + len(chunks)

        db.session.commit()

        logger.info("Document reprocessed: %s (%d chunks)", doc.original_filename, len(chunks))

        return {"added": len(chunks), "modified": 0, "deleted": 0, "unchanged": 0}

    def get_documents(self, kb_id: str, page: int = 1, per_page: int = 20) -> Dict:
        pagination = Document.query.filter_by(
            knowledge_base_id=kb_id
        ).order_by(desc(Document.created_at)).paginate(page=page, per_page=per_page, error_out=False)

        return {
            "documents": [d.to_dict() for d in pagination.items],
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        }

    def get_documents_tree(self, kb_id: str) -> List[Dict]:
        documents = Document.query.filter_by(
            knowledge_base_id=kb_id
        ).order_by(Document.folder_path, Document.original_filename).all()

        tree = []
        folder_map = {}

        for doc in documents:
            folder = doc.folder_path or ""

            if folder:
                parts = folder.strip("/").split("/")
                current_path = ""
                parent_children = tree

                for part in parts:
                    current_path = f"{current_path}/{part}" if current_path else part
                    if current_path not in folder_map:
                        folder_node = {
                            "id": f"folder_{current_path}",
                            "label": part,
                            "is_folder": True,
                            "folder_path": current_path,
                            "children": [],
                        }
                        folder_map[current_path] = folder_node
                        parent_children.append(folder_node)
                    parent_children = folder_map[current_path]["children"]
            else:
                parent_children = tree

            parent_children.append({
                "id": doc.id,
                "label": doc.original_filename,
                "short_name": os.path.basename(doc.original_filename) if doc.original_filename else doc.original_filename,
                "is_folder": False,
                "folder_path": folder,
                "file_type": doc.file_type,
                "file_size": doc.file_size,
                "status": doc.status,
                "chunk_count": doc.chunk_count,
                "error_message": doc.error_message,
                "created_at": doc.created_at.isoformat() if doc.created_at else None,
            })

        return tree

    def list_all_documents(
        self,
        owner_id: Optional[str] = None,
        search: str = "",
        page: int = 1,
        per_page: int = 50,
        user_role: str = "user",
    ) -> Dict:
        from app.services.permission_service import PermissionService

        accessible_kb_ids = PermissionService.get_accessible_kb_ids(owner_id, user_role)
        if not accessible_kb_ids:
            return {"documents": [], "total": 0, "page": page, "per_page": per_page}

        query = Document.query.filter(
            Document.knowledge_base_id.in_(accessible_kb_ids),
            Document.status == "completed",
        )

        if search:
            query = query.filter(Document.original_filename.ilike(f"%{search}%"))

        query = query.order_by(desc(Document.created_at))
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        docs = []
        for d in pagination.items:
            doc_dict = d.to_dict()
            kb = KnowledgeBase.query.get(d.knowledge_base_id)
            doc_dict["knowledge_base_name"] = kb.name if kb else ""
            docs.append(doc_dict)

        return {
            "documents": docs,
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        }

    def rebuild_index(self, kb_id: str) -> Dict[str, Any]:
        kb = KnowledgeBase.query.get(kb_id)
        if kb is None:
            return {"error": "Knowledge base not found"}

        from app.tasks import rebuild_index as rebuild_index_task
        result = rebuild_index_task.delay(kb_id)
        logger.info("Index rebuild task submitted for kb_%s (task_id=%s)", kb_id, result.id)
        return {"status": "processing", "task_id": result.id, "knowledge_base_id": kb_id}

    def upload_document_from_path(
        self, kb_id: str, file_path: str, user_id: str = "mcp_system"
    ) -> Optional[Dict]:
        """从文件路径上传文档到知识库（MCP Server专用）

        与upload_document不同，此方法直接接收文件路径而非Flask FileStorage对象，
        适用于MCP Server等非HTTP场景的文档上传。

        Args:
            kb_id: 知识库ID
            file_path: 文档文件路径
            user_id: 上传用户ID

        Returns:
            上传结果字典，失败返回None
        """
        kb = KnowledgeBase.query.get(kb_id)
        if kb is None:
            return None

        if not os.path.exists(file_path):
            logger.error("upload_document_from_path: file not found: %s", file_path)
            return None

        original_filename = os.path.basename(file_path)
        file_ext = original_filename.rsplit(".", 1)[-1].lower() if "." in original_filename else "txt"

        if not is_allowed_file(original_filename, current_app.config["ALLOWED_EXTENSIONS"]):
            logger.warning(
                "upload_document_from_path: unsupported file type: %s",
                original_filename,
            )
            return None

        safe_name = sanitize_filename(original_filename)
        stored_filename = f"{uuid.uuid4().hex}.{file_ext}"

        upload_dir = current_app.config["UPLOAD_DIR"]
        os.makedirs(upload_dir, exist_ok=True)
        dest_path = os.path.join(upload_dir, stored_filename)

        import shutil
        shutil.copy2(file_path, dest_path)

        new_content_hash = generate_hash(dest_path)

        existing_doc = Document.query.filter_by(
            knowledge_base_id=kb_id,
            original_filename=original_filename,
        ).first()

        if existing_doc:
            if existing_doc.content_hash == new_content_hash:
                if os.path.exists(dest_path):
                    os.remove(dest_path)
                return {
                    "id": existing_doc.id,
                    "status": "duplicate",
                    "message": f"文档 '{original_filename}' 已存在且内容未变化",
                    "original_filename": original_filename,
                }

            if existing_doc.file_path and os.path.exists(existing_doc.file_path):
                os.remove(existing_doc.file_path)

            existing_doc.file_path = dest_path
            existing_doc.filename = stored_filename
            existing_doc.file_size = os.path.getsize(dest_path)
            existing_doc.content_hash = new_content_hash
            existing_doc.status = "processing"
            existing_doc.error_message = None
            existing_doc.index_version += 1

            try:
                from app.core.incremental_index_updater import IncrementalIndexUpdater
                updater = IncrementalIndexUpdater.get_instance()
                stats = updater.update_document_index(
                    knowledge_base_id=kb_id,
                    document_id=existing_doc.id,
                    file_path=dest_path,
                    file_type=file_ext,
                    metadata={
                        "document_id": existing_doc.id,
                        "knowledge_base_id": kb_id,
                        "filename": original_filename,
                    },
                )
                existing_doc.status = "completed"
                from app.models.chunk import ChunkRegistry
                existing_doc.chunk_count = ChunkRegistry.query.filter_by(
                    document_id=existing_doc.id
                ).count()
                kb.total_chunks = (
                    max(0, kb.total_chunks - existing_doc.chunk_count)
                    + existing_doc.chunk_count
                )
                db.session.commit()
                logger.info(
                    "MCP document incrementally updated: %s", original_filename
                )
            except Exception as e:
                existing_doc.status = "failed"
                existing_doc.error_message = str(e)
                db.session.commit()
                logger.error(
                    "MCP document update failed: %s - %s", original_filename, str(e)
                )

            return existing_doc.to_dict()

        doc = Document(
            knowledge_base_id=kb_id,
            filename=stored_filename,
            original_filename=original_filename,
            file_type=file_ext,
            file_size=os.path.getsize(dest_path),
            file_path=dest_path,
            content_hash=new_content_hash,
            status="processing",
        )
        db.session.add(doc)
        db.session.commit()

        from app.tasks import process_document
        process_document.delay(
            document_id=doc.id,
            knowledge_base_id=kb_id,
            file_path=dest_path,
            file_type=file_ext,
            original_filename=original_filename,
            chunk_strategy=kb.chunk_strategy,
            chunk_size=kb.chunk_size,
            chunk_overlap=kb.chunk_overlap,
        )
        logger.info("MCP document submitted for processing: %s", original_filename)

        return doc.to_dict()

    def admin_list_knowledge_bases(
        self,
        page: int = 1,
        per_page: int = 20,
        department_id: Optional[str] = None,
        access_level: Optional[str] = None,
    ) -> Dict:
        query = KnowledgeBase.query.filter_by(status="active")

        if department_id:
            query = query.filter_by(department_id=department_id)
        if access_level:
            query = query.filter_by(access_level=access_level)

        query = query.order_by(desc(KnowledgeBase.updated_at))
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        result_kbs = []
        for kb in pagination.items:
            kb_dict = kb.to_dict()
            from app.models.user import User
            owner = User.query.get(kb.owner_id)
            kb_dict["owner_name"] = owner.username if owner else "未知"
            result_kbs.append(kb_dict)

        return {
            "knowledge_bases": result_kbs,
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        }
