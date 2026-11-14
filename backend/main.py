"""启途鉴约 - FastAPI 主入口。

启动时初始化 SQLite 数据库，挂载前端静态文件，配置 CORS，注册各路由。
启动命令：uvicorn backend.main:app --reload
访问地址：http://localhost:8000
"""

import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .db.database import init_db
from .db import repository
from .routers import agent, analyze, ask, auth, compare, upload, user
from .services import law_kb

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

# 项目根目录
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(_PROJECT_ROOT, "frontend")

app = FastAPI(title="启途鉴约 - AI合同审查平台", version="1.0.0")

# 配置 CORS（允许所有来源，方便调试）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册 API 路由
app.include_router(upload.router)
app.include_router(analyze.router)
app.include_router(ask.router)
app.include_router(auth.router)
app.include_router(user.router)
app.include_router(compare.router)
app.include_router(agent.router)


@app.middleware("http")
async def disable_html_cache(request, call_next):
    """让 .html 文件不被浏览器磁盘缓存，避免前端改动后用户看到旧版本。

    其他静态资源（CSS/JS/图片）保留默认缓存行为（通过 ?v= 版本号控制）。
    """
    response = await call_next(request)
    path = request.url.path
    if path.endswith(".html") or path == "/" or path == "":
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.on_event("startup")
def on_startup() -> None:
    """应用启动时初始化数据库和法律知识库。

    init_db：创建 SQLite 表结构（幂等）
    init_law_kb：读取 data/laws/*.txt，embedding 入库到 ChromaDB
                 首次启动会调用通义千问 embedding API（产生少量费用）
                 后续启动会跳过已存在的文档，零 API 调用
    """
    init_db()
    # 隐私约束：清理游客（未登录）遗留的历史数据，保证"游客不留任何历史记录"
    try:
        removed = repository.purge_guest_data(max_age_hours=24)
        for path in removed:
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
        if removed:
            logging.getLogger(__name__).info("已清理 %d 条游客遗留合同数据", len(removed))
    except Exception:
        logging.getLogger(__name__).exception("游客数据清理失败（不影响启动）")
    try:
        added = law_kb.init_law_kb()
        if added > 0:
            logging.getLogger(__name__).info("法律知识库初始化完成，入库 %d 条", added)
    except Exception as e:
        logging.getLogger(__name__).exception("法律知识库初始化失败：%s", e)


@app.get("/api/health")
def health_check() -> dict:
    """健康检查接口。"""
    return {"status": "ok", "service": "启途鉴约 AI合同审查平台"}


# 挂载前端静态文件（放在 API 路由之后，避免拦截 /api/* 请求）
# StaticFiles 会自动将目录下的 index.html 作为根路径响应
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
