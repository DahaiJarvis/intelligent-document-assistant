"""
知识图谱API模块

本模块提供知识图谱可视化相关的HTTP接口。

接口列表：
- GET /<kb_id>: 获取知识图谱数据（ECharts格式）
- GET /<kb_id>/search: 搜索图谱中的实体
- GET /<kb_id>/entity/<entity_name>: 获取实体详情和关联关系

返回格式兼容ECharts graph图表：
- nodes: 节点列表 [{name, category, value}]
- links: 边列表 [{source, target, value}]
- categories: 分类列表 [{name}]
"""

from flask import Blueprint, jsonify, request

from app.security.auth import login_required
from app.core.knowledge_graph import KnowledgeGraph
from app.utils.logger import logger

graph_bp = Blueprint("graph", __name__, url_prefix="/api/v1/graph")


@graph_bp.route("/<kb_id>", methods=["GET"])
@login_required
def get_graph(kb_id):
    """
    获取知识图谱数据 - 用于前端可视化

    返回格式兼容 ECharts graph 图表：
    - nodes: 节点列表 [{name, category, value}]
    - links: 边列表 [{source, target, value}]
    - categories: 分类列表 [{name}]

    M1.2升级：支持format参数切换ECharts/G6格式
    M1.3升级：支持community参数显示社区信息
    """
    kg = KnowledgeGraph.get_instance()
    fmt = request.args.get("format", "echarts")
    entity_limit = request.args.get("entity_limit", 500, type=int)
    relation_limit = request.args.get("relation_limit", 1000, type=int)
    show_community = request.args.get("community", "false").lower() == "true"

    graph_data = kg.get_graph_data(kb_id, entity_limit, relation_limit)

    community_map = None
    if show_community:
        try:
            from app.core.graphrag_engine import GraphRAGEngine
            engine = GraphRAGEngine.get_instance()
            communities = engine.get_all_communities(kb_id)
            community_map = {}
            for c in communities:
                cid = c["community_id"]
                for entity_name in c.get("key_entities", []):
                    community_map[entity_name] = cid
        except Exception as e:
            logger.debug("GraphRAG community loading skipped: %s", str(e))

    if fmt == "g6":
        return jsonify({
            "code": 200,
            "data": _format_g6(graph_data, community_map),
        })

    return jsonify({
        "code": 200,
        "data": _format_echarts(graph_data, community_map),
    })


def _format_echarts(graph_data: dict, community_map: dict = None) -> dict:
    """将图谱数据格式化为ECharts格式"""
    nodes_data = graph_data.get("nodes", [])
    edges_data = graph_data.get("edges", [])

    type_set = set()
    for node in nodes_data:
        type_set.add(node.get("type", "unknown"))

    categories = [{"name": t} for t in sorted(type_set)]
    type_index = {cat["name"]: i for i, cat in enumerate(categories)}

    nodes = []
    for node in nodes_data:
        node_data = {
            "name": node.get("name", ""),
            "category": type_index.get(node.get("type", "unknown"), 0),
            "value": len(node.get("doc_ids", [])),
            "symbolSize": min(10 + len(node.get("doc_ids", [])) * 5, 60),
            "itemStyle": {"color": _type_color(node.get("type", "unknown"))},
        }
        if community_map and node.get("name") in community_map:
            node_data["community"] = community_map[node["name"]]
        nodes.append(node_data)

    links = []
    for edge in edges_data:
        links.append({
            "source": edge.get("source", ""),
            "target": edge.get("target", ""),
            "value": edge.get("type", ""),
        })

    result = {
        "nodes": nodes,
        "links": links,
        "categories": categories,
    }

    if community_map:
        result["communities"] = community_map

    return result


def _format_g6(graph_data: dict, community_map: dict = None) -> dict:
    """将图谱数据格式化为AntV G6格式"""
    nodes_data = graph_data.get("nodes", [])
    edges_data = graph_data.get("edges", [])

    nodes = []
    for node in nodes_data:
        node_type = node.get("type", "unknown")
        node_data = {
            "id": node.get("name", ""),
            "label": node.get("name", ""),
            "type": "circle",
            "size": min(30 + len(node.get("doc_ids", [])) * 8, 80),
            "style": {
                "fill": _type_color(node_type),
                "stroke": _type_color(node_type),
                "lineWidth": 2,
            },
            "labelCfg": {
                "style": {
                    "fontSize": 12,
                    "fill": "#333",
                },
            },
            "entityType": node_type,
            "description": node.get("description", ""),
            "confidence": node.get("confidence", 0),
            "docIds": node.get("doc_ids", []),
        }
        if community_map and node.get("name") in community_map:
            node_data["community"] = community_map[node["name"]]
        nodes.append(node_data)

    edges = []
    for idx, edge in enumerate(edges_data):
        edges.append({
            "id": f"edge_{idx}",
            "source": edge.get("source", ""),
            "target": edge.get("target", ""),
            "label": edge.get("type", ""),
            "type": "quadratic",
            "style": {
                "stroke": "#A3B1BF",
                "lineWidth": 1.5,
                "endArrow": True,
            },
            "labelCfg": {
                "style": {
                    "fontSize": 10,
                    "fill": "#666",
                },
                "autoRotate": True,
            },
            "relationType": edge.get("type", ""),
            "description": edge.get("description", ""),
            "confidence": edge.get("confidence", 0),
        })

    result = {
        "nodes": nodes,
        "edges": edges,
    }

    if community_map:
        result["communities"] = community_map

    return result


_TYPE_COLOR_MAP = {
    "organization": "#5B8FF9",
    "person": "#5AD8A6",
    "technology": "#F6BD16",
    "product": "#E86452",
    "location": "#6DC8EC",
    "event": "#945FB9",
    "problem": "#FF9845",
    "concept": "#1E9493",
    "proper_noun": "#FF99C3",
    "abbreviation": "#269A99",
}


def _type_color(entity_type: str) -> str:
    """根据实体类型返回颜色"""
    return _TYPE_COLOR_MAP.get(entity_type, "#95DE64")


@graph_bp.route("/<kb_id>/search", methods=["GET"])
@login_required
def search_graph(kb_id):
    """知识图谱检索 - 基于实体匹配和多跳邻居扩展"""
    query = request.args.get("query", "")
    top_k = request.args.get("top_k", 10, type=int)
    max_hops = request.args.get("max_hops", 2, type=int)

    kg = KnowledgeGraph.get_instance()
    results = kg.search(kb_id, query, top_k=top_k, max_hops=max_hops)

    return jsonify({"code": 200, "data": results})


@graph_bp.route("/<kb_id>/stats", methods=["GET"])
@login_required
def graph_stats(kb_id):
    """获取图谱统计信息"""
    kg = KnowledgeGraph.get_instance()
    stats = kg.get_stats(kb_id)
    return jsonify({"code": 200, "data": stats})


@graph_bp.route("/<kb_id>/entities", methods=["GET"])
@login_required
def query_entities(kb_id):
    """
    查询实体节点

    M1.2新增接口 - 支持按类型和名称前缀过滤
    """
    entity_type = request.args.get("type", None)
    name_prefix = request.args.get("name_prefix", None)
    limit = request.args.get("limit", 100, type=int)

    kg = KnowledgeGraph.get_instance()
    entities = kg.query_entities(kb_id, entity_type, name_prefix, limit)

    return jsonify({"code": 200, "data": entities})


@graph_bp.route("/<kb_id>/relations", methods=["GET"])
@login_required
def query_relations(kb_id):
    """
    查询关系边

    M1.2新增接口 - 支持按源实体、目标实体和关系类型过滤
    """
    source_name = request.args.get("source", None)
    target_name = request.args.get("target", None)
    rel_type = request.args.get("type", None)
    limit = request.args.get("limit", 100, type=int)

    kg = KnowledgeGraph.get_instance()
    relations = kg.query_relations(kb_id, source_name, target_name, rel_type, limit)

    return jsonify({"code": 200, "data": relations})


@graph_bp.route("/<kb_id>/build", methods=["POST"])
@login_required
def build_graph(kb_id):
    """
    构建知识图谱

    M1.2新增接口 - 支持全量构建和增量构建
    """
    data = request.get_json(silent=True) or {}
    mode = data.get("mode", "full")
    documents = data.get("documents", [])

    kg = KnowledgeGraph.get_instance()

    if mode == "incremental":
        document = data.get("document", {})
        if not document:
            return jsonify({"code": 400, "message": "增量构建需要提供document参数"}), 400
        stats = kg.build_graph_incremental(kb_id, document)
    else:
        if not documents:
            return jsonify({"code": 400, "message": "全量构建需要提供documents参数"}), 400
        stats = kg.build_graph(kb_id, documents)

    return jsonify({"code": 200, "data": stats})


@graph_bp.route("/<kb_id>/expand", methods=["GET"])
@login_required
def expand_neighbors(kb_id):
    """
    多跳邻居扩展查询

    M1.2新增接口 - 从指定实体出发，沿关系边扩展相关实体
    """
    entity_names = request.args.get("entities", "")
    max_hops = request.args.get("max_hops", 2, type=int)
    limit = request.args.get("limit", 50, type=int)

    if not entity_names:
        return jsonify({"code": 400, "message": "需要提供entities参数"}), 400

    names_set = set(entity_names.split(","))
    kg = KnowledgeGraph.get_instance()

    if kg._neo4j_store and kg._neo4j_store.is_available:
        result = kg._neo4j_store.expand_neighbors(kb_id, names_set, max_hops, limit)
        return jsonify({"code": 200, "data": result})

    graph = kg._graphs.get(kb_id)
    if graph is None:
        return jsonify({"code": 200, "data": {"entities": [], "relations": []}})

    adjacency = graph.get("adjacency", {})
    expanded = kg._expand_neighbors(adjacency, names_set, max_hops)

    entities_data = graph.get("entities", {})
    expanded_entities = []
    for name in list(expanded)[:limit]:
        for key, entity in entities_data.items():
            if entity.get("name") == name:
                expanded_entities.append(entity)
                break

    relations = graph.get("relations", [])
    expanded_relations = [
        r for r in relations
        if r.get("source") in expanded or r.get("target") in expanded
    ]

    return jsonify({
        "code": 200,
        "data": {
            "entities": expanded_entities,
            "relations": expanded_relations,
        },
    })


@graph_bp.route("/<kb_id>/engines", methods=["GET"])
@login_required
def get_engines(kb_id):
    """
    获取图谱引擎信息

    M1.2新增接口 - 返回当前可用的引擎和存储方式
    """
    kg = KnowledgeGraph.get_instance()
    engines = kg.get_available_engines()
    return jsonify({"code": 200, "data": engines})


@graph_bp.route("/<kb_id>/configure", methods=["POST"])
@login_required
def configure_graph(kb_id):
    """
    配置知识图谱引擎

    M1.2新增接口 - 动态切换LLM/规则方案、Neo4j/内存存储
    """
    data = request.get_json(silent=True) or {}

    kg = KnowledgeGraph.get_instance()
    kg.configure(
        use_llm=data.get("use_llm"),
        use_neo4j=data.get("use_neo4j"),
        entity_types=data.get("entity_types"),
        relation_types=data.get("relation_types"),
    )

    engines = kg.get_available_engines()
    return jsonify({"code": 200, "data": engines})


@graph_bp.route("/<kb_id>", methods=["DELETE"])
@login_required
def delete_graph(kb_id):
    """
    删除知识图谱

    M1.2新增接口 - 同时清理内存、JSON文件和Neo4j数据
    M1.3升级 - 同时清理GraphRAG社区数据
    """
    kg = KnowledgeGraph.get_instance()
    kg.delete_graph(kb_id)

    try:
        from app.core.graphrag_engine import GraphRAGEngine
        engine = GraphRAGEngine.get_instance()
        engine.delete_communities(kb_id)
    except Exception as e:
        logger.debug("GraphRAG community deletion skipped: %s", str(e))

    return jsonify({"code": 200, "message": "图谱已删除"})


@graph_bp.route("/<kb_id>/communities", methods=["GET"])
@login_required
def get_communities(kb_id):
    """
    获取GraphRAG社区列表

    M1.3新增接口 - 返回知识图谱的社区检测结果
    """
    try:
        from app.core.graphrag_engine import GraphRAGEngine
        engine = GraphRAGEngine.get_instance()
        communities = engine.get_all_communities(kb_id)
        stats = engine.get_stats(kb_id)
        return jsonify({"code": 200, "data": {"communities": communities, "stats": stats}})
    except Exception as e:
        return jsonify({"code": 500, "message": f"获取社区信息失败: {str(e)}"}), 500


@graph_bp.route("/<kb_id>/communities/detect", methods=["POST"])
@login_required
def detect_communities(kb_id):
    """
    执行GraphRAG社区检测

    M1.3新增接口 - 运行Louvain算法检测社区并生成摘要
    """
    data = request.get_json(silent=True) or {}
    force = data.get("force", False)

    try:
        from app.core.graphrag_engine import GraphRAGEngine
        engine = GraphRAGEngine.get_instance()

        detect_stats = engine.detect_communities(kb_id, force=force)
        summary_stats = engine.generate_summaries(kb_id, force=force)

        return jsonify({
            "code": 200,
            "data": {
                "detection": detect_stats,
                "summaries": summary_stats,
            },
        })
    except Exception as e:
        return jsonify({"code": 500, "message": f"社区检测失败: {str(e)}"}), 500


@graph_bp.route("/<kb_id>/communities/<int:community_id>", methods=["GET"])
@login_required
def get_community_detail(kb_id, community_id):
    """
    获取社区详情

    M1.3新增接口 - 返回社区内的实体、关系和摘要
    """
    try:
        from app.core.graphrag_engine import GraphRAGEngine
        engine = GraphRAGEngine.get_instance()
        detail = engine.get_community_details(kb_id, community_id)
        if detail is None:
            return jsonify({"code": 404, "message": "社区不存在"}), 404
        return jsonify({"code": 200, "data": detail})
    except Exception as e:
        return jsonify({"code": 500, "message": f"获取社区详情失败: {str(e)}"}), 500


@graph_bp.route("/<kb_id>/communities/search", methods=["GET"])
@login_required
def search_communities(kb_id):
    """
    GraphRAG社区检索

    M1.3新增接口 - 基于社区摘要的语义检索
    """
    query = request.args.get("query", "")
    top_k = request.args.get("top_k", 5, type=int)

    if not query:
        return jsonify({"code": 400, "message": "需要提供query参数"}), 400

    try:
        from app.core.graphrag_engine import GraphRAGEngine
        engine = GraphRAGEngine.get_instance()
        results = engine.search_communities(kb_id, query, top_k)
        return jsonify({"code": 200, "data": results})
    except Exception as e:
        return jsonify({"code": 500, "message": f"社区检索失败: {str(e)}"}), 500
