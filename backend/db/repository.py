"""数据访问层：封装所有 SQLite CRUD 操作。

所有路由中不要直接写 SQL，统一调用本模块的函数。
"""

import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from .database import get_connection, now_iso


# --------------------------- files 表 ---------------------------

def create_file(
    file_id: str,
    filename: str,
    stored_path: str,
    content_type: Optional[str],
    size: Optional[int],
    status: str = "uploaded",
) -> None:
    """插入一条文件上传记录。"""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO files (file_id, filename, stored_path, content_type, size, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (file_id, filename, stored_path, content_type, size, status, now_iso()),
        )
        conn.commit()


def get_file(file_id: str) -> Optional[Dict[str, Any]]:
    """根据 file_id 查询文件记录，不存在返回 None。"""
    with get_connection() as conn:
        cur = conn.execute("SELECT * FROM files WHERE file_id = ?", (file_id,))
        row = cur.fetchone()
        return dict(row) if row else None


# ----------------------- contract_texts 表 -----------------------

def save_contract_text(file_id: str, raw_text: str, ocr_engine: str) -> None:
    """保存合同原文（OCR 提取结果）。若已存在则覆盖。"""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO contract_texts (file_id, raw_text, ocr_engine, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(file_id) DO UPDATE SET
                raw_text = excluded.raw_text,
                ocr_engine = excluded.ocr_engine,
                created_at = excluded.created_at
            """,
            (file_id, raw_text, ocr_engine, now_iso()),
        )
        conn.commit()


def get_contract_text(file_id: str) -> Optional[Dict[str, Any]]:
    """获取合同原文，不存在返回 None。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM contract_texts WHERE file_id = ?", (file_id,)
        )
        row = cur.fetchone()
        return dict(row) if row else None


# ---------------------- extracted_fields 表 ----------------------

def save_extracted_fields(file_id: str, fields_dict: Dict[str, Any]) -> None:
    """保存抽取字段（以 JSON 字符串存储）。若已存在则覆盖。"""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO extracted_fields (file_id, fields_json, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(file_id) DO UPDATE SET
                fields_json = excluded.fields_json,
                created_at = excluded.created_at
            """,
            (file_id, json.dumps(fields_dict, ensure_ascii=False), now_iso()),
        )
        conn.commit()


def get_extracted_fields(file_id: str) -> Optional[Dict[str, Any]]:
    """获取抽取字段并还原为 dict，不存在返回 None。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM extracted_fields WHERE file_id = ?", (file_id,)
        )
        row = cur.fetchone()
        if not row:
            return None
        data = dict(row)
        data["fields"] = json.loads(data["fields_json"])
        return data


# --------------------- analysis_reports 表 -----------------------

def save_analysis_report(
    file_id: str,
    contract_type: str,
    overall_risk: str,
    risk_score: int,
    clauses: List[Dict[str, Any]],
) -> None:
    """保存分析报告（条款列表以 JSON 字符串存储）。若已存在则覆盖。"""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO analysis_reports
                (file_id, contract_type, overall_risk, risk_score, clauses_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(file_id) DO UPDATE SET
                contract_type = excluded.contract_type,
                overall_risk = excluded.overall_risk,
                risk_score = excluded.risk_score,
                clauses_json = excluded.clauses_json,
                created_at = excluded.created_at
            """,
            (
                file_id,
                contract_type,
                overall_risk,
                risk_score,
                json.dumps(clauses, ensure_ascii=False),
                now_iso(),
            ),
        )
        conn.commit()


def get_analysis_report(file_id: str) -> Optional[Dict[str, Any]]:
    """获取分析报告并还原 clauses 为 list，不存在返回 None。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM analysis_reports WHERE file_id = ?", (file_id,)
        )
        row = cur.fetchone()
        if not row:
            return None
        data = dict(row)
        data["clauses"] = json.loads(data["clauses_json"])
        return data


# ----------------------- ask_history 表 --------------------------

def save_ask_history(file_id: str, question: str, answer: str, user_id: Optional[str] = None) -> None:
    """追加一条追问历史记录。user_id 为 None 时不落库（游客不留追问历史）。"""
    if not user_id:
        return  # 游客不保存追问历史
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO ask_history (file_id, user_id, question, answer, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (file_id, user_id, question, answer, now_iso()),
        )
        conn.commit()


def get_ask_history(file_id: str, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """获取某文件的追问历史。登录用户返回自己的历史，游客返回空。"""
    if not user_id:
        return []
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT id, file_id, question, answer, created_at FROM ask_history "
            "WHERE file_id = ? AND user_id = ? ORDER BY id ASC",
            (file_id, user_id),
        )
        rows = cur.fetchall()
        return [dict(r) for r in rows]


# ---------------------------- users 表 ----------------------------

def create_user(user_id: str, username: str, password_hash: str, email: Optional[str] = None) -> None:
    """插入新用户。username 唯一约束冲突会抛 sqlite3.IntegrityError。"""
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO users (user_id, username, password_hash, email, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, username, password_hash, email, now_iso()),
        )
        conn.commit()


def get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    """按用户名查询用户。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        )
        row = cur.fetchone()
        return dict(row) if row else None


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    """按邮箱查询用户（忘记密码/邮箱登录用）。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        )
        row = cur.fetchone()
        return dict(row) if row else None


def update_user_password(user_id: str, password_hash: str) -> None:
    """更新用户密码哈希（忘记密码重置用）。"""
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE user_id = ?",
            (password_hash, user_id),
        )
        conn.commit()


# ------------------- verification_codes 表（邮箱验证码） -------------------

def has_recent_code(target: str, purpose: str, within_seconds: int = 60) -> bool:
    """检查该目标近期是否已发过验证码（重发限流）。"""
    cutoff = (datetime.utcnow() - timedelta(seconds=within_seconds)).isoformat() + "Z"
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT id FROM verification_codes "
            "WHERE target = ? AND purpose = ? AND created_at > ? LIMIT 1",
            (target, purpose, cutoff),
        )
        return cur.fetchone() is not None


def save_verification_code(target: str, code: str, purpose: str, ttl_seconds: int = 300) -> None:
    """保存一条验证码记录（默认 5 分钟有效）。"""
    expires_at = (datetime.utcnow() + timedelta(seconds=ttl_seconds)).isoformat() + "Z"
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO verification_codes (target, code, purpose, expires_at, used, created_at) "
            "VALUES (?, ?, ?, ?, 0, ?)",
            (target, code, purpose, expires_at, now_iso()),
        )
        conn.commit()


def verify_code(target: str, purpose: str, code: str) -> bool:
    """校验验证码：匹配、未使用、未过期。校验通过则标记已用（一次性）。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT id, expires_at FROM verification_codes "
            "WHERE target = ? AND purpose = ? AND code = ? AND used = 0 "
            "ORDER BY id DESC LIMIT 1",
            (target, purpose, code),
        )
        row = cur.fetchone()
        if not row:
            return False
        code_id, expires_at = row[0], row[1]
        if now_iso() > expires_at:
            return False
        conn.execute("UPDATE verification_codes SET used = 1 WHERE id = ?", (code_id,))
        conn.commit()
        return True


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    """按 user_id 查询用户。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        )
        row = cur.fetchone()
        return dict(row) if row else None


def update_user_profile(user_id: str, profile: Dict[str, Any]) -> None:
    """更新用户个人资料（JSON 存入 profile_json 列）。"""
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET profile_json = ? WHERE user_id = ?",
            (json.dumps(profile, ensure_ascii=False), user_id),
        )
        conn.commit()


def get_user_profile(user_id: str) -> Dict[str, Any]:
    """读取用户个人资料 JSON，无则返回空字典。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT profile_json FROM users WHERE user_id = ?", (user_id,)
        )
        row = cur.fetchone()
        if not row or not row["profile_json"]:
            return {}
        try:
            return json.loads(row["profile_json"])
        except (json.JSONDecodeError, TypeError):
            return {}


def update_user_prefs(user_id: str, prefs: Dict[str, Any]) -> None:
    """更新用户偏好设置（JSON 存入 prefs_json 列）。"""
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET prefs_json = ? WHERE user_id = ?",
            (json.dumps(prefs, ensure_ascii=False), user_id),
        )
        conn.commit()


def get_user_prefs(user_id: str) -> Dict[str, Any]:
    """读取用户偏好设置 JSON，无则返回空字典。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT prefs_json FROM users WHERE user_id = ?", (user_id,)
        )
        row = cur.fetchone()
        if not row or not row["prefs_json"]:
            return {}
        try:
            return json.loads(row["prefs_json"])
        except (json.JSONDecodeError, TypeError):
            return {}


# ---------------- files 表：按 user_id 关联 ----------------

def create_file_with_user(
    file_id: str,
    filename: str,
    stored_path: str,
    content_type: Optional[str],
    size: Optional[int],
    user_id: Optional[str],
    status: str = "uploaded",
) -> None:
    """插入文件记录并写入 user_id（NULL 表示游客上传）。"""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO files (file_id, filename, stored_path, content_type, size, status, created_at, user_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (file_id, filename, stored_path, content_type, size, status, now_iso(), user_id),
        )
        conn.commit()


def delete_file_by_user(file_id: str, user_id: str) -> Optional[str]:
    """删除某用户名下的某条合同记录及其全部关联数据。

    安全约束：
    - 仅当 files.user_id == user_id 时才删除，防止越权删除他人记录
    - 同时级联删除 contract_texts / extracted_fields / analysis_reports / ask_history
    - 返回该文件在 uploads/ 下的物理路径（供调用方删除文件）；若不归该用户返回 None

    Returns:
        stored_path: 物理文件路径；若记录不存在或不归该用户则返回 None
    """
    with get_connection() as conn:
        # 先检查归属
        cur = conn.execute(
            "SELECT stored_path FROM files WHERE file_id = ? AND user_id = ?",
            (file_id, user_id),
        )
        row = cur.fetchone()
        if not row:
            return None
        stored_path = row["stored_path"]

        # 级联删除（files 无外键，手动清理所有子表）
        conn.execute("DELETE FROM ask_history WHERE file_id = ?", (file_id,))
        conn.execute("DELETE FROM analysis_reports WHERE file_id = ?", (file_id,))
        conn.execute("DELETE FROM extracted_fields WHERE file_id = ?", (file_id,))
        conn.execute("DELETE FROM contract_texts WHERE file_id = ?", (file_id,))
        conn.execute(
            "DELETE FROM files WHERE file_id = ? AND user_id = ?",
            (file_id, user_id),
        )
        conn.commit()
        return stored_path


def purge_guest_data(max_age_hours: float = 24.0) -> List[str]:
    """清理游客（user_id IS NULL）遗留的合同与运行记录。

    隐私约束：未登录用户不留任何历史记录——
    - 游客上传的 files 及其子表数据（contract_texts/extracted_fields/
      analysis_reports/ask_history）超过时限后全部删除
    - 游客发起的 agent_runs 及其事件/工具调用/审批/产物/记忆/审计记录一并删除
    - 超过时限（默认 24 小时）以保证正在进行中的游客审查不受影响
    - 物理文件删除由调用方（main.startup）根据返回的路径列表处理

    Returns:
        删除的物理文件路径列表
    """
    cutoff = (
        datetime.utcnow() - timedelta(hours=max_age_hours)
    ).isoformat() + "Z"

    removed_paths: List[str] = []
    with get_connection() as conn:
        # 收集待删的物理文件路径
        cur = conn.execute(
            "SELECT file_id, stored_path FROM files WHERE user_id IS NULL AND created_at < ?",
            (cutoff,),
        )
        guest_files = [dict(r) for r in cur.fetchall()]
        # 收集待删的游客 run
        cur = conn.execute(
            "SELECT run_id FROM agent_runs WHERE user_id IS NULL AND created_at < ?",
            (cutoff,),
        )
        guest_run_ids = [r["run_id"] for r in cur.fetchall()]

        if not guest_files and not guest_run_ids:
            return []

        # 删除游客 run 的全部子表
        for run_id in guest_run_ids:
            for table in (
                "agent_events", "agent_tool_calls", "agent_approvals",
                "agent_artifacts", "agent_memory", "agent_audit_logs",
            ):
                conn.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))
        conn.execute(
            "DELETE FROM agent_runs WHERE user_id IS NULL AND created_at < ?",
            (cutoff,),
        )
        # 删除游客 file 的全部子表（按时间条件整体删除）
        for table in ("ask_history", "analysis_reports", "extracted_fields", "contract_texts"):
            conn.execute(
                f"DELETE FROM {table} WHERE file_id IN "
                "(SELECT file_id FROM files WHERE user_id IS NULL AND created_at < ?)",
                (cutoff,),
            )
        for f in guest_files:
            if f.get("stored_path"):
                removed_paths.append(f["stored_path"])
        conn.execute(
            "DELETE FROM files WHERE user_id IS NULL AND created_at < ?",
            (cutoff,),
        )
        conn.commit()
    return removed_paths


def list_files_by_user(user_id: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """列出某用户的全部已分析文件，按时间倒序。带 analysis_report 关联。"""
    sql = (
        "SELECT f.file_id, f.filename, f.created_at, "
        "       r.contract_type, r.overall_risk, r.risk_score, r.clauses_json "
        "FROM files f "
        "LEFT JOIN analysis_reports r ON r.file_id = f.file_id "
        "WHERE f.user_id = ? "
        "ORDER BY f.created_at DESC"
    )
    params: list = [user_id]
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    with get_connection() as conn:
        cur = conn.execute(sql, params)
        rows = cur.fetchall()

    result = []
    for r in rows:
        item = dict(r)
        if item.get("clauses_json"):
            try:
                clauses = json.loads(item["clauses_json"])
                # 统计 high 风险数
                item["high_risk_count"] = sum(
                    1 for c in clauses if c.get("risk_level") == "high"
                )
            except json.JSONDecodeError:
                item["high_risk_count"] = 0
        else:
            item["high_risk_count"] = 0
        result.append(item)
    return result


# ===================== 第二阶段：Agent Run 持久化 =====================


# -------------------------- agent_runs --------------------------

def create_agent_run(
    run_id: str,
    file_id: str,
    user_id: Optional[str],
    goal: str,
    status: str,
    plan: List[Dict[str, Any]],
    started_at: float,
    context: Optional[Dict[str, Any]] = None,
) -> None:
    """插入一条 agent_run 记录。"""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO agent_runs
                (run_id, file_id, user_id, goal, status, plan_json, steps_status_json,
                 context_json, cited_laws_json, tool_stats_json, cost_json,
                 started_at, finished_at, elapsed_ms, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, ?)
            """,
            (
                run_id, file_id, user_id, goal, status,
                json.dumps(plan, ensure_ascii=False),
                "{}",
                json.dumps(context or {}, ensure_ascii=False),
                "[]", "{}", "{}",
                started_at,
                now_iso(), now_iso(),
            ),
        )
        conn.commit()


def update_agent_run(
    run_id: str,
    status: Optional[str] = None,
    plan: Optional[List[Dict[str, Any]]] = None,
    steps_status: Optional[Dict[str, str]] = None,
    context: Optional[Dict[str, Any]] = None,
    cited_laws: Optional[List[str]] = None,
    tool_stats: Optional[Dict[str, Any]] = None,
    cost: Optional[Dict[str, Any]] = None,
    finished_at: Optional[float] = None,
    elapsed_ms: Optional[int] = None,
) -> None:
    """局部更新 agent_run。仅传非 None 的字段。"""
    fields: List[str] = []
    params: List[Any] = []
    if status is not None:
        fields.append("status = ?")
        params.append(status)
    if plan is not None:
        fields.append("plan_json = ?")
        params.append(json.dumps(plan, ensure_ascii=False))
    if steps_status is not None:
        fields.append("steps_status_json = ?")
        params.append(json.dumps(steps_status, ensure_ascii=False))
    if context is not None:
        fields.append("context_json = ?")
        params.append(json.dumps(context, ensure_ascii=False))
    if cited_laws is not None:
        fields.append("cited_laws_json = ?")
        params.append(json.dumps(cited_laws, ensure_ascii=False))
    if tool_stats is not None:
        fields.append("tool_stats_json = ?")
        params.append(json.dumps(tool_stats, ensure_ascii=False))
    if cost is not None:
        fields.append("cost_json = ?")
        params.append(json.dumps(cost, ensure_ascii=False))
    if finished_at is not None:
        fields.append("finished_at = ?")
        params.append(finished_at)
    if elapsed_ms is not None:
        fields.append("elapsed_ms = ?")
        params.append(elapsed_ms)
    if not fields:
        return
    fields.append("updated_at = ?")
    params.append(now_iso())
    params.append(run_id)
    with get_connection() as conn:
        conn.execute(
            f"UPDATE agent_runs SET {', '.join(fields)} WHERE run_id = ?",
            params,
        )
        conn.commit()


def get_agent_run(run_id: str) -> Optional[Dict[str, Any]]:
    """读取 Run，还原 JSON 字段。"""
    with get_connection() as conn:
        cur = conn.execute("SELECT * FROM agent_runs WHERE run_id = ?", (run_id,))
        row = cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d["plan"] = json.loads(d.get("plan_json") or "[]")
        d["steps_status"] = json.loads(d.get("steps_status_json") or "{}")
        d["context"] = json.loads(d.get("context_json") or "{}")
        d["cited_laws"] = json.loads(d.get("cited_laws_json") or "[]")
        d["tool_stats"] = json.loads(d.get("tool_stats_json") or "{}")
        d["cost"] = json.loads(d.get("cost_json") or "{}")
        return d


def list_agent_runs(
    user_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """列出 Run。不传 user_id 表示全部。按创建时间倒序。"""
    sql = (
        "SELECT run_id, file_id, user_id, goal, status, elapsed_ms, "
        "       cost_json, started_at, finished_at, created_at "
        "FROM agent_runs "
    )
    params: List[Any] = []
    if user_id:
        sql += "WHERE user_id = ? "
        params.append(user_id)
    sql += "ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with get_connection() as conn:
        cur = conn.execute(sql, params)
        rows = cur.fetchall()
    result = []
    for r in rows:
        item = dict(r)
        try:
            item["cost"] = json.loads(item.get("cost_json") or "{}")
        except json.JSONDecodeError:
            item["cost"] = {}
        item.pop("cost_json", None)
        result.append(item)
    return result


def list_agent_runs_with_details(
    user_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """列出 Run 并附带文件名、合同类型、风险评分（第三阶段：运行历史增强）。

    LEFT JOIN files 取 filename，LEFT JOIN analysis_reports 取
    contract_type/overall_risk/risk_score。无报告时这些字段为 None。
    """
    sql = (
        "SELECT r.run_id, r.file_id, r.user_id, r.goal, r.status, r.elapsed_ms, "
        "       r.started_at, r.finished_at, r.created_at, "
        "       f.filename AS filename, "
        "       ar.contract_type AS contract_type, "
        "       ar.overall_risk AS overall_risk, "
        "       ar.risk_score AS risk_score "
        "FROM agent_runs r "
        "LEFT JOIN files f ON r.file_id = f.file_id "
        "LEFT JOIN analysis_reports ar ON r.file_id = ar.file_id "
    )
    params: List[Any] = []
    if user_id:
        sql += "WHERE r.user_id = ? "
        params.append(user_id)
    sql += "ORDER BY r.created_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with get_connection() as conn:
        cur = conn.execute(sql, params)
        rows = cur.fetchall()
    return [dict(r) for r in rows]


def list_reports(
    user_id: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """列出审查报告（第三阶段：我的报告）。

    关联 files 取 filename，关联 agent_runs 取 run_id（取最新一个同 file_id 的 Run）。
    按 report 创建时间倒序。
    """
    sql = (
        "SELECT ar.file_id, ar.contract_type, ar.overall_risk, ar.risk_score, "
        "       ar.created_at, f.filename AS filename, "
        "       (SELECT r.run_id FROM agent_runs r WHERE r.file_id = ar.file_id "
        "         ORDER BY r.created_at DESC LIMIT 1) AS run_id "
        "FROM analysis_reports ar "
        "LEFT JOIN files f ON ar.file_id = f.file_id "
    )
    params: List[Any] = []
    if user_id:
        sql += "WHERE f.user_id = ? "
        params.append(user_id)
    sql += "ORDER BY ar.created_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with get_connection() as conn:
        cur = conn.execute(sql, params)
        rows = cur.fetchall()
    return [dict(r) for r in rows]


# -------------------------- agent_events --------------------------

def append_agent_event(
    run_id: str,
    seq: int,
    event_type: str,
    payload: Dict[str, Any],
) -> int:
    """追加事件到 agent_events 表，返回自增 id。"""
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_events (run_id, seq, type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (run_id, seq, event_type,
             json.dumps(payload, ensure_ascii=False), now_iso()),
        )
        conn.commit()
        return cur.lastrowid


def list_agent_events(
    run_id: str, from_seq: int = 0, limit: int = 5000
) -> List[Dict[str, Any]]:
    """读取 Run 的事件流，支持 from_seq 增量恢复。按 seq 升序。"""
    with get_connection() as conn:
        cur = conn.execute(
            """
            SELECT id, run_id, seq, type, payload_json, created_at
            FROM agent_events
            WHERE run_id = ? AND seq > ?
            ORDER BY seq ASC
            LIMIT ?
            """,
            (run_id, from_seq, limit),
        )
        rows = cur.fetchall()
    result = []
    for r in rows:
        d = dict(r)
        payload = json.loads(d.get("payload_json") or "{}")
        # 还原为前端期望的扁平结构：{type, run_id, seq, event_id, **payload}
        evt = {"type": d["type"], "run_id": d["run_id"],
               "seq": d["seq"], "event_id": d["id"]}
        evt.update(payload)
        result.append(evt)
    return result


def get_agent_event_seq(run_id: str) -> int:
    """读取 Run 当前最大 seq（用于新建事件时分配序号）。"""
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM agent_events WHERE run_id = ?",
            (run_id,),
        )
        return int(cur.fetchone()[0] or 0)


# -------------------------- agent_tool_calls --------------------------

def upsert_tool_call(
    run_id: str,
    step_id: str,
    tool: str,
    title: Optional[str],
    status: str,
    summary: Optional[str] = None,
    error: Optional[str] = None,
    raw_output: Optional[Dict[str, Any]] = None,
    started_at: Optional[str] = None,
    finished_at: Optional[str] = None,
    duration_ms: Optional[int] = None,
    retry_count: Optional[int] = None,
) -> None:
    """upsert 工具调用记录。同一 run_id + step_id 视为同一条。"""
    with get_connection() as conn:
        # 先查询是否已存在
        cur = conn.execute(
            "SELECT id FROM agent_tool_calls WHERE run_id = ? AND step_id = ?",
            (run_id, step_id),
        )
        existing = cur.fetchone()
        if existing:
            fields: List[str] = []
            params: List[Any] = []
            if tool is not None:
                fields.append("tool = ?"); params.append(tool)
            if title is not None:
                fields.append("title = ?"); params.append(title)
            if status is not None:
                fields.append("status = ?"); params.append(status)
            if summary is not None:
                fields.append("summary = ?"); params.append(summary)
            if error is not None:
                fields.append("error = ?"); params.append(error)
            if raw_output is not None:
                fields.append("raw_output_json = ?")
                params.append(json.dumps(raw_output, ensure_ascii=False))
            if started_at is not None:
                fields.append("started_at = ?"); params.append(started_at)
            if finished_at is not None:
                fields.append("finished_at = ?"); params.append(finished_at)
            if duration_ms is not None:
                fields.append("duration_ms = ?"); params.append(duration_ms)
            if retry_count is not None:
                fields.append("retry_count = ?"); params.append(retry_count)
            if fields:
                params.extend([run_id, step_id])
                conn.execute(
                    f"UPDATE agent_tool_calls SET {', '.join(fields)} "
                    "WHERE run_id = ? AND step_id = ?",
                    params,
                )
        else:
            conn.execute(
                """
                INSERT INTO agent_tool_calls
                    (run_id, step_id, tool, title, status, summary, error,
                     raw_output_json, started_at, finished_at, duration_ms, retry_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id, step_id, tool, title, status, summary, error,
                    json.dumps(raw_output, ensure_ascii=False) if raw_output else None,
                    started_at, finished_at, duration_ms or 0, retry_count or 0,
                ),
            )
        conn.commit()


def get_tool_call(run_id: str, step_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM agent_tool_calls WHERE run_id = ? AND step_id = ?",
            (run_id, step_id),
        )
        row = cur.fetchone()
        if not row:
            return None
        d = dict(row)
        if d.get("raw_output_json"):
            try:
                d["raw_output"] = json.loads(d["raw_output_json"])
            except json.JSONDecodeError:
                d["raw_output"] = None
        return d


def list_tool_calls(run_id: str) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM agent_tool_calls WHERE run_id = ? ORDER BY id ASC",
            (run_id,),
        )
        rows = cur.fetchall()
    result = []
    for r in rows:
        d = dict(r)
        if d.get("raw_output_json"):
            try:
                d["raw_output"] = json.loads(d["raw_output_json"])
            except json.JSONDecodeError:
                d["raw_output"] = None
        result.append(d)
    return result


# -------------------------- agent_approvals --------------------------

def create_approval(
    approval_id: str,
    run_id: str,
    step_id: str,
    scope: Optional[str],
    title: Optional[str],
    timeout_ms: Optional[int] = None,
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO agent_approvals
                (approval_id, run_id, step_id, scope, title, status,
                 decision, decided_at, timeout_ms, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending', NULL, NULL, ?, ?)
            """,
            (approval_id, run_id, step_id, scope, title, timeout_ms, now_iso()),
        )
        conn.commit()


def update_approval(
    approval_id: str,
    status: str,
    decision: Optional[str] = None,
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE agent_approvals
            SET status = ?, decision = ?, decided_at = ?
            WHERE approval_id = ?
            """,
            (status, decision, now_iso() if decision else None, approval_id),
        )
        conn.commit()


def get_approval(approval_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM agent_approvals WHERE approval_id = ?",
            (approval_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def list_approvals_by_run(run_id: str) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM agent_approvals WHERE run_id = ? ORDER BY created_at ASC",
            (run_id,),
        )
        return [dict(r) for r in cur.fetchall()]


# -------------------------- agent_artifacts --------------------------

def save_artifact(
    artifact_id: str,
    run_id: str,
    type_: str,
    title: Optional[str],
    file_id: Optional[str],
    data: Dict[str, Any],
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO agent_artifacts
                (id, run_id, type, title, file_id, data_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                type = excluded.type,
                title = excluded.title,
                file_id = excluded.file_id,
                data_json = excluded.data_json
            """,
            (artifact_id, run_id, type_, title, file_id,
             json.dumps(data, ensure_ascii=False), now_iso()),
        )
        conn.commit()


def list_artifacts_by_run(run_id: str) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cur = conn.execute(
            "SELECT * FROM agent_artifacts WHERE run_id = ? ORDER BY created_at ASC",
            (run_id,),
        )
        rows = cur.fetchall()
    result = []
    for r in rows:
        d = dict(r)
        try:
            d["data"] = json.loads(d.get("data_json") or "{}")
        except json.JSONDecodeError:
            d["data"] = {}
        result.append(d)
    return result


# -------------------------- agent_memory --------------------------

def add_memory(
    run_id: str,
    kind: str,
    content: str,
    source: Optional[str] = None,
) -> int:
    """添加记忆。kind ∈ {run_context, case_context, cited_law}。返回 id。"""
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_memory (run_id, kind, content, source, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (run_id, kind, content, source, now_iso()),
        )
        conn.commit()
        return cur.lastrowid


def list_memory(run_id: str, kind: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        if kind:
            cur = conn.execute(
                "SELECT * FROM agent_memory WHERE run_id = ? AND kind = ? ORDER BY id ASC",
                (run_id, kind),
            )
        else:
            cur = conn.execute(
                "SELECT * FROM agent_memory WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            )
        return [dict(r) for r in cur.fetchall()]


def delete_memory(memory_id: int) -> bool:
    with get_connection() as conn:
        cur = conn.execute(
            "DELETE FROM agent_memory WHERE id = ?", (memory_id,)
        )
        conn.commit()
        return cur.rowcount > 0


# ===================== 第三阶段：审计日志 + 级联删除 =====================


# -------------------------- agent_audit_logs --------------------------

def save_audit_log(
    run_id: str,
    action: str,
    target: Optional[str],
    operator: str,
    result: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> int:
    """追加一条审计记录。operator ∈ {user, agent, system}。

    审计记录只读、不可删除（无 delete 接口）。
    """
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_audit_logs
                (run_id, action, target, operator, result, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id, action, target, operator, result,
                json.dumps(metadata or {}, ensure_ascii=False), now_iso(),
            ),
        )
        conn.commit()
        return cur.lastrowid


def list_audit_logs(
    run_id: str,
    action_filter: Optional[str] = None,
    limit: int = 500,
) -> List[Dict[str, Any]]:
    """读取 Run 的审计记录，按时间倒序。可按 action 筛选。"""
    sql = (
        "SELECT id, run_id, action, target, operator, result, "
        "       metadata_json, created_at "
        "FROM agent_audit_logs WHERE run_id = ? "
    )
    params: List[Any] = [run_id]
    if action_filter:
        sql += "AND action = ? "
        params.append(action_filter)
    sql += "ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with get_connection() as conn:
        cur = conn.execute(sql, params)
        rows = cur.fetchall()
    result = []
    for r in rows:
        d = dict(r)
        try:
            d["metadata"] = json.loads(d.get("metadata_json") or "{}")
        except json.JSONDecodeError:
            d["metadata"] = {}
        d.pop("metadata_json", None)
        result.append(d)
    return result


def delete_agent_run_cascade(run_id: str) -> bool:
    """级联删除一个 Run 的全部数据（含审计日志）。

    用于阶段3"删除历史记录"。返回是否删了主记录。
    """
    with get_connection() as conn:
        # 先查主记录是否存在
        cur = conn.execute(
            "SELECT run_id FROM agent_runs WHERE run_id = ?", (run_id,)
        )
        if not cur.fetchone():
            return False
        # 级联清理所有子表
        conn.execute("DELETE FROM agent_events WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM agent_tool_calls WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM agent_approvals WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM agent_artifacts WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM agent_memory WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM agent_audit_logs WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM agent_runs WHERE run_id = ?", (run_id,))
        conn.commit()
        return True
