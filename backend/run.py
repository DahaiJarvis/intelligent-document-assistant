import sys
from pathlib import Path

from dotenv import load_dotenv

_env_file = Path(__file__).resolve().parent.parent / ".env"
if _env_file.exists():
    load_dotenv(_env_file)

from app import create_app


def run_api():
    """启动Flask REST API服务"""
    app = create_app()
    app.run(host="0.0.0.0", port=5000, debug=True)


def run_mcp():
    """启动MCP Server（SSE传输模式）"""
    from app.mcp_server import mcp, init_mcp_server

    init_mcp_server()
    mcp.run(transport="sse")


def run_all():
    """同时启动Flask API和MCP Server

    MCP Server在守护线程中运行，主线程运行Flask API。
    """
    import threading

    app = create_app()
    from app.mcp_server import mcp, init_mcp_server

    init_mcp_server()
    mcp_thread = threading.Thread(
        target=mcp.run,
        kwargs={"transport": "sse"},
        daemon=True,
    )
    mcp_thread.start()

    app.run(host="0.0.0.0", port=5000, debug=True)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "api"

    if mode == "mcp":
        run_mcp()
    elif mode == "all":
        run_all()
    else:
        run_api()
