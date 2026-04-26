"""
工作流引擎 - 执行工作流图中的节点序列

执行策略：
    1. 从Start节点开始，按Edge连接关系逐步执行
    2. 条件节点根据条件表达式选择分支
    3. 每个节点执行结果传递给下游节点
    4. 执行过程记录完整日志，便于调试和审计

节点执行器注册机制：
    每种节点类型对应一个执行器函数，通过NODE_EXECUTORS字典注册。
    新增节点类型只需添加执行器函数并注册即可，无需修改引擎核心逻辑。
"""

import json
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class WorkflowEngine:
    """
    工作流执行引擎

    职责：
    1. 解析工作流图数据（节点+边）
    2. 按拓扑顺序执行节点
    3. 管理节点间的数据传递
    4. 处理条件分支
    5. 记录执行日志
    """

    NODE_EXECUTORS = {}

    @classmethod
    def register_executor(cls, node_type: str):
        """节点执行器注册装饰器"""
        def decorator(fn):
            cls.NODE_EXECUTORS[node_type] = fn
            return fn
        return decorator

    @classmethod
    def execute(cls, graph_data: Dict, input_data: Dict = None) -> Dict:
        """
        执行工作流

        Args:
            graph_data: 工作流图数据，包含nodes和edges
            input_data: 工作流输入数据

        Returns:
            执行结果，包含output、log、status等
        """
        nodes = graph_data.get("nodes", [])
        edges = graph_data.get("edges", [])

        if not nodes:
            return {"status": "error", "error": "工作流中没有节点", "output": {}}

        node_map = {n["id"]: n for n in nodes}
        adjacency = cls._build_adjacency(edges)
        execution_order = cls._topological_sort(nodes, adjacency)

        if execution_order is None:
            return {"status": "error", "error": "工作流中存在循环依赖", "output": {}}

        context = {"input": input_data or {}, "node_outputs": {}, "log": [], "skipped_nodes": set()}
        output = {}

        for node_id in execution_order:
            if node_id in context["skipped_nodes"]:
                continue

            node = node_map[node_id]
            node_type = node.get("type", "default")
            node_data = node.get("data", {})

            upstream_data = cls._collect_upstream_data(
                node_id, edges, context["node_outputs"]
            )

            start_time = time.time()
            try:
                executor = cls.NODE_EXECUTORS.get(node_type, cls._execute_default)
                result = executor(node_data, upstream_data, context)

                context["node_outputs"][node_id] = result
                elapsed = round((time.time() - start_time) * 1000, 2)

                context["log"].append({
                    "node_id": node_id,
                    "node_type": node_type,
                    "status": "success",
                    "elapsed_ms": elapsed,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })

                if node_type == "condition" and "branch" in result:
                    cls._apply_condition_branch(
                        node_id, result["branch"], edges, adjacency, context["skipped_nodes"]
                    )

                if node_type == "end":
                    output = result

            except Exception as e:
                elapsed = round((time.time() - start_time) * 1000, 2)
                context["log"].append({
                    "node_id": node_id,
                    "node_type": node_type,
                    "status": "error",
                    "error": str(e),
                    "elapsed_ms": elapsed,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
                logger.error("Workflow node %s execution failed: %s", node_id, str(e))
                return {
                    "status": "error",
                    "error": f"节点 {node_data.get('label', node_id)} 执行失败: {str(e)}",
                    "output": output,
                    "log": context["log"],
                }

        return {
            "status": "success",
            "output": output,
            "log": context["log"],
        }

    @staticmethod
    def _build_adjacency(edges: List[Dict]) -> Dict[str, List[str]]:
        """构建邻接表"""
        adj = {}
        for edge in edges:
            source = edge.get("source")
            target = edge.get("target")
            if source and target:
                adj.setdefault(source, []).append(target)
        return adj

    @staticmethod
    def _topological_sort(nodes: List[Dict], adjacency: Dict) -> Optional[List[str]]:
        """
        拓扑排序 - 确定节点执行顺序

        使用Kahn算法，检测循环依赖。
        """
        node_ids = [n["id"] for n in nodes]
        in_degree = {nid: 0 for nid in node_ids}

        for source, targets in adjacency.items():
            for target in targets:
                if target in in_degree:
                    in_degree[target] += 1

        queue = [nid for nid, deg in in_degree.items() if deg == 0]
        result = []

        while queue:
            current = queue.pop(0)
            result.append(current)
            for neighbor in adjacency.get(current, []):
                if neighbor in in_degree:
                    in_degree[neighbor] -= 1
                    if in_degree[neighbor] == 0:
                        queue.append(neighbor)

        if len(result) != len(node_ids):
            return None

        return result

    @staticmethod
    def _collect_upstream_data(
        node_id: str, edges: List[Dict], node_outputs: Dict
    ) -> Dict:
        """收集上游节点的输出数据"""
        upstream = {}
        for edge in edges:
            if edge.get("target") == node_id:
                source_id = edge.get("source")
                source_output = node_outputs.get(source_id, {})
                source_handle = edge.get("sourceHandle", "default")
                upstream[source_handle] = source_output
        return upstream

    @staticmethod
    def _apply_condition_branch(
        condition_node_id: str,
        selected_branch: str,
        edges: List[Dict],
        adjacency: Dict,
        skipped_nodes: set,
    ):
        """
        根据条件节点的分支选择结果，将未选中分支上的节点标记为跳过

        条件节点的每条出边通过sourceHandle标识分支（如true/false），
        未被选中分支上的下游节点及其所有后续节点都应跳过执行。
        """
        branch_edges = {}
        for edge in edges:
            if edge.get("source") == condition_node_id:
                handle = edge.get("sourceHandle", "default")
                branch_edges[handle] = edge.get("target")

        for branch_name, target_node_id in branch_edges.items():
            if branch_name != selected_branch:
                nodes_to_skip = set()
                queue = [target_node_id]
                while queue:
                    current = queue.pop(0)
                    if current not in nodes_to_skip:
                        nodes_to_skip.add(current)
                        for neighbor in adjacency.get(current, []):
                            queue.append(neighbor)
                skipped_nodes.update(nodes_to_skip)

    @staticmethod
    def _execute_default(node_data: Dict, upstream_data: Dict, context: Dict) -> Dict:
        """默认节点执行器 - 直接传递上游数据"""
        if upstream_data:
            first_value = next(iter(upstream_data.values()), {})
            return first_value if isinstance(first_value, dict) else {"data": first_value}
        return {}


@WorkflowEngine.register_executor("start")
def _execute_start(node_data: Dict, upstream_data: Dict, context: Dict) -> Dict:
    """起始节点 - 将工作流输入传递到下游"""
    return context.get("input", {})


@WorkflowEngine.register_executor("end")
def _execute_end(node_data: Dict, upstream_data: Dict, context: Dict) -> Dict:
    """结束节点 - 汇聚上游数据作为最终输出"""
    if upstream_data:
        return next(iter(upstream_data.values()), {})
    return {}


@WorkflowEngine.register_executor("llm")
def _execute_llm(node_data: Dict, upstream_data: Dict, context: Dict) -> Dict:
    """
    LLM调用节点 - 调用大语言模型生成回答

    节点配置：
    - prompt_template: 提示词模板，支持{{变量}}占位符
    - model: 使用的模型名称
    - temperature: 生成温度
    - max_tokens: 最大生成Token数
    """
    from app.core.llm_client import LLMClient

    prompt_template = node_data.get("prompt_template", "{{input}}")
    model = node_data.get("model", "")
    temperature = float(node_data.get("temperature", 0.7))
    max_tokens = int(node_data.get("max_tokens", 2000))

    merged_context = {}
    for v in upstream_data.values():
        if isinstance(v, dict):
            merged_context.update(v)

    prompt = prompt_template
    for key, value in merged_context.items():
        prompt = prompt.replace(f"{{{{{key}}}}}", str(value))

    llm = LLMClient.get_instance()
    result = llm.chat(
        messages=[{"role": "user", "content": prompt}],
        model=model or None,
        temperature=temperature,
        max_tokens=max_tokens,
    )

    return {
        "answer": result.get("content", ""),
        "model": result.get("model", model),
        "tokens": result.get("total_tokens", 0),
    }


@WorkflowEngine.register_executor("retrieval")
def _execute_retrieval(node_data: Dict, upstream_data: Dict, context: Dict) -> Dict:
    """
    知识检索节点 - 从知识库检索相关文档

    节点配置：
    - knowledge_base_id: 知识库ID
    - top_k: 返回结果数
    - score_threshold: 相似度阈值
    """
    from app.core.smart_router import SmartRouter

    query = ""
    for v in upstream_data.values():
        if isinstance(v, dict):
            query = v.get("query", v.get("question", v.get("input", "")))
        elif isinstance(v, str):
            query = v
        if query:
            break

    if not query:
        return {"documents": [], "query": ""}

    kb_id = node_data.get("knowledge_base_id")
    top_k = int(node_data.get("top_k", 5))
    score_threshold = float(node_data.get("score_threshold", 0.5))

    try:
        router = SmartRouter.get_instance()
        result = router.route(query)

        documents = []
        if result.get("retrieved_docs"):
            for doc in result["retrieved_docs"][:top_k]:
                score = doc.get("score", 0)
                if score >= score_threshold:
                    documents.append({
                        "content": doc.get("content", ""),
                        "score": score,
                        "metadata": doc.get("metadata", {}),
                    })

        return {"documents": documents, "query": query}
    except Exception as e:
        logger.error("Retrieval node failed: %s", str(e))
        return {"documents": [], "query": query, "error": str(e)}


@WorkflowEngine.register_executor("condition")
def _execute_condition(node_data: Dict, upstream_data: Dict, context: Dict) -> Dict:
    """
    条件分支节点 - 根据条件选择执行路径

    节点配置：
    - conditions: 条件列表，每项包含field、operator、value
    - default_branch: 默认分支标识

    条件运算符：eq/neq/gt/lt/gte/lte/contains/startswith
    """
    conditions = node_data.get("conditions", [])

    merged_data = {}
    for v in upstream_data.values():
        if isinstance(v, dict):
            merged_data.update(v)

    for condition in conditions:
        field = condition.get("field", "")
        operator = condition.get("operator", "eq")
        expected = condition.get("value", "")
        branch = condition.get("branch", "default")

        actual = merged_data
        for key in field.split("."):
            if isinstance(actual, dict):
                actual = actual.get(key, "")
            else:
                actual = ""
                break

        if _evaluate_condition(actual, operator, expected):
            return {"branch": branch, "data": merged_data}

    return {"branch": node_data.get("default_branch", "default"), "data": merged_data}


def _evaluate_condition(actual, operator: str, expected) -> bool:
    """评估条件表达式"""
    try:
        if operator == "eq":
            return str(actual) == str(expected)
        elif operator == "neq":
            return str(actual) != str(expected)
        elif operator == "gt":
            return float(actual) > float(expected)
        elif operator == "lt":
            return float(actual) < float(expected)
        elif operator == "gte":
            return float(actual) >= float(expected)
        elif operator == "lte":
            return float(actual) <= float(expected)
        elif operator == "contains":
            return str(expected) in str(actual)
        elif operator == "startswith":
            return str(actual).startswith(str(expected))
    except (ValueError, TypeError):
        return False
    return False


@WorkflowEngine.register_executor("transform")
def _execute_transform(node_data: Dict, upstream_data: Dict, context: Dict) -> Dict:
    """
    数据转换节点 - 对上游数据进行格式转换

    节点配置：
    - transform_type: 转换类型（merge/extract/template）
    - fields: 提取字段列表（extract模式）
    - template: 输出模板（template模式）
    """
    transform_type = node_data.get("transform_type", "merge")

    merged_data = {}
    for v in upstream_data.values():
        if isinstance(v, dict):
            merged_data.update(v)

    if transform_type == "extract":
        fields = node_data.get("fields", [])
        return {f: merged_data.get(f, "") for f in fields}

    elif transform_type == "template":
        template = node_data.get("template", "")
        for key, value in merged_data.items():
            template = template.replace(f"{{{{{key}}}}}", str(value))
        return {"output": template}

    return merged_data
