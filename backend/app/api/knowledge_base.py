"""
知识库API模块

本模块提供知识库管理相关的HTTP接口，包括知识库CRUD、文档管理、权限管理等。

接口列表：
- GET /: 获取知识库列表
- POST /: 创建知识库
- GET /<kb_id>: 获取知识库详情
- PUT /<kb_id>: 更新知识库
- DELETE /<kb_id>: 删除知识库
- GET /<kb_id>/documents: 获取文档列表
- GET /<kb_id>/documents/tree: 获取文档树形结构
- POST /<kb_id>/documents: 上传文档
- POST /<kb_id>/documents/batch: 批量上传文档
- DELETE /<kb_id>/documents/<doc_id>: 删除文档
- POST /<kb_id>/documents/batch-delete: 批量删除文档
- POST /<kb_id>/rebuild-index: 重建索引
- GET /<kb_id>/documents/<doc_id>/chunks: 获取文档分块列表
- POST /<kb_id>/documents/<doc_id>/reprocess: 重新处理文档
- GET /<kb_id>/documents/<doc_id>: 获取文档详情
- GET /all-documents: 获取所有文档列表
- GET /<kb_id>/permissions: 获取知识库权限列表
- POST /<kb_id>/permissions: 授权知识库权限

权限控制：
- viewer: 可查看知识库和文档
- editor: 可上传和删除文档
- admin: 可管理知识库设置和权限
"""

import os

from flask import Blueprint, request, jsonify

from app.security.auth import login_required, admin_required, kb_permission_required
from app.services.knowledge_base_service import KnowledgeBaseService
from app.services.permission_service import PermissionService
from app.services.audit_service import AuditService
from app.extensions import limiter

kb_bp = Blueprint("knowledge_base", __name__, url_prefix="/api/v1/knowledge-bases")


@kb_bp.route("", methods=["GET"])
@login_required
def list_knowledge_bases():
    """获取知识库列表
    ---
    tags:
      - 知识库
    security:
      - BearerAuth: []
      - CookieAuth: []
    parameters:
      - name: page
        in: query
        type: integer
        default: 1
      - name: per_page
        in: query
        type: integer
        default: 20
    responses:
      200:
        description: 知识库列表
    """
    user = request.current_user
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)

    kb_service = KnowledgeBaseService()
    result = kb_service.list_knowledge_bases(
        owner_id=user["user_id"],
        page=page,
        per_page=per_page,
        user_role=user.get("role", "user"),
    )
    return jsonify({"code": 200, "data": result})


@kb_bp.route("", methods=["POST"])
@login_required
def create_knowledge_base():
    """创建知识库
    ---
    tags:
      - 知识库
    security:
      - BearerAuth: []
      - CookieAuth: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - name
          properties:
            name:
              type: string
              description: 知识库名称
              example: 技术文档库
            description:
              type: string
              description: 描述
            chunk_strategy:
              type: string
              description: 分块策略
              enum: [by_semantic, by_fixed, by_heading]
              default: by_semantic
            chunk_size:
              type: integer
              description: 分块大小
              default: 512
            chunk_overlap:
              type: integer
              description: 分块重叠
              default: 50
            access_level:
              type: string
              description: 访问级别
              enum: [personal, department, public]
              default: personal
            department_id:
              type: string
              description: 部门ID（access_level为department时必填）
    responses:
      200:
        description: 创建成功
      400:
        description: 参数错误
    """
    data = request.get_json()
    if not data or not data.get("name"):
        return jsonify({"code": 400, "message": "知识库名称不能为空"}), 400

    user = request.current_user
    access_level = data.get("access_level", "personal")
    if access_level not in PermissionService.ACCESS_LEVELS:
        return jsonify({"code": 400, "message": "无效的访问级别"}), 400

    if access_level == "department" and not data.get("department_id"):
        return jsonify({"code": 400, "message": "部门级知识库必须指定部门"}), 400

    kb_service = KnowledgeBaseService()
    result = kb_service.create_knowledge_base(
        name=data["name"],
        owner_id=user["user_id"],
        description=data.get("description", ""),
        chunk_strategy=data.get("chunk_strategy", "by_semantic"),
        chunk_size=data.get("chunk_size", 512),
        chunk_overlap=data.get("chunk_overlap", 50),
        access_level=access_level,
        department_id=data.get("department_id"),
    )

    AuditService.log(
        action="create",
        resource_type="knowledge_base",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=result.get("id"),
        detail={"name": data["name"], "access_level": access_level},
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "data": result})


@kb_bp.route("/<kb_id>", methods=["GET"])
@kb_permission_required("viewer")
def get_knowledge_base(kb_id):
    kb_service = KnowledgeBaseService()
    result = kb_service.get_knowledge_base(kb_id)
    if result is None:
        return jsonify({"code": 404, "message": "知识库不存在"}), 404
    return jsonify({"code": 200, "data": result})


@kb_bp.route("/<kb_id>", methods=["PUT"])
@kb_permission_required("admin")
def update_knowledge_base(kb_id):
    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "更新数据不能为空"}), 400

    user = request.current_user

    if "access_level" in data and data["access_level"] not in PermissionService.ACCESS_LEVELS:
        return jsonify({"code": 400, "message": "无效的访问级别"}), 400

    if data.get("access_level") == "department" and not data.get("department_id"):
        return jsonify({"code": 400, "message": "部门级知识库必须指定部门"}), 400

    kb_service = KnowledgeBaseService()
    result = kb_service.update_knowledge_base(kb_id, **data)
    if result is None:
        return jsonify({"code": 404, "message": "知识库不存在"}), 404

    AuditService.log(
        action="update",
        resource_type="knowledge_base",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=kb_id,
        detail=data,
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "data": result})


@kb_bp.route("/<kb_id>", methods=["DELETE"])
@kb_permission_required("admin")
def delete_knowledge_base(kb_id):
    user = request.current_user

    kb_service = KnowledgeBaseService()
    success = kb_service.delete_knowledge_base(kb_id)
    if not success:
        return jsonify({"code": 404, "message": "知识库不存在"}), 404

    AuditService.log(
        action="delete",
        resource_type="knowledge_base",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=kb_id,
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "message": "删除成功"})


@kb_bp.route("/<kb_id>/documents", methods=["GET"])
@kb_permission_required("viewer")
def list_documents(kb_id):
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)

    kb_service = KnowledgeBaseService()
    result = kb_service.get_documents(kb_id, page, per_page)
    return jsonify({"code": 200, "data": result})


@kb_bp.route("/<kb_id>/documents/tree", methods=["GET"])
@kb_permission_required("viewer")
def list_documents_tree(kb_id):
    kb_service = KnowledgeBaseService()
    result = kb_service.get_documents_tree(kb_id)
    return jsonify({"code": 200, "data": result})


@kb_bp.route("/<kb_id>/documents", methods=["POST"])
@kb_permission_required("editor")
@limiter.limit("30/minute")
def upload_document(kb_id):
    if "file" not in request.files:
        return jsonify({"code": 400, "message": "未找到上传文件"}), 400

    file = request.files["file"]
    if file.filename == "":
        return jsonify({"code": 400, "message": "文件名不能为空"}), 400

    folder_path = request.form.get("folder_path", "")

    user = request.current_user
    kb_service = KnowledgeBaseService()
    result = kb_service.upload_document(kb_id, file, user["user_id"], folder_path=folder_path)
    if result is None:
        return jsonify({"code": 400, "message": "文件上传失败，请检查文件类型"}), 400

    AuditService.log(
        action="upload",
        resource_type="document",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=result.get("id"),
        detail={"filename": file.filename, "kb_id": kb_id},
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "data": result})


@kb_bp.route("/<kb_id>/documents/batch", methods=["POST"])
@kb_permission_required("editor")
@limiter.limit("10/minute")
def batch_upload_documents(kb_id):
    files = request.files.getlist("files")
    if not files:
        return jsonify({"code": 400, "message": "未找到上传文件"}), 400

    folder_paths_json = request.form.get("folder_paths", "{}")
    try:
        import json
        folder_paths = json.loads(folder_paths_json)
    except (json.JSONDecodeError, TypeError):
        folder_paths = {}

    user = request.current_user
    kb_service = KnowledgeBaseService()
    results = []
    errors = []
    skipped = []

    for idx, f in enumerate(files):
        if not f.filename:
            continue
        fp = folder_paths.get(str(idx), folder_paths.get(f.filename, ""))
        try:
            result = kb_service.upload_document(kb_id, f, user["user_id"], folder_path=fp)
            if result is None:
                errors.append({"filename": f.filename, "error": "文件上传失败，请检查文件类型"})
            elif result.get("status") == "duplicate":
                skipped.append({"filename": f.filename, "message": result.get("message", "文档已存在")})
            else:
                AuditService.log(
                    action="upload",
                    resource_type="document",
                    user_id=user["user_id"],
                    username=user.get("username"),
                    resource_id=result.get("id"),
                    detail={"filename": f.filename, "kb_id": kb_id},
                    ip_address=request.remote_addr,
                )
                results.append(result)
        except Exception as e:
            errors.append({"filename": f.filename, "error": str(e)})

    return jsonify({
        "code": 200,
        "data": {
            "success_count": len(results),
            "error_count": len(errors),
            "skipped_count": len(skipped),
            "results": results,
            "errors": errors,
            "skipped": skipped,
        },
    })


@kb_bp.route("/<kb_id>/documents/<doc_id>", methods=["DELETE"])
@kb_permission_required("editor")
def delete_document(kb_id, doc_id):
    user = request.current_user

    kb_service = KnowledgeBaseService()
    success = kb_service.delete_document(doc_id)
    if not success:
        return jsonify({"code": 404, "message": "文档不存在"}), 404

    AuditService.log(
        action="delete",
        resource_type="document",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=doc_id,
        detail={"kb_id": kb_id},
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "message": "删除成功"})


@kb_bp.route("/<kb_id>/documents/batch-delete", methods=["POST"])
@kb_permission_required("editor")
def batch_delete_documents(kb_id):
    data = request.get_json()
    if not data or not data.get("doc_ids"):
        return jsonify({"code": 400, "message": "请提供要删除的文档ID列表"}), 400

    doc_ids = data["doc_ids"]
    if not isinstance(doc_ids, list) or len(doc_ids) == 0:
        return jsonify({"code": 400, "message": "文档ID列表不能为空"}), 400

    user = request.current_user
    kb_service = KnowledgeBaseService()
    success_count = 0
    fail_count = 0
    errors = []

    for doc_id in doc_ids:
        try:
            ok = kb_service.delete_document(doc_id)
            if ok:
                success_count += 1
                AuditService.log(
                    action="delete",
                    resource_type="document",
                    user_id=user["user_id"],
                    username=user.get("username"),
                    resource_id=doc_id,
                    detail={"kb_id": kb_id, "batch": True},
                    ip_address=request.remote_addr,
                )
            else:
                fail_count += 1
                errors.append({"doc_id": doc_id, "error": "文档不存在"})
        except Exception as e:
            fail_count += 1
            errors.append({"doc_id": doc_id, "error": str(e)})

    return jsonify({
        "code": 200,
        "data": {
            "success_count": success_count,
            "fail_count": fail_count,
            "errors": errors,
        },
    })


@kb_bp.route("/<kb_id>/rebuild-index", methods=["POST"])
@kb_permission_required("admin")
@limiter.limit("3/minute")
def rebuild_index(kb_id):
    kb_service = KnowledgeBaseService()
    result = kb_service.rebuild_index(kb_id)
    return jsonify({"code": 200, "data": result})


@kb_bp.route("/<kb_id>/documents/<doc_id>/chunks", methods=["GET"])
@kb_permission_required("viewer")
def get_document_chunks(kb_id, doc_id):
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)

    from app.models.document import Document
    doc = Document.query.get(doc_id)
    if not doc or doc.knowledge_base_id != kb_id:
        return jsonify({"code": 404, "message": "文档不存在"}), 404

    from app.models.chunk_registry import ChunkRegistry
    registry_chunks = ChunkRegistry.query.filter_by(document_id=doc_id).order_by(
        ChunkRegistry.chunk_index
    ).all()

    if registry_chunks:
        total = len(registry_chunks)
        start = (page - 1) * per_page
        end = start + per_page
        page_chunks = registry_chunks[start:end]

        chunk_ids = [c.vector_id for c in page_chunks if c.vector_id]

        chunk_contents = {}
        if chunk_ids:
            try:
                from app.core.vector_store import VectorStore
                vs = VectorStore.get_instance()
                collection = vs.get_or_create_collection(kb_id)
                results = collection.get(ids=chunk_ids, include=["documents", "metadatas"])
                if results and results.get("ids"):
                    for i, cid in enumerate(results["ids"]):
                        chunk_contents[cid] = {
                            "content": results["documents"][i] if results["documents"] else "",
                            "metadata": results["metadatas"][i] if results["metadatas"] else {},
                        }
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning("Failed to get chunk content from vector store: %s", str(e))

        chunks = []
        for c in page_chunks:
            vc = chunk_contents.get(c.vector_id, {})
            chunks.append({
                "id": c.id,
                "chunk_index": c.chunk_index,
                "content": vc.get("content", ""),
                "content_hash": c.content_hash[:8] if c.content_hash else "",
                "index_status": c.index_status,
                "chunk_strategy": c.chunk_strategy,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            })

        return jsonify({
            "code": 200,
            "data": {
                "chunks": chunks,
                "total": total,
                "page": page,
                "per_page": per_page,
                "document_name": doc.original_filename,
            },
        })

    try:
        from app.core.vector_store import VectorStore
        vs = VectorStore.get_instance()
        collection = vs.get_or_create_collection(kb_id)

        all_ids = collection.get(
            where={"document_id": doc_id},
            include=[],
        )

        if not all_ids or not all_ids.get("ids"):
            return jsonify({
                "code": 200,
                "data": {
                    "chunks": [],
                    "total": 0,
                    "page": page,
                    "per_page": per_page,
                    "document_name": doc.original_filename,
                },
            })

        chunk_ids = all_ids["ids"]
        total = len(chunk_ids)
        start = (page - 1) * per_page
        end = start + per_page
        page_ids = chunk_ids[start:end]

        results = collection.get(ids=page_ids, include=["documents", "metadatas"])

        chunks = []
        if results and results.get("ids"):
            for i, cid in enumerate(results["ids"]):
                meta = results["metadatas"][i] if results["metadatas"] else {}
                chunk_idx = i + start
                if isinstance(meta.get("chunk_index"), (int, float)):
                    chunk_idx = int(meta["chunk_index"])
                elif cid.startswith(f"{doc_id}_chunk_"):
                    try:
                        chunk_idx = int(cid.split("_chunk_")[1])
                    except (ValueError, IndexError):
                        pass

                chunks.append({
                    "id": cid,
                    "chunk_index": chunk_idx,
                    "content": results["documents"][i] if results["documents"] else "",
                    "content_hash": "",
                    "index_status": "indexed",
                    "chunk_strategy": meta.get("chunk_strategy", ""),
                    "created_at": doc.created_at.isoformat() if doc.created_at else None,
                })

        return jsonify({
            "code": 200,
            "data": {
                "chunks": chunks,
                "total": total,
                "page": page,
                "per_page": per_page,
                "document_name": doc.original_filename,
            },
        })

    except Exception as e:
        import logging
        logging.getLogger(__name__).error("Failed to get chunks from vector store: %s", str(e))
        return jsonify({
            "code": 200,
            "data": {
                "chunks": [],
                "total": 0,
                "page": page,
                "per_page": per_page,
                "document_name": doc.original_filename,
            },
        })


@kb_bp.route("/<kb_id>/documents/<doc_id>/reprocess", methods=["POST"])
@kb_permission_required("editor")
def reprocess_document(kb_id, doc_id):
    from app.models.document import Document
    doc = Document.query.get(doc_id)
    if not doc or doc.knowledge_base_id != kb_id:
        return jsonify({"code": 404, "message": "文档不存在"}), 404

    if doc.status == "processing":
        return jsonify({"code": 409, "message": "文档正在处理中，请等待当前处理完成后再提交"}), 409

    try:
        doc.status = "processing"
        doc.error_message = None
        from app.extensions import db
        db.session.commit()

        from app.tasks import reprocess_document_task
        reprocess_document_task.delay(
            document_id=doc_id,
            knowledge_base_id=kb_id,
        )

        return jsonify({"code": 200, "message": "已提交重新处理任务"})
    except Exception as e:
        return jsonify({"code": 500, "message": f"提交重新处理任务失败: {str(e)}"}), 500


@kb_bp.route("/<kb_id>/documents/<doc_id>", methods=["GET"])
@kb_permission_required("viewer")
def get_document_detail(kb_id, doc_id):
    from app.models.document import Document
    doc = Document.query.get(doc_id)
    if not doc or doc.knowledge_base_id != kb_id:
        return jsonify({"code": 404, "message": "文档不存在"}), 404

    return jsonify({"code": 200, "data": doc.to_dict()})


@kb_bp.route("/all-documents", methods=["GET"])
@login_required
def list_all_documents():
    user = request.current_user
    search = request.args.get("search", "", type=str)
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 50, type=int)

    kb_service = KnowledgeBaseService()
    result = kb_service.list_all_documents(
        owner_id=user["user_id"],
        search=search,
        page=page,
        per_page=per_page,
        user_role=user.get("role", "user"),
    )
    return jsonify({"code": 200, "data": result})


@kb_bp.route("/<kb_id>/permissions", methods=["GET"])
@kb_permission_required("admin")
def list_kb_permissions(kb_id):
    perms = PermissionService.list_kb_permissions(kb_id)
    return jsonify({"code": 200, "data": perms})


@kb_bp.route("/<kb_id>/permissions", methods=["POST"])
@kb_permission_required("admin")
def grant_kb_permission(kb_id):
    data = request.get_json()
    if not data or not data.get("user_id") or not data.get("permission"):
        return jsonify({"code": 400, "message": "用户ID和权限类型不能为空"}), 400

    if data["permission"] not in PermissionService.PERMISSION_TYPES:
        return jsonify({"code": 400, "message": "无效的权限类型"}), 400

    user = request.current_user
    result = PermissionService.grant_permission(
        kb_id=kb_id,
        user_id=data["user_id"],
        permission=data["permission"],
        granted_by=user["user_id"],
    )
    if result is None:
        return jsonify({"code": 400, "message": "授权失败"}), 400

    AuditService.log(
        action="grant_permission",
        resource_type="knowledge_base",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=kb_id,
        detail={"target_user_id": data["user_id"], "permission": data["permission"]},
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "data": result})


@kb_bp.route("/<kb_id>/permissions/<user_id>", methods=["DELETE"])
@kb_permission_required("admin")
def revoke_kb_permission(kb_id, user_id):
    current_user = request.current_user

    success = PermissionService.revoke_permission(kb_id, user_id)
    if not success:
        return jsonify({"code": 404, "message": "权限记录不存在"}), 404

    AuditService.log(
        action="revoke_permission",
        resource_type="knowledge_base",
        user_id=current_user["user_id"],
        username=current_user.get("username"),
        resource_id=kb_id,
        detail={"target_user_id": user_id},
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "message": "权限已撤销"})


@kb_bp.route("/parser-engines", methods=["GET"])
@login_required
def get_parser_engines():
    """获取可用文档解析引擎列表"""
    from app.core.advanced_parser import AdvancedDocumentParser

    parser = AdvancedDocumentParser()
    engines = parser.get_available_engines()
    return jsonify({"code": 200, "data": engines})


@kb_bp.route("/<kb_id>/documents/<doc_id>/advanced-parse", methods=["POST"])
@kb_permission_required("admin")
def advanced_parse_document(kb_id, doc_id):
    """
    使用高级解析引擎重新解析文档

    请求体：
    {
        "engine": "mineru|unstructured|builtin",
        "extract_tables": true,
        "extract_images": true
    }
    """
    from app.models.document import Document
    from app.core.advanced_parser import AdvancedDocumentParser

    doc = Document.query.get(doc_id)
    if not doc or doc.knowledge_base_id != kb_id:
        return jsonify({"code": 404, "message": "文档不存在"}), 404

    data = request.get_json() or {}
    engine = data.get("engine")

    file_path = doc.file_path
    if not file_path or not os.path.exists(file_path):
        return jsonify({"code": 400, "message": "文档文件不存在"}), 400

    try:
        parser = AdvancedDocumentParser()
        result = parser.parse(file_path, engine=engine)

        extract_tables = data.get("extract_tables", True)
        extract_images = data.get("extract_images", True)

        response_data = {
            "text": result.get("text", ""),
            "metadata": result.get("metadata", {}),
            "sections": result.get("sections", []),
        }

        if extract_tables:
            response_data["tables"] = result.get("tables", [])
        if extract_images:
            response_data["images"] = result.get("images", [])

        return jsonify({"code": 200, "data": response_data})

    except Exception as e:
        return jsonify({"code": 500, "message": f"解析失败: {str(e)}"}), 500


@kb_bp.route("/vector-engine", methods=["GET"])
@login_required
def get_vector_engine_info():
    """
    获取向量引擎信息

    M1.3新增接口 - 返回当前使用的向量引擎（Milvus/ChromaDB）
    """
    try:
        from app.core.vector_store import VectorStore
        vs = VectorStore.get_instance()
        info = vs.get_engine_info()
        return jsonify({"code": 200, "data": info})
    except Exception as e:
        return jsonify({"code": 500, "message": f"获取引擎信息失败: {str(e)}"}), 500


@kb_bp.route("/<kb_id>/cache", methods=["GET"])
@login_required
def get_cache_stats(kb_id):
    """
    获取检索缓存统计信息

    M1.3新增接口 - 返回缓存命中率、热点查询等统计
    """
    try:
        from app.core.deep_fusion_retriever import DeepFusionRetriever
        retriever = DeepFusionRetriever.get_instance()
        stats = retriever.get_cache_stats()
        return jsonify({"code": 200, "data": stats})
    except Exception as e:
        return jsonify({"code": 500, "message": f"获取缓存统计失败: {str(e)}"}), 500


@kb_bp.route("/<kb_id>/cache/invalidate", methods=["POST"])
@login_required
def invalidate_cache(kb_id):
    """
    使知识库缓存失效

    M1.3新增接口 - 知识库更新后手动清除缓存
    """
    try:
        from app.core.deep_fusion_retriever import DeepFusionRetriever
        retriever = DeepFusionRetriever.get_instance()
        count = retriever.invalidate_cache(kb_id)
        return jsonify({"code": 200, "data": {"invalidated_count": count}})
    except Exception as e:
        return jsonify({"code": 500, "message": f"缓存失效失败: {str(e)}"}), 500


@kb_bp.route("/<kb_id>/documents/<doc_id>/long-doc-summary", methods=["GET"])
@login_required
def get_long_doc_summary(kb_id, doc_id):
    """
    获取长文档摘要

    M1.3新增接口 - 返回千页级文档的层级化摘要
    """
    try:
        from app.core.long_doc_processor import LongDocumentProcessor
        processor = LongDocumentProcessor.get_instance()
        summary = processor.get_document_summary(kb_id, doc_id)
        if summary is None:
            return jsonify({"code": 404, "message": "文档摘要不存在"}), 404
        return jsonify({"code": 200, "data": summary})
    except Exception as e:
        return jsonify({"code": 500, "message": f"获取文档摘要失败: {str(e)}"}), 500
