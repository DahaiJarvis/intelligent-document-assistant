# Intelligent Document Assistant - 智能文档助手

融合向量检索、BM25、知识图谱与GraphRAG四路检索的RAG智能问答系统，通过三级意图识别将LLM调用率降至约10%，实现检索增强与Agent工具调用的自动路由。

## 核心特性

- **四路深度融合检索**：向量检索 + BM25关键词 + 知识图谱 + GraphRAG社区检索，RRF融合排序 + BGE-Reranker重排序
- **智能路由与意图识别**：上下文与否定模式 -> 关键词与语义模式 -> LLM语义理解三级递进识别，自动路由至RAG问答/Agent工具调用/闲聊
- **ReAct Agent推理**：基于LangGraph的Thought-Plan-Act-Observe推理循环，支持快速路径与深度推理双模式
- **Prompt模板管理与版本控制**：YAML模板热加载、版本自动递增、指定版本回滚、单模板热重载，变更持久化至磁盘
- **知识图谱与GraphRAG**：LLM驱动实体关系抽取，Neo4j持久化，Louvain社区检测 + LLM社区摘要
- **质量评估Pipeline**：关键词检测 -> 安全审查 -> 语义相似度 -> LLM-as-Judge四级评估，五维度评分
- **熔断降级与多级缓存**：熔断器 + 降级管理器实现Milvus/Neo4j故障自动切换，L1内存 + L2 Redis两级缓存
- **MCP Server**：基于FastMCP的SSE接入，支持API Key认证，供外部Agent调用
- **安全防护**：JWT(RS256)认证、RBAC权限、CSRF/XSS防护、Prompt注入检测、内容安全审查

## 技术栈

### 后端

| 技术 | 用途 |
|------|------|
| Python 3.12+ | 主开发语言 |
| Flask 3.0+ | Web框架，REST API |
| SQLAlchemy 2.0+ | ORM，数据库操作 |
| Celery 5.3+ | 异步任务队列 |
| Redis 5.0+ | 缓存、事件总线、Celery Broker |
| PostgreSQL / SQLite | 生产/开发数据库 |
| Milvus 2.3+ / ChromaDB | 分布式/轻量级向量数据库 |
| Neo4j 5.0+ | 图数据库，知识图谱存储 |
| LangGraph | Agent状态图执行框架 |
| BGE-M3 / BGE-Reranker | 本地嵌入模型、重排序模型 |
| Gunicorn | WSGI生产服务器 |
| OpenTelemetry + Prometheus | 分布式追踪与指标采集 |
| MCP SDK | MCP Server实现 |

### 前端

| 技术 | 用途 |
|------|------|
| Vue 3.4+ | 前端框架 |
| Vite 5.0+ | 构建工具 |
| Element Plus 2.5+ | UI组件库 |
| Pinia 2.1+ | 状态管理 |
| ECharts 6.0+ | 数据可视化 |
| @vue-flow | 工作流可视化编辑 |
| @antv/g6 | 知识图谱可视化 |

### LLM供应商

| 供应商 | 模型 | 用途 |
|--------|------|------|
| DashScope (阿里云) | qwen-plus | 主LLM供应商 |
| OpenAI | gpt-4 | 备选供应商 |
| Claude | claude-3-sonnet | 备选供应商 |
| Ollama | qwen2 | 本地部署供应商 |

## 项目结构

```
intelligent-document-assistant/
├── backend/                          # 后端代码
│   ├── app/
│   │   ├── api/                      # API蓝图 (13个)
│   │   │   ├── admin.py              # 系统管理API
│   │   │   ├── auth.py               # 认证授权API
│   │   │   ├── evaluation.py         # 质量评估API
│   │   │   ├── graph.py              # 知识图谱API
│   │   │   ├── knowledge_base.py     # 知识库管理API
│   │   │   ├── monitoring.py         # 监控告警API
│   │   │   ├── multimodal.py         # 多模态处理API
│   │   │   ├── prompts.py            # Prompt模板管理API
│   │   │   ├── qa.py                 # 智能问答API
│   │   │   ├── quality_review.py     # 质量审核API
│   │   │   ├── user.py               # 用户管理API
│   │   │   └── workflow.py           # 工作流编排API
│   │   ├── core/                     # 核心引擎层 (50+模块)
│   │   │   ├── agent_graph.py        # Agent推理图 (ReAct)
│   │   │   ├── smart_router.py       # 智能路由器
│   │   │   ├── intent_detector.py    # 意图识别器 (三级递进)
│   │   │   ├── prompt_manager.py     # Prompt模板管理 (版本控制)
│   │   │   ├── deep_fusion_retriever.py  # 深度融合检索器
│   │   │   ├── vector_store.py       # 向量存储 (Milvus/ChromaDB)
│   │   │   ├── milvus_store.py       # Milvus向量库封装
│   │   │   ├── bm25_index.py         # BM25索引
│   │   │   ├── knowledge_graph.py    # 知识图谱引擎
│   │   │   ├── neo4j_store.py        # Neo4j图数据库封装
│   │   │   ├── graphrag_engine.py    # GraphRAG社区检测引擎
│   │   │   ├── llm_client.py         # LLM统一客户端
│   │   │   ├── embedding_manager.py  # 向量化管理器
│   │   │   ├── query_rewriter.py     # 查询改写器
│   │   │   ├── result_reranker.py    # 智能重排序器
│   │   │   ├── quality_evaluator.py  # 质量评估器
│   │   │   ├── ragas_evaluator.py    # RAGAS评估框架
│   │   │   ├── circuit_breaker.py    # 熔断器
│   │   │   ├── degradation_manager.py # 降级管理器
│   │   │   ├── retrieval_cache.py    # 多级检索缓存
│   │   │   ├── event_bus.py          # 事件总线
│   │   │   ├── metrics.py            # Prometheus指标
│   │   │   ├── tracing.py            # OpenTelemetry追踪
│   │   │   ├── alert_manager.py      # 告警管理器
│   │   │   ├── multimodal_service.py # 多模态服务
│   │   │   ├── audio_service.py      # 音频处理服务
│   │   │   ├── workflow_engine.py    # 工作流引擎
│   │   │   ├── encryption_service.py # 加密服务
│   │   │   ├── compliance_audit.py   # 合规审计
│   │   │   ├── accuracy_tracker.py   # 准确性追踪器
│   │   │   ├── adaptive_weight_learner.py  # 自适应权重学习
│   │   │   ├── answer_verifier.py    # 答案验证器
│   │   │   ├── document_processor.py # 文档处理器
│   │   │   ├── long_doc_processor.py # 长文档处理器
│   │   │   ├── incremental_index_updater.py # 增量索引更新
│   │   │   └── retrieval_strategies/ # 检索策略模块
│   │   ├── mcp_server/               # MCP Server
│   │   │   ├── server.py             # MCP服务主入口
│   │   │   ├── auth.py               # MCP认证模块
│   │   │   └── tools/                # MCP工具集 (6个)
│   │   │       ├── document.py       # 文档处理工具
│   │   │       ├── kb.py             # 知识库管理工具
│   │   │       ├── knowledge.py      # 知识检索工具
│   │   │       ├── multimodal.py     # 多模态处理工具
│   │   │       ├── report.py         # 报告生成工具
│   │   │       └── search.py         # 搜索工具
│   │   ├── middleware/               # 中间件
│   │   ├── models/                   # 数据模型
│   │   ├── prompts/                  # Prompt模板 (YAML)
│   │   │   ├── agent/                # Agent相关模板
│   │   │   ├── document/             # 文档处理模板
│   │   │   ├── evaluation/           # 评估模板
│   │   │   ├── knowledge_graph/      # 知识图谱模板
│   │   │   ├── query_rewrite/        # 查询改写模板
│   │   │   ├── rag/                  # RAG模板
│   │   │   └── rerank/               # 重排序模板
│   │   ├── security/                 # 安全模块
│   │   │   ├── auth.py               # 认证模块
│   │   │   ├── content_safety.py     # 内容安全
│   │   │   ├── csrf.py               # CSRF防护
│   │   │   ├── injection_defense.py  # 注入防御
│   │   │   ├── prompt_injection.py   # Prompt注入检测
│   │   │   ├── sensitive_filter.py   # 敏感信息过滤
│   │   │   └── xss_protection.py     # XSS防护
│   │   ├── services/                 # 业务服务层
│   │   ├── tools/                    # Agent工具实现
│   │   │   ├── base_tool.py          # 工具基类
│   │   │   ├── knowledge_search.py   # 知识检索工具
│   │   │   ├── web_search.py         # 网络搜索工具
│   │   │   ├── crm_tool.py           # CRM/OA工具
│   │   │   ├── document_tools.py     # 文档处理工具
│   │   │   └── python_interpreter.py # Python解释器
│   │   ├── extensions/               # Flask扩展
│   │   └── utils/                    # 工具函数
│   ├── migrations/                   # 数据库迁移
│   ├── tests/                        # 测试
│   ├── requirements.txt
│   ├── gunicorn_config.py
│   └── run.py                        # 启动入口
├── frontend/                         # 前端代码
│   ├── src/
│   │   ├── api/                      # API调用封装
│   │   ├── components/               # 组件
│   │   │   ├── common/               # 通用组件
│   │   │   └── workflow/             # 工作流组件
│   │   ├── views/                    # 页面视图 (15个)
│   │   │   ├── QAView.vue            # 智能问答
│   │   │   ├── KnowledgeView.vue     # 知识库管理
│   │   │   ├── KbDocsView.vue        # 知识库文档
│   │   │   ├── GraphView.vue         # 知识图谱
│   │   │   ├── WorkflowListView.vue  # 工作流列表
│   │   │   ├── WorkflowEditorView.vue# 工作流编辑器
│   │   │   ├── QualityView.vue       # 质量评估
│   │   │   ├── MonitorView.vue       # 系统监控
│   │   │   ├── PromptsView.vue       # Prompt管理
│   │   │   ├── UsersView.vue         # 用户管理
│   │   │   ├── AdminView.vue         # 系统管理
│   │   │   ├── ProfileView.vue       # 个人中心
│   │   │   ├── LoginView.vue         # 登录页面
│   │   │   └── LayoutView.vue        # 布局框架
│   │   ├── stores/                   # Pinia状态管理
│   │   ├── router/                   # 路由配置
│   │   ├── i18n/                     # 国际化
│   │   └── styles/                   # 样式文件
│   └── package.json
├── deploy/                           # 部署配置
│   ├── helm/                         # Helm Chart
│   │   └── ida/                      # IDA Helm Chart
│   │       ├── templates/            # K8s模板
│   │       ├── Chart.yaml
│   │       └── values.yaml
│   ├── prometheus/                   # Prometheus配置
│   ├── grafana/                      # Grafana Dashboard
│   └── docker-compose.monitoring.yml # 监控栈
├── Dockerfile                        # 后端Docker镜像
├── Dockerfile.frontend               # 前端Docker镜像
├── .env.example                      # 环境变量示例
├── .env.production                   # 生产环境变量示例
└── README.md
```

## 快速开始

### 环境要求

- Python 3.12+
- Node.js 18+
- Redis 5.0+（缓存与Celery Broker）
- PostgreSQL 14+（生产环境）/ SQLite（开发环境默认）
- Milvus 2.3+（可选，向量数据库，未安装时自动降级为ChromaDB）
- Neo4j 5.0+（可选，知识图谱，未安装时自动降级为内存模式）

### 1. 克隆项目

```bash
git clone <repository-url>
cd intelligent-document-assistant
```

### 2. 后端配置

```bash
# 安装依赖
cd backend
pip install -r requirements.txt

# 配置环境变量
cp ../.env.example ../.env
# 编辑 .env 文件，至少配置以下项：
#   DASHSCOPE_API_KEY=your_key       # 通义千问API Key（必填）
#   SECRET_KEY=your_secret           # 应用密钥（建议修改）
```

### 3. 启动后端

```bash
cd backend

# 开发模式（仅API服务）
python run.py api

# 开发模式（API + MCP Server）
python run.py all

# 生产模式
gunicorn -c gunicorn_config.py app:create_app()
```

后端服务启动后：
- API服务：`http://localhost:5000`
- MCP Server：`http://localhost:9010`（使用`all`模式启动时）
- API文档：`http://localhost:5000/apidocs`

### 4. 启动前端

```bash
cd frontend

# 安装依赖
npm install

# 开发模式
npm run dev

# 生产构建
npm run build
```

前端开发服务器：`http://localhost:5173`

### 5. 启动Celery Worker（可选）

```bash
cd backend
celery -A app.celery_app worker --loglevel=info
```

用于异步文档处理、索引构建、图谱抽取、质量评估等后台任务。

### 6. 启动监控（可选）

```bash
cd deploy
docker-compose -f docker-compose.monitoring.yml up -d
```

- Prometheus：`http://localhost:9090`
- Grafana：`http://localhost:3000`（默认账号 admin / changeme）

## 内置测试账号

系统首次启动时自动创建超级管理员账号：

| 角色 | 用户名 | 密码 | 说明 |
|------|--------|------|------|
| 超级管理员 | admin | 启动日志中生成 | 首次登录后强制修改密码 |

密码生成规则：
- 若设置了环境变量 `ADMIN_INITIAL_PASSWORD`，则使用该值作为初始密码
- 若未设置，系统自动生成随机密码并打印在启动日志中，**请及时查看日志并修改密码**

单元测试账号（仅测试环境生效）：

| 角色 | 用户名 | 密码 |
|------|--------|------|
| 普通用户 | testuser | Test1234 |
| 管理员 | testadmin | Admin1234 |

## 环境变量说明

关键环境变量详见 [.env.example](./.env.example)，以下为核心配置：

| 变量 | 必填 | 默认值 | 说明 |
|------|------|--------|------|
| `DASHSCOPE_API_KEY` | 是 | - | 通义千问API Key |
| `TAVILY_API_KEY` | 否 | - | Tavily搜索API Key（联网搜索功能） |
| `SECRET_KEY` | 否 | 自动生成 | 应用密钥，建议生产环境设置 |
| `FLASK_ENV` | 否 | development | 运行环境：development/production/testing |
| `DATABASE_URI` | 否 | SQLite | 数据库连接串，生产环境建议PostgreSQL |
| `REDIS_URL` | 否 | redis://localhost:6379/0 | Redis连接串 |
| `ADMIN_INITIAL_PASSWORD` | 否 | 随机生成 | 管理员初始密码 |
| `LLM_PROVIDER` | 否 | dashscope | 主LLM供应商 |
| `LLM_FALLBACK_PROVIDERS` | 否 | - | 备用LLM供应商（逗号分隔） |
| `MCP_PORT` | 否 | 9010 | MCP Server端口 |
| `MCP_API_KEY` | 否 | - | MCP Server API Key |
| `MCP_API_KEYS` | 否 | - | MCP多Key配置（JSON格式） |
| `MCP_ENABLED_TOOLS` | 否 | - | 启用的MCP工具列表 |
| `PLATFORM_JWKS_URI` | 否 | - | 平台JWKS公钥端点（OIDC集成） |
| `APP_VERSION` | 否 | 1.0.0 | 应用版本号 |

## API概览

所有API以 `/api/v1/` 为前缀，主要模块：

| 模块 | 路径前缀 | 说明 |
|------|---------|------|
| 问答 | `/api/v1/qa/` | 智能问答、流式响应 |
| 知识库 | `/api/v1/kb/` | 知识库与文档管理 |
| 认证 | `/api/v1/auth/` | 登录、注册、Token刷新 |
| 用户 | `/api/v1/users/` | 用户管理 |
| 管理员 | `/api/v1/admin/` | 系统管理 |
| 知识图谱 | `/api/v1/graph/` | 图谱查询与可视化 |
| 监控 | `/api/v1/monitoring/` | 系统监控与告警 |
| 工作流 | `/api/v1/workflow/` | 工作流编排 |
| 评估 | `/api/v1/evaluation/` | 质量评估 |
| 质量审核 | `/api/v1/quality-review/` | 质量审核管理 |
| 多模态 | `/api/v1/multimodal/` | 多模态处理（图片、音频） |
| Prompt | `/api/v1/prompts/` | Prompt模板管理、版本控制、热重载、回滚 |

## Docker部署

```bash
# 构建后端镜像
docker build -t ida-backend .

# 构建前端镜像
docker build -f Dockerfile.frontend -t ida-frontend .

# 运行后端
docker run -d \
  -p 5000:5000 \
  -p 9010:9010 \
  --env-file .env \
  -v $(pwd)/data:/app/data \
  ida-backend
```

## Kubernetes部署（Helm Chart）

项目提供了完整的 Helm Chart，支持在 Kubernetes 集群中部署：

```bash
# 安装 Helm Chart
cd deploy/helm
helm install ida ./ida -n ida --create-namespace

# 自定义配置
helm install ida ./ida -n ida -f custom-values.yaml

# 升级部署
helm upgrade ida ./ida -n ida

# 卸载
helm uninstall ida -n ida
```

Helm Chart 特性：
- 支持 Backend / Frontend / MCP Server 独立部署
- 内置 PostgreSQL / Redis 依赖
- 支持 HPA 自动扩缩容
- 支持健康检查和就绪探针
- 支持 Ingress 配置
