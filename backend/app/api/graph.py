from flask import Blueprint, jsonify, request

from app.security.auth import login_required
from app.core.knowledge_graph import KnowledgeGraph

graph_bp = Blueprint("graph", __name__, url_prefix="/api/graph")


@graph_bp.route("/<kb_id>", methods=["GET"])
@login_required
def get_graph(kb_id):
    """
    获取知识图谱数据 - 用于前端可视化

    返回格式兼容 ECharts graph 图表：
    - nodes: 节点列表 [{name, category, value}]
    - links: 边列表 [{source, target, value}]
    - categories: 分类列表 [{name}]
    """
    kg = KnowledgeGraph.get_instance()
    graph = kg._graphs.get(kb_id)

    if graph is None:
        return jsonify({
            "code": 200,
            "data": {"nodes": [], "links": [], "categories": []},
        })

    entities = graph.get("entities", {})
    relations = graph.get("relations", {})

    type_set = set()
    for entity in entities.values():
        type_set.add(entity.get("type", "unknown"))

    categories = [{"name": t} for t in sorted(type_set)]
    type_index = {cat["name"]: i for i, cat in enumerate(categories)}

    nodes = []
    for name, entity in entities.items():
        nodes.append({
            "name": name,
            "category": type_index.get(entity.get("type", "unknown"), 0),
            "value": len(entity.get("doc_ids", [])),
            "symbolSize": min(10 + len(entity.get("doc_ids", [])) * 5, 60),
        })

    links = []
    for rel in relations:
        links.append({
            "source": rel.get("source", ""),
            "target": rel.get("target", ""),
            "value": rel.get("type", ""),
        })

    return jsonify({
        "code": 200,
        "data": {
            "nodes": nodes,
            "links": links,
            "categories": categories,
        },
    })


@graph_bp.route("/<kb_id>/search", methods=["GET"])
@login_required
def search_graph(kb_id):
    query = request.args.get("query", "")
    top_k = request.args.get("top_k", 10, type=int)

    kg = KnowledgeGraph.get_instance()
    results = kg.search(kb_id, query, top_k=top_k)

    return jsonify({"code": 200, "data": results})


@graph_bp.route("/<kb_id>/stats", methods=["GET"])
@login_required
def graph_stats(kb_id):
    kg = KnowledgeGraph.get_instance()
    graph = kg._graphs.get(kb_id)

    if graph is None:
        return jsonify({"code": 200, "data": {"entity_count": 0, "relation_count": 0}})

    entities = graph.get("entities", {})
    relations = graph.get("relations", [])

    type_counts = {}
    for entity in entities.values():
        t = entity.get("type", "unknown")
        type_counts[t] = type_counts.get(t, 0) + 1

    return jsonify({
        "code": 200,
        "data": {
            "entity_count": len(entities),
            "relation_count": len(relations),
            "type_distribution": type_counts,
        },
    })
