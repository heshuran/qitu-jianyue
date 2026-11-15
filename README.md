# 启途鉴约 - AI 合同审查 Agent

面向求职者的 AI 合同智能审查与谈判辅助平台。上传劳动合同后，AI 站在求职者立场分析风险条款，给出通俗解释、法律依据、修改建议和谈判话术，并支持 Agent 全流程可视化（计划审批、逐步执行、AI 思考过程展示、随时追问）。

## 环境要求

- **Python 3.11+**（推荐 3.12 / 3.13）
- Windows / macOS / Linux 均可
- 无需安装数据库（内置 SQLite），无需前端构建（纯 HTML/JS）

## 快速开始（3 步）

### 1. 安装依赖

在项目根目录打开终端：

```bash
pip install -r requirements.txt
```

### 2. 启动服务

```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

看到 `Application startup complete.` 即启动成功。

> 首次启动时，如果 `data/chroma/` 向量库不存在，会自动把 `data/laws/` 下的 9 部法律全文（495 条）做向量化入库，耗时 1-2 分钟（需联网调用 embedding 接口）。本压缩包已附带建好的向量库，正常情况会直接跳过。

### 3. 访问平台

浏览器打开 <http://127.0.0.1:8000>

- 已有账号：手机号 **15378629877**（数据库已附带，含历史审查记录可供参考）
- 也可以自己注册新账号（注册只需手机号+密码）

## 功能导览

| 页面 | 说明 |
|------|------|
| 首页 | 产品介绍 |
| 工作台 | 上传合同、查看历史 |
| 运行控制台 | Agent 审查全流程：计划审批 → 7 步执行 → 进度条 → 每步「AI 思考过程 + 原始 JSON」→ 底部可追问 |
| 审查结果 | 风险条款卡片、通俗解读、法律依据、谈判话术 |
| 法律知识库 | 9 部劳动法规全文共 495 条，支持搜索与分类筛选 |
| 个人中心 | 求职画像（影响审查侧重点） |

## 项目结构

```text
Qitujianyue2/
├── frontend/                # 前端页面（原生 HTML/JS + Tailwind CDN）
│   ├── index.html           # 首页
│   ├── run-console.html     # Agent 运行控制台（核心页面）
│   ├── agent-console.js/css # 控制台逻辑与样式
│   ├── law-library.html     # 法律知识库
│   ├── law-data.js          # 495 条法条数据（自动生成）
│   ├── region-data.js       # 全国省市区数据
│   └── ...                  # 其他页面
├── backend/
│   ├── main.py              # FastAPI 入口
│   ├── routers/             # API 路由（auth/upload/analyze/ask/agent/user/compare）
│   ├── services/            # 核心服务
│   │   ├── agent_runner.py  # Agent 状态机与流程调度（核心）
│   │   ├── risk_service.py  # 风险分析（LLM + 法律 RAG）
│   │   ├── ask_service.py   # 追问（LLM + RAG，输出思考过程）
│   │   ├── llm_client.py    # 通义千问封装
│   │   ├── law_kb.py        # 法律知识库初始化与检索
│   │   ├── vector_store.py  # ChromaDB 向量库
│   │   ├── ocr_service.py   # 合同文本识别（docx/PDF/OCR）
│   │   └── extract_service.py # 关键字段抽取
│   ├── db/                  # SQLite 数据层
│   └── utils/               # 鉴权等工具
├── data/
│   ├── laws/                # 9 部法律全文 txt（官方来源）
│   ├── chroma/              # 向量库（已建好，495 条法条向量）
│   └── qitujianyue.db       # SQLite 数据库（账号/审查记录）
├── uploads/                 # 上传的合同文件
├── .env                     # API 密钥配置（见下）
└── requirements.txt
```

## 配置说明（.env）

```ini
LLM_API_KEY=...           # 通义千问 API Key（DashScope）
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen-plus       # 对话模型
LLM_EMBEDDING_MODEL=text-embedding-v3
OCR_API_KEY=...           # 百度 OCR（仅扫描版 PDF 需要）
OCR_SECRET_KEY=...
OCR_ENDPOINT=...
```

> 没有 LLM Key 时网站也能跑：风险分析和追问会降级为内置演示模式。
> 想换自己的 Key：去 <https://bailian.console.aliyun.com/> 申请后替换 `.env` 即可。

## 常见问题

**Q: 启动报 `port 8000 already in use` / 10048 错误？**
A: 8000 端口被占用（多半是已开了一个服务）。关掉旧的服务窗口，或换端口 `--port 8001`。

**Q: 浏览器打开 localhost 很卡、历史记录加载慢？**
A: 请用 `http://127.0.0.1:8000` 访问。Windows 上 `localhost` 可能先走 IPv6 导致每次请求白等 2 秒。

**Q: 改了代码没生效？**
A: 浏览器按 **Ctrl+F5** 强制刷新。后端代码改动需重启服务（或启动时加 `--reload`）。

**Q: 想重置所有账号和数据？**
A: 停止服务后删除 `data/qitujianyue.db` 和 `uploads/` 下文件，重启自动重建。

**Q: 想补充新的法律法规？**
A: 把法律全文 txt（每条以"第X条"开头）放进 `data/laws/`，删除 `data/chroma/`，重启服务即可自动重新建库（需联网）。

## 技术栈

Python 3.10、FastAPI、Uvicorn、通义千问 qwen-max（DashScope 兼容接口，embedding: text-embedding-v3）、ChromaDB、百度 OCR、python-docx、PyMuPDF、原生 HTML/CSS/JS、Tailwind CSS、SQLite、Nginx

## 免责声明

本平台提供的建议仅供参考，不构成法律意见。具体法律问题请咨询专业律师。

## 在线体验

http://8.141.97.243/
