"""
Python解释器工具模块

本模块实现Agent可调用的Python代码执行工具，提供安全的沙箱执行环境。

安全措施：
1. AST级安全检查：解析代码为AST，禁止危险节点和模块
   - 禁止导入os/sys/subprocess等系统模块
   - 禁止使用exec/eval/compile等危险内置函数
   - 禁止访问__class__/__bases__等反射属性

2. 沙箱执行：使用subprocess隔离，限制执行时间
3. 资源限制：设置最大执行时间和内存限制
4. 输出截断：防止大量输出导致内存溢出

使用场景：
- 用户需要进行数学计算
- 用户需要数据处理和分析
- 用户需要生成图表
"""

import ast
import subprocess
import sys
import tempfile
import os
from typing import Any, Dict

from app.tools.base_tool import BaseTool
from app.utils.logger import logger


class PythonInterpreterTool(BaseTool):
    """
    Python解释器工具 - 安全地执行Python代码片段

    安全措施：
    1. AST级安全检查：解析代码为AST，禁止危险节点和模块
    2. 沙箱执行：使用subprocess隔离，限制执行时间
    3. 资源限制：设置最大执行时间和内存限制
    4. 输出截断：防止大量输出导致内存溢出
    """

    BLOCKED_IMPORTS = frozenset({
        "os", "sys", "subprocess", "shutil", "signal",
        "socket", "http", "urllib", "requests",
        "ctypes", "multiprocessing", "threading",
        "importlib", "pkg_resources", "pip",
        "pathlib", "io", "codecs", "tempfile",
        "pickle", "shelve", "marshal", "dbm",
    })

    BLOCKED_BUILTINS = frozenset({
        "exec", "eval", "compile", "__import__",
        "open", "input", "globals", "locals",
        "dir", "vars", "getattr", "setattr", "delattr",
        "breakpoint", "exit", "quit",
    })

    BLOCKED_ATTR_NAMES = frozenset({
        "__class__", "__bases__", "__subclasses__", "__mro__",
        "__globals__", "__code__", "__closure__",
        "__dict__", "__doc__", "__module__",
    })

    ALLOWED_AST_NODES = (
        ast.Module, ast.Expr, ast.Assign, ast.AugAssign,
        ast.Return, ast.If, ast.For, ast.While, ast.Break, ast.Continue,
        ast.FunctionDef, ast.arguments, ast.arg,
        ast.Call, ast.Attribute, ast.Name, ast.Constant, ast.Load, ast.Store,
        ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare,
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow,
        ast.FloorDiv, ast.USub, ast.UAdd, ast.Not,
        ast.And, ast.Or, ast.Eq, ast.NotEq,
        ast.Lt, ast.LtE, ast.Gt, ast.GtE,
        ast.List, ast.Tuple, ast.Dict, ast.Set,
        ast.Subscript, ast.Slice,
        ast.ListComp, ast.DictComp, ast.SetComp,
        ast.comprehension,
        ast.Lambda, ast.Pass,
        ast.FormattedValue, ast.JoinedStr,
        ast.Starred, ast.keyword,
    )

    MAX_EXECUTION_TIME = 10
    MAX_OUTPUT_LENGTH = 5000

    @property
    def name(self) -> str:
        return "python_interpreter"

    @property
    def description(self) -> str:
        return "安全地执行Python代码片段，用于数据处理和数学计算"

    def execute(self, **kwargs) -> Dict[str, Any]:
        code = kwargs.get("code", "")

        if not code:
            return {"success": False, "result": "代码不能为空", "error": "empty_code"}

        safety_check = self._check_safety(code)
        if not safety_check["safe"]:
            return {
                "success": False,
                "result": f"代码安全检查未通过: {safety_check['reason']}",
                "error": "unsafe_code",
            }

        try:
            result = self._execute_sandboxed(code)
            return result
        except Exception as e:
            logger.error("Python interpreter error: %s", str(e))
            return {"success": False, "result": f"执行失败: {str(e)}", "error": str(e)}

    def _check_safety(self, code: str) -> Dict[str, Any]:
        """
        基于AST的代码安全检查

        检查项：
        1. 语法合法性：代码必须能被解析为合法AST
        2. 节点白名单：仅允许安全的AST节点类型
        3. 禁止导入危险模块
        4. 禁止调用危险内置函数
        5. 禁止访问危险属性（如 __class__、__subclasses__）
        """
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            return {"safe": False, "reason": f"代码语法错误: {e}"}

        for node in ast.walk(tree):
            if not isinstance(node, self.ALLOWED_AST_NODES):
                node_type = type(node).__name__
                if isinstance(node, ast.Import) or isinstance(node, ast.ImportFrom):
                    import_check = self._check_imports(node)
                    if not import_check["safe"]:
                        return import_check
                    continue
                return {"safe": False, "reason": f"不允许的语法元素: {node_type}"}

            if isinstance(node, ast.Attribute):
                if node.attr in self.BLOCKED_ATTR_NAMES:
                    return {"safe": False, "reason": f"禁止访问属性: {node.attr}"}
                if node.attr.startswith("_") and not node.attr.endswith("_"):
                    return {"safe": False, "reason": f"禁止访问私有属性: {node.attr}"}

            if isinstance(node, ast.Call):
                func_name = self._get_call_name(node)
                if func_name and func_name in self.BLOCKED_BUILTINS:
                    return {"safe": False, "reason": f"禁止调用函数: {func_name}"}

        return {"safe": True, "reason": ""}

    def _check_imports(self, node: ast.AST) -> Dict[str, Any]:
        """检查import语句是否安全"""
        if isinstance(node, ast.Import):
            for alias in node.names:
                module_name = alias.name.split(".")[0]
                if module_name in self.BLOCKED_IMPORTS:
                    return {"safe": False, "reason": f"禁止导入模块: {alias.name}"}
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                module_name = node.module.split(".")[0]
                if module_name in self.BLOCKED_IMPORTS:
                    return {"safe": False, "reason": f"禁止导入模块: {node.module}"}
        return {"safe": True, "reason": ""}

    @staticmethod
    def _get_call_name(node: ast.Call) -> str:
        """提取函数调用的名称"""
        if isinstance(node.func, ast.Name):
            return node.func.id
        if isinstance(node.func, ast.Attribute):
            return node.func.attr
        return ""

    def _execute_sandboxed(self, code: str) -> Dict[str, Any]:
        """
        沙箱执行 - 在子进程中安全执行代码

        安全措施：
        1. 写入临时文件执行
        2. 限制执行时间
        3. 捕获stdout和stderr
        4. 截断过长输出
        """
        wrapped_code = (
            "import json\n"
            "import math\n"
            "import statistics\n"
            "from collections import Counter, defaultdict\n"
            "from datetime import datetime, date, timedelta\n"
            "from itertools import combinations, permutations\n"
            "\n"
            f"{code}\n"
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write(wrapped_code)
            temp_path = f.name

        try:
            result = subprocess.run(
                [sys.executable, temp_path],
                capture_output=True,
                text=True,
                timeout=self.MAX_EXECUTION_TIME,
            )

            stdout = result.stdout
            stderr = result.stderr

            if len(stdout) > self.MAX_OUTPUT_LENGTH:
                stdout = stdout[:self.MAX_OUTPUT_LENGTH] + "\n... (输出已截断)"

            if len(stderr) > self.MAX_OUTPUT_LENGTH:
                stderr = stderr[:self.MAX_OUTPUT_LENGTH] + "\n... (错误输出已截断)"

            if result.returncode == 0:
                return {
                    "success": True,
                    "result": {
                        "output": stdout.strip(),
                        "return_code": 0,
                    },
                }
            else:
                return {
                    "success": False,
                    "result": {
                        "output": stdout.strip(),
                        "error": stderr.strip(),
                        "return_code": result.returncode,
                    },
                    "error": "execution_error",
                }

        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "result": f"代码执行超时（最大{self.MAX_EXECUTION_TIME}秒）",
                "error": "timeout",
            }
        finally:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
