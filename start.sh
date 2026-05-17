#!/usr/bin/env bash
#
# 智能文档助手项目一键启动脚本
# 功能：检查并释放占用端口，启动后端和前端服务
# 用法：./start.sh          (启动)
#       ./start.sh stop     (停止)
#       ./start.sh restart  (重启)
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="${SCRIPT_DIR}/backend"
FRONTEND_DIR="${SCRIPT_DIR}/frontend"

BACKEND_PORT=5000
FRONTEND_PORT=5173
MCP_PORT=${MCP_PORT:-9010}

BACKEND_PID_FILE="${SCRIPT_DIR}/.backend.pid"
FRONTEND_PID_FILE="${SCRIPT_DIR}/.frontend.pid"
MCP_PID_FILE="${SCRIPT_DIR}/.mcp.pid"
CELERY_PID_FILE="${SCRIPT_DIR}/.celery.pid"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log_info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }
log_step()  { echo -e "${CYAN}[STEP]${NC} $*"; }

kill_port() {
    local port=$1
    local pids
    pids=$(lsof -ti :"$port" 2>/dev/null || true)

    if [ -z "$pids" ]; then
        log_info "端口 $port 未被占用"
        return 0
    fi

    log_warn "端口 $port 被占用，正在终止进程: $pids"
    echo "$pids" | xargs kill -9 2>/dev/null || true

    sleep 1

    local remaining
    remaining=$(lsof -ti :"$port" 2>/dev/null || true)
    if [ -n "$remaining" ]; then
        log_error "无法释放端口 $port，请手动处理: kill -9 $remaining"
        return 1
    fi

    log_info "端口 $port 已释放"
}

check_dependencies() {
    log_step "检查依赖..."

    if ! command -v python3 &>/dev/null; then
        log_error "未找到 python3，请先安装 Python 3.10+"
        exit 1
    fi

    if ! command -v node &>/dev/null; then
        log_error "未找到 node，请先安装 Node.js 18+"
        exit 1
    fi

    if [ ! -d "${BACKEND_DIR}/venv" ] && [ ! -d "${BACKEND_DIR}/.venv" ]; then
        log_warn "未检测到 Python 虚拟环境，使用系统 Python"
    fi

    if [ ! -d "${FRONTEND_DIR}/node_modules" ]; then
        log_step "安装前端依赖..."
        cd "${FRONTEND_DIR}" && npm install
    fi

    log_info "依赖检查完成"
}

start_backend() {
    log_step "启动后端服务 (端口: ${BACKEND_PORT})..."
    kill_port "${BACKEND_PORT}"

    local run_mode="${1:-all}"
    if [ "${run_mode}" = "all" ]; then
        kill_port "${MCP_PORT}"
    fi

    cd "${BACKEND_DIR}"

    local python_cmd="python3"
    if [ -d "venv" ]; then
        python_cmd="venv/bin/python"
    elif [ -d ".venv" ]; then
        python_cmd=".venv/bin/python"
    fi

    nohup ${python_cmd} run.py "${run_mode}" > "${SCRIPT_DIR}/backend.log" 2>&1 &
    local pid=$!
    echo "$pid" > "${BACKEND_PID_FILE}"

    local retries=15
    while [ $retries -gt 0 ]; do
        if curl -s "http://localhost:${BACKEND_PORT}/api/monitoring/health" >/dev/null 2>&1; then
            log_info "后端服务启动成功 (PID: ${pid}, 端口: ${BACKEND_PORT}, 模式: ${run_mode})"
            if [ "${run_mode}" = "all" ]; then
                local mcp_retries=10
                while [ $mcp_retries -gt 0 ]; do
                    if lsof -ti :"${MCP_PORT}" >/dev/null 2>&1; then
                        log_info "MCP Server启动成功 (端口: ${MCP_PORT})"
                        return 0
                    fi
                    mcp_retries=$((mcp_retries - 1))
                    sleep 1
                done
                log_warn "MCP Server启动超时，请查看 ${SCRIPT_DIR}/backend.log"
            fi
            return 0
        fi
        retries=$((retries - 1))
        sleep 1
    done

    log_error "后端服务启动超时，请查看 ${SCRIPT_DIR}/backend.log"
    return 1
}

start_celery() {
    log_step "启动Celery Worker..."
    cd "${BACKEND_DIR}"

    local python_cmd="python3"
    if [ -d "venv" ]; then
        python_cmd="venv/bin/python"
    elif [ -d ".venv" ]; then
        python_cmd=".venv/bin/python"
    fi

    rm -f "${SCRIPT_DIR}/celery.log"

    nohup ${python_cmd} -m celery -A app.celery_app:celery worker \
        --loglevel=info \
        --pool=solo \
        --without-heartbeat \
        > "${SCRIPT_DIR}/celery.log" 2>&1 &
    local pid=$!
    echo "$pid" > "${CELERY_PID_FILE}"

    local retries=10
    while [ $retries -gt 0 ]; do
        if grep -q "ready" "${SCRIPT_DIR}/celery.log" 2>/dev/null; then
            log_info "Celery Worker启动成功 (PID: ${pid})"
            return 0
        fi
        retries=$((retries - 1))
        sleep 1
    done

    log_warn "Celery Worker启动超时，请查看 ${SCRIPT_DIR}/celery.log"
    return 0
}

start_mcp() {
    log_step "启动MCP Server (端口: ${MCP_PORT})..."
    kill_port "${MCP_PORT}"

    cd "${BACKEND_DIR}"

    local python_cmd="python3"
    if [ -d "venv" ]; then
        python_cmd="venv/bin/python"
    elif [ -d ".venv" ]; then
        python_cmd=".venv/bin/python"
    fi

    nohup ${python_cmd} run.py mcp > "${SCRIPT_DIR}/mcp.log" 2>&1 &
    local pid=$!
    echo "$pid" > "${MCP_PID_FILE}"

    local retries=15
    while [ $retries -gt 0 ]; do
        if lsof -ti :"${MCP_PORT}" >/dev/null 2>&1; then
            log_info "MCP Server启动成功 (PID: ${pid}, 端口: ${MCP_PORT})"
            return 0
        fi
        retries=$((retries - 1))
        sleep 1
    done

    log_warn "MCP Server启动超时，请查看 ${SCRIPT_DIR}/mcp.log（可能需要配置MCP_API_KEY）"
    return 0
}

start_frontend() {
    log_step "启动前端服务 (端口: ${FRONTEND_PORT})..."
    kill_port "${FRONTEND_PORT}"

    cd "${FRONTEND_DIR}"

    nohup npx vite --host > "${SCRIPT_DIR}/frontend.log" 2>&1 &
    local pid=$!
    echo "$pid" > "${FRONTEND_PID_FILE}"

    local retries=15
    while [ $retries -gt 0 ]; do
        if curl -s "http://localhost:${FRONTEND_PORT}" >/dev/null 2>&1; then
            log_info "前端服务启动成功 (PID: ${pid}, 端口: ${FRONTEND_PORT})"
            return 0
        fi
        retries=$((retries - 1))
        sleep 1
    done

    log_error "前端服务启动超时，请查看 ${SCRIPT_DIR}/frontend.log"
    return 1
}

stop_services() {
    log_step "停止服务..."

    if [ -f "${BACKEND_PID_FILE}" ]; then
        local pid
        pid=$(cat "${BACKEND_PID_FILE}")
        if kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
            log_info "后端进程 (PID: ${pid}) 已停止"
        fi
        rm -f "${BACKEND_PID_FILE}"
    fi

    if [ -f "${MCP_PID_FILE}" ]; then
        local pid
        pid=$(cat "${MCP_PID_FILE}")
        if kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
            log_info "MCP Server进程 (PID: ${pid}) 已停止"
        fi
        rm -f "${MCP_PID_FILE}"
    fi

    if [ -f "${CELERY_PID_FILE}" ]; then
        local pid
        pid=$(cat "${CELERY_PID_FILE}")
        if kill -0 "$pid" 2>/dev/null; then
            kill -- -"$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
            log_info "Celery Worker进程 (PID: ${pid}) 已停止"
        fi
        rm -f "${CELERY_PID_FILE}"
    fi

    if [ -f "${FRONTEND_PID_FILE}" ]; then
        local pid
        pid=$(cat "${FRONTEND_PID_FILE}")
        if kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
            log_info "前端进程 (PID: ${pid}) 已停止"
        fi
        rm -f "${FRONTEND_PID_FILE}"
    fi

    kill_port "${BACKEND_PORT}"
    kill_port "${MCP_PORT}"
    kill_port "${FRONTEND_PORT}"

    pkill -f "celery.*worker" 2>/dev/null || true

    log_info "所有服务已停止"
}

show_status() {
    echo ""
    echo "========================================="
    echo "  智能文档助手 - 服务状态"
    echo "========================================="

    local backend_ok=false
    local frontend_ok=false
    local mcp_ok=false
    local celery_ok=false

    if curl -s "http://localhost:${BACKEND_PORT}/api/monitoring/health" >/dev/null 2>&1; then
        echo -e "  后端服务:  ${GREEN}运行中${NC}  http://localhost:${BACKEND_PORT}"
        backend_ok=true
    else
        echo -e "  后端服务:  ${RED}未运行${NC}"
    fi

    if [ -f "${CELERY_PID_FILE}" ] && kill -0 "$(cat "${CELERY_PID_FILE}")" 2>/dev/null; then
        echo -e "  Celery Worker: ${GREEN}运行中${NC}  (PID: $(cat "${CELERY_PID_FILE}"))"
        celery_ok=true
    else
        echo -e "  Celery Worker: ${RED}未运行${NC}"
    fi

    if lsof -ti :"${MCP_PORT}" >/dev/null 2>&1; then
        echo -e "  MCP Server: ${GREEN}运行中${NC}  http://localhost:${MCP_PORT}"
        mcp_ok=true
    else
        echo -e "  MCP Server: ${RED}未运行${NC}"
    fi

    if curl -s "http://localhost:${FRONTEND_PORT}" >/dev/null 2>&1; then
        echo -e "  前端服务:  ${GREEN}运行中${NC}  http://localhost:${FRONTEND_PORT}"
        frontend_ok=true
    else
        echo -e "  前端服务:  ${RED}未运行${NC}"
    fi

    echo "========================================="

    if $backend_ok && $frontend_ok; then
        echo ""
        log_info "访问地址: http://localhost:${FRONTEND_PORT}"
    fi
    echo ""
}

start_all() {
    echo ""
    echo "========================================="
    echo "  智能文档助手 - 启动中"
    echo "========================================="
    echo ""

    check_dependencies
    start_backend "$@"
    start_celery
    start_frontend

    echo ""
    show_status

    tail_logs
}

tail_logs() {
    local log_file="${SCRIPT_DIR}/backend.log"

    if [ ! -f "$log_file" ]; then
        log_warn "后端日志文件不存在: $log_file"
        return
    fi

    echo ""
    echo -e "${CYAN}=========================================${NC}"
    echo -e "${CYAN}  实时日志 (Ctrl+C 退出日志，服务继续运行)${NC}"
    echo -e "${CYAN}  查看其他日志: tail -f ${SCRIPT_DIR}/mcp.log${NC}"
    echo -e "${CYAN}  停止所有服务: ./start.sh stop${NC}"
    echo -e "${CYAN}=========================================${NC}"
    echo ""

    tail -f "$log_file" 2>/dev/null || true
}

case "${1:-}" in
    stop)
        stop_services
        ;;
    restart)
        stop_services
        sleep 2
        start_all "$@"
        ;;
    status)
        show_status
        ;;
    mcp)
        check_dependencies
        start_mcp
        ;;
    *)
        start_all "$@"
        ;;
esac
