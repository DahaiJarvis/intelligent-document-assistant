#!/usr/bin/env python3
"""运行spec1测试并输出结果到文件"""
import subprocess
import sys
import os

backend_dir = os.path.dirname(os.path.abspath(__file__))
result_file = os.path.join(backend_dir, "spec1_test_output.txt")

env = os.environ.copy()
env["PYTHONPATH"] = backend_dir

result = subprocess.run(
    [sys.executable, "-m", "pytest", "tests/spec1/", "-v", "--tb=short", "--no-header"],
    capture_output=True,
    text=True,
    cwd=backend_dir,
    env=env,
    timeout=300
)

with open(result_file, "w", encoding="utf-8") as f:
    f.write("=== STDOUT ===\n")
    f.write(result.stdout)
    f.write("\n=== STDERR ===\n")
    f.write(result.stderr)
    f.write(f"\n=== Return Code: {result.returncode} ===\n")

print(f"Results written to {result_file}")
print(f"Return code: {result.returncode}")
