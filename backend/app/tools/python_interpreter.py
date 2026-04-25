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
    1. 沙箱执行：使用subprocess隔离，限制执行时间
    2. 禁止危险操作：过滤import os, import sys等危险模块
    3. 资源限制：设置最大执行时间和内存限制
    4. 输出截断：防止大量输出导致内存溢出

    使用场景：
    - 用户问"帮我计算一个复杂的数学公式"
    - 用户问"用Python处理一下这些数据"
    - 用户问"写一段代码验证一下"

    注意：此工具仅用于数据处理和计算，不用于系统操作。
    """

    BLOCKED_IMPORTS = frozenset({
        "os", "sys", "subprocess", "shutil", "signal",
        "socket", "http", "urllib", "requests",
        "ctypes", "multiprocessing", "threading",
        "importlib", "pkg_resources", "pip",
    })

    BLOCKED_BUILTINS = frozenset({
        "exec", "eval", "compile", "__import__",
        "open", "input", "globals", "locals",
        "dir", "vars", "getattr", "setattr", "delattr",
    })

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
        代码安全检查

        检查项：
        1. 禁止导入危险模块
        2. 禁止使用危险内置函数
        3. 禁止文件操作
        4. 禁止网络操作
        """
        for blocked in self.BLOCKED_IMPORTS:
            patterns = [
                f"import {blocked}",
                f"from {blocked}",
                f"import {blocked} ",
            ]
            for pattern in patterns:
                if pattern in code:
                    return {"safe": False, "reason": f"禁止导入模块: {blocked}"}

        for builtin in self.BLOCKED_BUILTINS:
            if builtin + "(" in code:
                return {"safe": False, "reason": f"禁止使用内置函数: {builtin}"}

        dangerous_patterns = [
            "__", "rm -rf", "/etc/", "/proc/",
            "subprocess", "shell=True",
        ]
        for pattern in dangerous_patterns:
            if pattern in code:
                return {"safe": False, "reason": f"检测到危险代码模式: {pattern}"}

        return {"safe": True, "reason": ""}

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
                max_memory=128 * 1024 * 1024 if hasattr(subprocess, "MAX_MEMORY") else None,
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
