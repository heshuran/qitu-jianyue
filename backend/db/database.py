"""SQLite 数据库连接与初始化模块。

数据库文件位于项目根目录下的 data/qitujianyue.db，首次启动自动创建。
每次数据库操作创建新连接，使用 with 上下文管理，连接参数加 check_same_thread=False，
避免 FastAPI 多线程问题。
"""

import os
import sqlite3
from datetime import datetime

# 项目根目录：backend/db/database.py -> 上溯两级即为项目根
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(_PROJECT_ROOT, "data")
DB_PATH = os.path.join(DATA_DIR, "qitujianyue.db")


def get_connection() -> sqlite3.Connection:
    """获取一个新的 SQLite 连接。

    每次调用都创建新连接，使用 check_same_thread=False 以支持 FastAPI 多线程。
    连接使用完后由调用方通过 with 上下文关闭。
    """
    # 确保 data 目录存在
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    """检查某个表是否存在指定列（用于 ALTER TABLE 前的幂等检查）。"""
    cur = conn.execute(f"PRAGMA table_info({table})")
    return any(row[1] == column for row in cur.fetchall())


def init_db() -> None:
    """初始化数据库，创建所需的表结构。首次启动时调用。

    幂等设计：
    - 所有 CREATE TABLE IF NOT EXISTS
    - files 表在历史版本中可能没有 user_id 列，这里 ALTER TABLE 补上
    """
    os.makedirs(DATA_DIR, exist_ok=True)
    with get_connection() as conn:
        cur = conn.cursor()

        # users 表：账号密码登录
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                file_id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                content_type TEXT,
                size INTEGER,
                status TEXT DEFAULT 'uploaded',
                created_at TEXT NOT NULL,
                user_id TEXT
            )
            """
        )

        # 老库迁移：files 表若缺 user_id 列则补上（NULL = 游客上传）
        if not _column_exists(conn, "files", "user_id"):
            cur.execute("ALTER TABLE files ADD COLUMN user_id TEXT")

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS contract_texts (
                file_id TEXT PRIMARY KEY,
                raw_text TEXT,
                ocr_engine TEXT,
                created_at TEXT NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS extracted_fields (
                file_id TEXT PRIMARY KEY,
                fields_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS analysis_reports (
                file_id TEXT PRIMARY KEY,
                contract_type TEXT,
                overall_risk TEXT,
                risk_score INTEGER,
                clauses_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS ask_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id TEXT NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ask_history_file_id
            ON ask_history(file_id)
            """
        )

        # =========== 第二阶段：Agent Run 持久化 ===========

        # agent_runs：Run 主表
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_runs (
                run_id TEXT PRIMARY KEY,
                file_id TEXT NOT NULL,
                user_id TEXT,
                goal TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'planning',
                plan_json TEXT NOT NULL DEFAULT '[]',
                steps_status_json TEXT NOT NULL DEFAULT '{}',
                context_json TEXT NOT NULL DEFAULT '{}',
                cited_laws_json TEXT NOT NULL DEFAULT '[]',
                tool_stats_json TEXT NOT NULL DEFAULT '{}',
                cost_json TEXT NOT NULL DEFAULT '{}',
                started_at REAL NOT NULL,
                finished_at REAL,
                elapsed_ms INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_agent_runs_user_id
            ON agent_runs(user_id)
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_agent_runs_created_at
            ON agent_runs(created_at DESC)
            """
        )

        # agent_events：事件流持久化（支持 from_event_id 增量恢复）
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_agent_events_run_seq
            ON agent_events(run_id, seq)
            """
        )

        # agent_tool_calls：工具调用记录
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_tool_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                step_id TEXT NOT NULL,
                tool TEXT NOT NULL,
                title TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                summary TEXT,
                error TEXT,
                raw_output_json TEXT,
                started_at TEXT,
                finished_at TEXT,
                duration_ms INTEGER,
                retry_count INTEGER DEFAULT 0
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_agent_tool_calls_run
            ON agent_tool_calls(run_id, step_id)
            """
        )

        # agent_approvals：审批记录
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_approvals (
                approval_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                step_id TEXT NOT NULL,
                scope TEXT,
                title TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                decision TEXT,
                decided_at TEXT,
                timeout_ms INTEGER,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_agent_approvals_run
            ON agent_approvals(run_id)
            """
        )

        # agent_artifacts：产物
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_artifacts (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                type TEXT NOT NULL,
                title TEXT,
                file_id TEXT,
                data_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_agent_artifacts_run
            ON agent_artifacts(run_id)
            """
        )

        # agent_memory：记忆区分（run_context / case_context / cited_law）
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                content TEXT NOT NULL,
                source TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_agent_memory_run
            ON agent_memory(run_id, kind)
            """
        )

        # =========== 第三阶段：审计日志 ===========

        # agent_audit_logs：审计记录（只读，不可删除）
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT,
                operator TEXT NOT NULL,
                result TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_agent_audit_logs_run
            ON agent_audit_logs(run_id, id)
            """
        )

        # 老库迁移：users 表若缺 profile_json 列则补上（存个人资料 JSON）
        if not _column_exists(conn, "users", "profile_json"):
            cur.execute("ALTER TABLE users ADD COLUMN profile_json TEXT")

        # 老库迁移：users 表若缺 prefs_json 列则补上（存偏好设置 JSON）
        if not _column_exists(conn, "users", "prefs_json"):
            cur.execute("ALTER TABLE users ADD COLUMN prefs_json TEXT")

        # =========== Token 持久化（重启不丢失登录态）===========
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_tokens (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_auth_tokens_user
            ON auth_tokens(user_id)
            """
        )

        # 老库迁移：ask_history 表若缺 user_id 列则补上（区分登录/游客）
        if not _column_exists(conn, "ask_history", "user_id"):
            cur.execute("ALTER TABLE ask_history ADD COLUMN user_id TEXT")

        # =========== 邮箱验证码（注册/忘记密码）===========
        # 老库迁移：users 表若缺 email 列则补上
        if not _column_exists(conn, "users", "email"):
            cur.execute("ALTER TABLE users ADD COLUMN email TEXT")
        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email) WHERE email IS NOT NULL")

        # 验证码表：5 分钟有效，一次性使用，60 秒重发限流
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS verification_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target TEXT NOT NULL,
                code TEXT NOT NULL,
                purpose TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_codes_target
            ON verification_codes(target, purpose, created_at)
            """
        )

        conn.commit()


def now_iso() -> str:
    """返回当前时间的 ISO 格式字符串。"""
    return datetime.utcnow().isoformat() + "Z"
