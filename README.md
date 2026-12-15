# 检索台 nlp-powered-rag-system

![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![Vue.js](https://img.shields.io/badge/Vue-3-42b883?style=flat-square&logo=vue.js&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-336791?style=flat-square&logo=postgresql&logoColor=white)
![MinIO](https://img.shields.io/badge/MinIO-S3%20compatible-da4e2e?style=flat-square)

基于传统 NLP 与混合检索的文档问答系统。BM25 与向量双路召回证据，经 RRF 融合、规则重排与 MMR 选择后交由大模型生成回答，**每条结论可溯源到原文引用，证据不足时明确拒答**。为个人和团队提供文档管理、带引用的问答、组织权限与模型评测能力。

![文档问答工作台与原文引用](docs/images/qa-console.png)

## 目录

- [功能特性](#功能特性)
- [界面截图](#界面截图)
- [系统架构](#系统架构)
- [技术栈](#技术栈)
- [快速开始](#快速开始)
- [配置说明](#配置说明)
- [使用指南](#使用指南)
- [接口文档](#接口文档)
- [项目结构](#项目结构)
- [开发与测试](#开发与测试)
- [医疗评测体系](#医疗评测体系)
- [常见问题](#常见问题)
- [贡献指南](#贡献指南)
- [许可证](#许可证)

## 功能特性

**文档入库**

- ✅ 支持 TXT / Markdown / DOCX / PDF：格式校验、文本清洗、jieba 分词、规则分句与切块、批量向量化
- ✅ 后台 worker 异步执行索引：任务状态查询、租约恢复、快照原子发布
- ✅ 归属（个人 / 组织）× 可见性（公开 / 私有）双维度权限，检索结果按用户可见范围实时过滤

**检索与问答**

- ✅ BM25 词法通道与向量语义通道独立召回（各 Top50），RRF 融合 → 规则重排 → MMR 证据选择
- ✅ 流式（SSE）与整段两种回答模式，`[S1]` 形式的原文引用可点击溯源
- ✅ 证据不足时返回结构化拒答，不编造答案；多轮追问携带历史上下文
- ✅ 问答与引用全量审计落库，支持有帮助 / 无帮助反馈

**管理与评测**

- ✅ 组织标签、用户角色与成员关系管理，支持条件组合查询与分页
- ✅ 会话管理：历史对话列表、继续追问、删除
- ✅ 管理端「模型评测」页：展示检索、开放问答、盲评胜出率、RAGAS 归因与工程指标的最新一轮结果

## 界面截图

<details>
<summary>登录与注册</summary>

账号登录与注册使用统一的表单布局，提供密码显隐、输入校验和提交状态提示。

![账号登录页面](docs/images/login.png)

![账号注册页面](docs/images/register.png)

</details>

<details>
<summary>用户管理与组织标签筛选</summary>

按用户名、角色和组织标签组合查询。图中同时选择「研发」与「产品」，匹配任意一个标签的用户即可出现在结果中。

![用户管理与多组织标签筛选](docs/images/user-management.png)

</details>

## 系统架构

```mermaid
flowchart LR
    Browser[Vue 前端] --> API[FastAPI]
    API --> Database[(PostgreSQL + pgvector)]
    API --> Storage[(MinIO)]
    Worker[后台 Worker] --> Database
    Worker --> Storage
    Worker --> Models[模型网关]
    API --> Models
```

- **入库**：API 保存原文件与任务记录；worker 完成解析、NLP 处理和向量化后发布索引快照。
- **问答**：按用户权限过滤可见内容 → 双路召回与证据选择 → 生成回答 → 引用校验 → 写入审计。
- **存储**：业务数据与向量存于 PostgreSQL（pgvector，1024 维），原始文件存 MinIO；检索服务按快照与修订号装载进程内运行时索引，内部以单一「主空间」承载文档与索引。

## 技术栈

| 模块 | 技术 |
| --- | --- |
| 后端 | Python 3.11–3.12、FastAPI、Uvicorn、Pydantic |
| 数据访问 | SQLAlchemy 2、psycopg 3 |
| 数据与向量 | PostgreSQL、pgvector，向量维度固定为 1024 |
| 对象存储 | MinIO，使用 S3 兼容接口 |
| 传统 NLP | jieba、TF-IDF、BM25、规则分句与切块 |
| 模型接入 | OpenAI 兼容协议，默认模型为 `text-embedding-v4` 与 `qwen3.8-flash` |
| 前端 | Vue 3、Vue Router、Vite、Marked、DOMPurify |
| 开发工具 | uv、npm、pytest、Ruff、Node.js Test Runner |

## 快速开始

### 环境要求

| 依赖 | 要求 |
| --- | --- |
| Python | 3.11 或 3.12（项目默认 3.12） |
| uv | 安装 Python 依赖与运行后端 |
| Node.js / npm | 建议 22+ LTS，构建前端 |
| PostgreSQL | 16 或 17，安装 pgvector 扩展 |
| MinIO | 提供 API 地址、凭据与存储桶 |
| Docker | 使用下方本地依赖示例时需要 |

命令以 PowerShell 为例；Linux / macOS 相同，仅配置文件复制改为 `cp .env.example .env`。

### 1. 启动依赖服务（Docker 示例）

<details>
<summary>docker 启动 PostgreSQL 与 MinIO</summary>

示例将服务端口绑定到本机回环地址，数据保存在 Docker 卷中。

```powershell
docker run -d --name nlp-rag-postgres -e POSTGRES_DB=nlp_rag -e POSTGRES_PASSWORD=postgres -p 127.0.0.1:5433:5432 -v nlp-rag-postgres-data:/var/lib/postgresql/data pgvector/pgvector:pg17

docker run -d --name nlp-rag-minio -e MINIO_ROOT_USER=admin -e MINIO_ROOT_PASSWORD=nlprag-local-secret -p 127.0.0.1:9000:9000 -p 127.0.0.1:9001:9001 -v nlp-rag-minio-data:/data quay.io/minio/minio:latest server /data --console-address ":9001"
```

使用已有服务时，按实际连接信息填写 `.env`。

</details>

### 2. 获取代码并安装依赖

```powershell
git clone https://gitee.com/yyd520/nlp-powered-rag-system.git
cd nlp-powered-rag-system

uv sync
Copy-Item .env.example .env
npm --prefix frontend ci
```

### 3. 配置环境变量

生成 JWT 签名密钥并填入 `.env` 的 `JWT_SECRET`：

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

使用上述 Docker 服务时的最小可用配置（其余参数沿用 `.env.example`）：

```dotenv
APP_ENV=development
JWT_SECRET=<填入生成的随机密钥>

PG_HOST=127.0.0.1
PG_PORT=5433
PG_DATABASE=nlp_rag
PG_USER=postgres
PG_PASSWORD=postgres

MINIO_ENDPOINT=127.0.0.1:9000
MINIO_BUCKET=nlprag
MINIO_ACCESS_KEY=admin
MINIO_SECRET_KEY=nlprag-local-secret
MINIO_SECURE=false
```

开发环境在模型凭据缺省时使用 Mock 网关联调；接入真实模型时同时填写：

```dotenv
MODEL_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_API_KEY=<填入模型服务密钥>
```

### 4. 初始化数据库与存储桶

```powershell
uv run python scripts/init_db.py
```

创建 pgvector 扩展、全部业务表与 MinIO 存储桶，幂等可重复执行（数据库账号需具备相应权限）。已有库的字段与索引升级由部署方管理，升级前核对 ORM 定义。

### 5. 构建前端并启动服务

```powershell
npm --prefix frontend run build
```

在两个终端中分别启动 API 与 worker（工作目录保持为项目根目录）：

```powershell
# 终端 1
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# 终端 2
uv run python -m app.workers
```

| 地址 | 用途 |
| --- | --- |
| [应用首页](http://127.0.0.1:8000) | 登录、注册与文档问答 |
| [Swagger UI](http://127.0.0.1:8000/docs) | 交互式接口文档 |
| [OpenAPI](http://127.0.0.1:8000/openapi.json) | 接口描述 |
| [存活检查](http://127.0.0.1:8000/healthz) | API 进程状态 |
| [就绪检查](http://127.0.0.1:8000/readyz) | 数据库连接与 pgvector 扩展状态 |

主空间在首次上传或问答时按需创建；API 从 `frontend/dist` 托管前端构建产物。

### 6. 配置首位管理员

先通过页面注册账号，再由数据库维护者将其提升为管理员（`your_username` 替换为注册用户名）：

```sql
UPDATE app_user SET is_admin = TRUE WHERE username = 'your_username';
```

Docker 示例可执行 `docker exec -it nlp-rag-postgres psql -U postgres -d nlp_rag` 进入数据库。更新后重新登录生效；后续管理员与组织关系通过「用户管理」维护。

## 配置说明

完整配置项见 [`.env.example`](.env.example) 与[配置定义](app/core/config.py)，环境变量覆盖 `.env` 中的同名项。

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `APP_ENV` | `development` | 开发环境允许使用 Mock 网关，生产部署设为 `production` |
| `JWT_SECRET` | 空 | JWT 签名密钥，建议使用随机生成的独立密钥 |
| `JWT_EXPIRE_DAYS` | `7` | 登录凭据有效天数 |
| `PG_HOST` / `PG_PORT` | `127.0.0.1` / `5433` | PostgreSQL 连接地址 |
| `PG_DATABASE` / `PG_USER` / `PG_PASSWORD` | `nlp_rag` / `postgres` / `postgres` | 数据库名称与连接凭据 |
| `MINIO_ENDPOINT` / `MINIO_BUCKET` | `127.0.0.1:9000` / `nlprag` | 对象存储 API 地址与桶名称 |
| `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` | `admin` / 空 | 对象存储访问凭据 |
| `MINIO_SECURE` | `false` | 使用 HTTPS 连接 MinIO |
| `MODEL_BASE_URL` / `DASHSCOPE_API_KEY` | 空 | OpenAI 兼容接口地址与模型服务凭据 |
| `EMBEDDING_MODEL` / `EMBEDDING_DIM` | `text-embedding-v4` / `1024` | 向量模型与固定维度 |
| `CHAT_MODEL` | `qwen3.8-flash` | 问答模型 |
| `MODEL_DAILY_TOKEN_BUDGET` / `MODEL_PER_FILE_TOKEN_BUDGET` | `1000000` / `100000` | 模型 token 预算，`0` 表示不限。**预算与向量缓存均为进程内存态，API 与 worker 各计各的**；批量灌库或百条级评测前建议临时置 0 |
| `MAX_UPLOAD_BYTES` | `20971520` | 默认上传上限 20 MiB |
| `WORKER_LEASE_SECONDS` | `300` | 后台任务租约时长 |
| `WORKER_POLL_INTERVAL_SECONDS` | `2` | worker 轮询间隔 |
| `INDEX_CACHE_BUDGET_MB` | `256` | 运行时索引缓存预算 |
| `CLEANUP_RETENTION_HOURS` | `24` | 软删除内容与旧快照的清理保留时间 |
| `EVAL_RESULTS_DIR` | `tests/data/medical/results` | 管理端「模型评测」页读取的结果目录 |

旧部署中的 `API_TOKEN` 可用于派生 JWT 签名密钥。账号认证使用登录接口签发的 JWT，管理员权限取自用户记录的 `is_admin`。前端 API 路径为 `/api/v1`，与后端默认 `API_PREFIX` 配套；调整前缀需同步修改前端客户端与开发代理。

## 使用指南

### 文档问答

1. 注册并登录，在「文档管理」上传 TXT / Markdown / DOCX / PDF 文件。
2. 选择文档归属与可见性，等待后台任务完成索引（页面提示条会显示受理与完成状态）。
3. 进入「任务」提出问题，回答中的引用标记可点击定位原文证据。
4. 继续追问，或从侧栏打开历史会话。

### 文档可见性

用户可拥有多个组织标签，每份文档归属个人或一个组织。管理员可见全部文档，普通用户可见范围如下：

| 归属 | 可见性 | 普通用户可见范围 |
| --- | --- | --- |
| 个人 | 私有 | 上传者本人 |
| 个人 | 公开 | 所有已登录用户 |
| 组织 | 私有 | 上传者本人及该组织成员 |
| 组织 | 公开 | 所有已登录用户 |

组织成员身份由管理员分配。删除组织标签后，其文档归属回到上传者个人，公开 / 私有属性继续生效。

### 用户管理

- 支持按用户名或显示名、角色及组织标签组合查询；多标签按任意匹配，命中多个只返回一次。
- 支持分页、修改组织标签、授予与撤销管理员权限。
- 删除账号时清理成员关系与会话，保留已上传文档与问答审计；当前登录账号及最后一名管理员受删除保护。

### 文件存储与清理

原文件对象键按 `年/月/日/用户ID/文件名去扩展名/原始文件名` 组织，数据库保存对象 URI 与内容摘要。

同一用户在同一天上传同名文件时写入相同对象键。**同一知识库内**的替换流程会先使旧引用失效，再删除旧对象并写入新内容；若该对象键同时被**其他知识库**的活文档引用，上传将被 409 拒绝（fail-closed），需改用不同文件名或先删除对应文档。远端写入或删除结果不确定时，对象屏障进入待核查状态，需确认存储端状态后处理。

文档删除先逻辑失效，再由清理任务按保留期处理快照与对象；延期或失败的清理任务在满足条件后重新调度。

### 模型评测（管理员）

侧栏「模型评测」页展示最近一轮评测结果：检索指标（P/R/F1@k、MRR）、五维裁判评分、盲评胜出率（带参考 / 无参考两种口径）、RAGAS 归因指标与响应耗时统计。数据来源与运行方式见[医疗评测体系](#医疗评测体系)。

## 接口文档

默认业务接口前缀为 `/api/v1`，认证后通过 `Authorization: Bearer <access_token>` 传递 JWT。

| 模块 | 主要接口 |
| --- | --- |
| 账号 | `POST /auth/register`、`POST /auth/login`、`GET /auth/me` |
| 文档 | `GET /documents`、`POST /documents`、`PATCH /documents/{id}`、`DELETE /documents/{id}` |
| 问答 | `POST /qa`、`POST /qa/stream` |
| 引用与反馈 | `GET /citations/{id}`、`POST /feedback` |
| 会话 | `GET /conversations`、`POST /conversations`、`GET /conversations/{id}`、`DELETE /conversations/{id}` |
| 任务 | `GET /jobs/{id}` |
| 检索调试 | `POST /retrieval/debug` |
| 模型评测（管理员） | `GET /eval/overview`、`GET /eval/details/{track}` |
| 组织管理 | `GET /admin/org-tags`、`POST /admin/org-tags`、`PATCH /admin/org-tags/{id}`、`DELETE /admin/org-tags/{id}` |
| 用户管理 | `GET /admin/users`、`PATCH /admin/users/{id}`、`DELETE /admin/users/{id}`、`PUT /admin/users/{id}/org-tags` |
| 索引管理 | `POST /admin/reindex` |

问答请求示例：

```http
POST /api/v1/qa HTTP/1.1
Host: 127.0.0.1:8000
Authorization: Bearer <access_token>
Content-Type: application/json

{
  "question": "文档中对报销流程有哪些规定？",
  "top_k": 6
}
```

管理员按两个组织标签查询用户：

```http
GET /api/v1/admin/users?org_tag_ids=1&org_tag_ids=2&limit=20&offset=0 HTTP/1.1
Host: 127.0.0.1:8000
Authorization: Bearer <access_token>
```

接口字段与响应结构以运行实例的 [OpenAPI 文档](http://127.0.0.1:8000/openapi.json) 为准。

## 项目结构

```text
nlp-powered-rag-system/
├── app/
│   ├── main.py              # API 入口与前端静态文件托管
│   ├── api/                 # 业务路由与管理接口（admin/、qa/ 子包；eval.py 评测聚合）
│   ├── core/                # 配置、认证、可见性规则、日志和错误处理
│   ├── db/                  # ORM（models/）、会话、行锁、修订号与上传状态表
│   ├── storage/             # MinIO 对象存储（key 规则、客户端封装、错误）
│   ├── parsers/             # TXT、Markdown、DOCX、PDF 解析与上传入口
│   ├── nlp/                 # 清洗、分句、分词、关键词、切块（chunker+packer）
│   ├── indexing/            # 上传协议、快照构建/发布、缓存、任务租约与清理
│   ├── retrieval/           # 双路召回、融合、重排与证据选择
│   ├── generation/          # 上下文、回答生成、流式事件、引用校验与审计
│   ├── gateways/            # 模型调用、重试、预算和 Mock 实现
│   └── workers/             # 后台任务领取、执行与恢复
├── scripts/
│   └── init_db.py           # 首次部署初始化（扩展 / 建表 / 建桶）
├── frontend/
│   ├── src/                 # Vue 页面、组件、路由与状态
│   ├── tests/               # API 客户端测试
│   ├── package.json
│   └── package-lock.json
├── tests/                   # 后端回归测试 + 医疗评测构建/运行脚本
│   └── data/medical/        # 评测数据（产物由脚本再生，不入库）
├── docs/                    # 界面截图与评测报告
├── .env.example             # 环境变量示例
├── .python-version          # 默认 Python 版本
├── pyproject.toml           # Python 依赖与检查配置
└── uv.lock                  # Python 依赖锁文件
```

## 开发与测试

### 前端热更新

API 与 worker 运行期间，在另一个终端启动 Vite，API 请求由代理转发到后端：<http://localhost:5173>

```powershell
npm --prefix frontend run dev
```

### 质量检查

```powershell
uv run pytest                                 # 后端离线回归（内存 SQLite + mock）
node --test frontend/tests/api.test.js        # 前端 API 客户端测试
uv run ruff check app tests                   # 静态检查
npm --prefix frontend run build               # 前端构建
```

后端回归覆盖认证、权限、用户管理、任务重试、快照发布与评测接口门禁；前端测试覆盖 API 客户端、JWT 请求与 SSE 解析。PostgreSQL 行锁、MinIO 远端操作与真实模型效果需在对应环境中验证。

## 医疗评测体系

评测数据、构建与运行方式集中收录于 [`tests/data/medical/README.md`](tests/data/medical/README.md)，原始数据集与构建产物均不入库（`.gitignore` 屏蔽，可再生）。

```powershell
# 下载数据集（hf-mirror，命令见上文的 README）后构建评测集
uv run --with pyarrow python tests/build_medical_evalset.py

# 建评测库并运行六个评测维度（种子固定 42 可复现，结果写入 tests/data/medical/results/）
uv run python tests/eval_medical.py ingest --source all
uv run python tests/eval_medical.py retrieve --source cmedqa --limit 200
uv run python tests/eval_medical.py retrieve --source huatuo --limit 200
uv run python tests/eval_medical.py qa --limit 50
uv run python tests/eval_medical.py mcq --limit 100
uv run python tests/eval_medical.py preference --limit 50
uv run python tests/eval_medical.py ragas --limit 20
```

评测方法借鉴学位论文《基于检索增强与大模型的医疗问答方法研究》（王永刚）并做了适配：采纳五维裁判评分、盲评胜出率与响应耗时 / 成功率指标，以检索排序指标 + RAGAS 归因替代区分度不足的 BERTScore。最近一轮完整结果见[医疗问答系统评测报告](docs/医疗问答系统评测报告_20261111.md)。

## 常见问题

### 首页返回 JSON，如何打开页面？

执行 `npm --prefix frontend run build` 后重新启动 API。应用在启动时检查 `frontend/dist`，随后托管前端页面。

### 上传任务一直排队怎么办？

确认 `uv run python -m app.workers` 正在运行，并检查任务接口与 worker 日志中的错误信息。API 与 worker 必须使用同一份数据库、MinIO 与模型配置。

### 为什么提问得到「证据不足，已拒绝回答」？

问答默认检索主空间（全部可见文档）。若无任何可见文档命中证据门槛，系统按设计拒答而不是编造。请在「文档管理」上传相关文档并等待索引完成；历史回答不会因后续入库而改变，重新提问即可。

### 账号登录后如何获得管理员权限？

已有管理员可在「用户管理」授权；首次部署按[快速开始第 6 步](#6-配置首位管理员)配置。注意管理员身份写入 JWT 凭据，授权后需重新登录生效。

### 为什么开发环境的回答带有 Mock 特征？

`APP_ENV=development` 且模型配置缺省时，模型工厂选择 Mock 实现。填写真实模型凭据并重启 API 与 worker，重建文档索引后再评估问答效果。

### 切换向量模型后需要做什么？

保持 `EMBEDDING_DIM=1024`，确认新模型输出维度一致，再执行全量重建，使文档向量与查询向量使用同一模型。

### 删除文档后何时释放存储空间？

物理清理取决于保留期（默认 24 小时）、快照引用与任务执行结果。延期或失败的清理任务需在满足条件后重新调度。

## 贡献指南

提交 Issue 时请提供复现步骤、运行环境、相关配置项名称及脱敏后的错误信息；功能变更请说明使用场景、行为变化与验证方式。提交代码前请运行[质量检查](#质量检查)中的全部命令，并为新增行为提供回归验证。

仓库托管：`origin` 为 Gitee（分支 `master`），`github` 远端使用 `main` 分支，推送需映射分支名（`git push github master:main`）。

## 许可证

许可证待维护者明确。使用、修改或分发前，请与维护者确认授权条款。
