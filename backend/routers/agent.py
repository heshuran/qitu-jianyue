"""Agent Run 控制台 API（第二阶段）。

端点：
- POST   /api/agent/runs                          创建 Run（body: {file_id}）
- GET    /api/agent/runs                          列出 Run（?limit&offset）
- GET    /api/agent/runs/{run_id}                 获取 Run 状态快照
- GET    /api/agent/runs/{run_id}/events          SSE 订阅事件流（?from_seq=NNN 增量恢复）
- POST   /api/agent/runs/{run_id}/plan/approve    批准计划
- POST   /api/agent/runs/{run_id}/plan/reject     拒绝计划
- POST   /api/agent/runs/{run_id}/approvals/{approval_id}  决定审批
- POST   /api/agent/runs/{run_id}/control         控制（pause/resume/stop/cancel）
- POST   /api/agent/runs/{run_id}/ask             追问
- POST   /api/agent/runs/{run_id}/retry           重试整个 Run（从头）
- POST   /api/agent/runs/{run_id}/steps/{step_id}/retry  重试某步骤
- POST   /api/agent/runs/{run_id}/steps/{step_id}/skip   跳过某步骤
- GET    /api/agent/runs/{run_id}/memory          查看记忆（?kind=run_context/case_context/cited_law）
- DELETE /api/agent/runs/{run_id}/memory/{memory_id}  删除某条记忆
- GET    /api/agent/runs/{run_id}/tool_calls/{step_id}/raw  查看工具原始输出
"""
import json
import time
from typing import List, Optional

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..db import repository
from ..services import agent_events, agent_runner
from ..utils import auth as auth_utils

router = APIRouter(prefix="/api/agent", tags=["agent"])


class CreateRunRequest(BaseModel):
    file_id: str


class ApprovalDecisionRequest(BaseModel):
    decision: str  # approved / rejected


class ControlRequest(BaseModel):
    action: str  # pause / resume / stop / cancel


class AskRequest(BaseModel):
    question: str


class CompareRunsRequest(BaseModel):
    run_ids: List[str]


@router.post("/runs")
async def create_run(req: CreateRunRequest, authorization: Optional[str] = Header(None)):
    """创建一个 Run 并立即启动后台 pipeline。

    前端拿到 run_id 后即可订阅 SSE 等待 plan_proposed 事件。
    注：必须 async def，因为 create_run 内部调用 asyncio.create_task，
    需要在主 event loop 上执行；同步 def 会被 FastAPI 丢到线程池，
    那里没有 running event loop。
    """
    file_record = repository.get_file(req.file_id)
    if not file_record:
        raise HTTPException(status_code=404, detail="文件不存在")
    token = auth_utils.parse_bearer(authorization)
    user_id = auth_utils.get_user_id_by_token(token)
    state = agent_runner.manager.create_run(req.file_id, user_id=user_id)
    return {
        "run_id": state.run_id,
        "file_id": state.file_id,
        "goal": state.goal,
        "status": state.status,
        "plan": state.plan,
    }


@router.get("/runs")
def list_runs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    authorization: Optional[str] = Header(None),
):
    """列出 Run。仅登录用户可查看，且只返回当前用户自己的 Run。

    未登录一律返回空列表：游客不留任何历史记录。
    """
    token = auth_utils.parse_bearer(authorization)
    user_id = auth_utils.get_user_id_by_token(token) if token else None
    if not user_id:
        return {"items": [], "total": 0, "limit": limit, "offset": offset}
    items = repository.list_agent_runs(user_id=user_id, limit=limit, offset=offset)
    return {"items": items, "total": len(items), "limit": limit, "offset": offset}


@router.get("/runs/history")
def list_runs_history(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    authorization: Optional[str] = Header(None),
    status: Optional[str] = Query(None),
):
    """运行历史列表（增强版）：附带文件名、合同类型、风险评分。

    必须放在 /runs/{run_id} 之前，避免 history 被当作 run_id。
    可选 ?status=completed 按 Run 状态筛选。支持分页。
    仅登录用户可查看，且只返回当前用户自己的 Run；未登录一律返回空列表。
    """
    token = auth_utils.parse_bearer(authorization)
    user_id = auth_utils.get_user_id_by_token(token) if token else None
    if not user_id:
        return {"items": [], "total": 0, "limit": limit, "offset": offset}
    items = repository.list_agent_runs_with_details(user_id=user_id, limit=limit, offset=offset)
    if status:
        items = [it for it in items if it.get("status") == status]
    return {"items": items, "total": len(items), "limit": limit, "offset": offset}


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    s = agent_runner.manager.get_run(run_id)
    if not s:
        raise HTTPException(status_code=404, detail="Run 不存在")
    elapsed_ms = (
        s.elapsed_ms
        if s.status in agent_runner.TERMINAL_STATES
        else int((time.time() - s.started_at) * 1000)
    )
    # 从 SQLite 拉工具调用记录（带 raw_output）和审批记录
    tool_calls = repository.list_tool_calls(run_id)
    approvals = repository.list_approvals_by_run(run_id)
    return {
        "run_id": s.run_id,
        "file_id": s.file_id,
        "goal": s.goal,
        "status": s.status,
        "elapsed_ms": elapsed_ms,
        "plan": s.plan,
        "steps_status": s.steps_status,
        "artifacts": s.artifacts,
        "cited_laws": s.cited_laws,
        "tool_stats": s.tool_stats,
        "cost": s.cost,
        "failed_step": s.failed_step_id,
        "tool_calls": tool_calls,
        "approvals": approvals,
    }


@router.get("/runs/{run_id}/events")
async def stream_events(run_id: str, from_seq: int = Query(0, ge=0)):
    """SSE 事件流（支持 from_seq 增量恢复）。

    响应 Content-Type: text/event-stream，每条消息格式：
        data: {JSON}\n\n
    每隔 15s 自动发心跳，防止中间代理掐断连接。

    断线重连场景：客户端在重连时带上 last_seq，本接口只回放 seq > from_seq 的事件。
    """
    s = agent_runner.manager.get_run(run_id)
    if not s:
        raise HTTPException(status_code=404, detail="Run 不存在")

    async def event_stream():
        async for evt in agent_events.bus.subscribe(run_id, from_seq=from_seq):
            yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/runs/{run_id}/events/history")
def get_events_history(run_id: str, from_seq: int = Query(0, ge=0)):
    """读取 Run 的持久化事件列表（JSON），用于事件回放。

    与 /events（SSE 流）不同，本接口直接返回已落库的事件数组，
    按 seq 升序。回放前端拿到后按时间顺序逐条重放到时间线。
    """
    s = agent_runner.manager.get_run(run_id)
    if not s and not repository.get_agent_run(run_id):
        raise HTTPException(status_code=404, detail="Run 不存在")
    items = repository.list_agent_events(run_id, from_seq=from_seq, limit=10000)
    return {"items": items, "total": len(items)}


@router.post("/runs/{run_id}/plan/approve")
def approve_plan(run_id: str):
    ok = agent_runner.manager.approve_plan(run_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法批准计划（Run 不存在或状态不对）")
    return {"status": "ok"}


@router.post("/runs/{run_id}/plan/reject")
def reject_plan(run_id: str):
    ok = agent_runner.manager.reject_plan(run_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法拒绝计划")
    return {"status": "ok"}


@router.post("/runs/{run_id}/approvals/{approval_id}")
def decide_approval(run_id: str, approval_id: str, req: ApprovalDecisionRequest):
    if req.decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="decision 必须为 approved/rejected")
    ok = agent_runner.manager.decide_approval(run_id, approval_id, req.decision)
    if not ok:
        raise HTTPException(status_code=400, detail="审批不存在或已结束")
    return {"status": "ok"}


@router.post("/runs/{run_id}/control")
def control_run(run_id: str, req: ControlRequest):
    ok = agent_runner.manager.control(run_id, req.action)
    if not ok:
        raise HTTPException(status_code=400, detail="无法执行该控制操作")
    return {"status": "ok"}


@router.post("/runs/{run_id}/ask")
def ask_run(run_id: str, req: AskRequest):
    s = agent_runner.manager.get_run(run_id)
    if not s:
        raise HTTPException(status_code=404, detail="Run 不存在")
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="问题不能为空")
    answer_data = agent_runner.manager.ask(run_id, req.question.strip())
    return answer_data


@router.post("/runs/{run_id}/retry")
def retry_run(run_id: str):
    """重试整个 Run（从头开始）。"""
    s = agent_runner.manager.get_run(run_id)
    if not s:
        raise HTTPException(status_code=404, detail="Run 不存在")
    if s.status not in (agent_runner.STATE_FAILED, agent_runner.STATE_CANCELLED):
        raise HTTPException(status_code=400, detail="仅失败/取消的 Run 可重试")
    # 复位步骤状态
    for step in s.plan:
        step["status"] = "pending"
        s.steps_status[step["id"]] = "pending"
    s.failed_step_id = None
    s.cancelled = False
    s.plan_approved.set()  # 视为已批准（用户主动 retry 表示继续）
    s.cost["tool_retries"] = s.cost.get("tool_retries", 0) + 1
    repository.update_agent_run(
        run_id, status=agent_runner.STATE_EXECUTING,
        plan=s.plan, steps_status=s.steps_status,
        cost=s.cost,
    )
    # 重启 pipeline
    existing = agent_runner.manager._tasks.get(run_id)
    if existing and not existing.done():
        existing.cancel()
    import asyncio
    agent_runner.manager._tasks[run_id] = asyncio.create_task(
        agent_runner.manager._run_pipeline(s)
    )
    agent_events.emit_event(run_id, "status_changed", status=agent_runner.STATE_EXECUTING)
    agent_runner.manager._audit(run_id, "run_retried", "run", "user", "retried")
    return {"status": "ok", "run_id": run_id}


@router.post("/runs/{run_id}/steps/{step_id}/retry")
def retry_step(run_id: str, step_id: str):
    ok = agent_runner.manager.retry_step(run_id, step_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法重试该步骤（Run 不存在/状态不允许/步骤不存在）")
    return {"status": "ok", "run_id": run_id, "step_id": step_id}


@router.post("/runs/{run_id}/steps/{step_id}/skip")
def skip_step(run_id: str, step_id: str):
    ok = agent_runner.manager.skip_step(run_id, step_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法跳过该步骤（Run 不存在/状态不允许/步骤不存在）")
    return {"status": "ok", "run_id": run_id, "step_id": step_id}


@router.get("/runs/{run_id}/memory")
def get_memory(run_id: str, kind: Optional[str] = Query(None)):
    """查看记忆。kind 可选：run_context / case_context / cited_law。"""
    s = agent_runner.manager.get_run(run_id)
    if not s:
        raise HTTPException(status_code=404, detail="Run 不存在")
    items = repository.list_memory(run_id, kind=kind)
    return {"items": items, "total": len(items)}


@router.delete("/runs/{run_id}/memory/{memory_id}")
def delete_memory(run_id: str, memory_id: int):
    s = agent_runner.manager.get_run(run_id)
    if not s:
        raise HTTPException(status_code=404, detail="Run 不存在")
    ok = repository.delete_memory(int(memory_id))
    if not ok:
        raise HTTPException(status_code=404, detail="记忆不存在")
    agent_runner.manager._audit(
        run_id, "memory_deleted", target=str(memory_id),
        operator="user", result="deleted",
    )
    return {"status": "ok"}


@router.get("/runs/{run_id}/tool_calls/{step_id}/raw")
def get_tool_call_raw(run_id: str, step_id: str):
    """查看工具调用的原始输出。需要 run_id 归当前用户（暂不做鉴权，与 get_run 一致）。"""
    s = agent_runner.manager.get_run(run_id)
    if not s:
        raise HTTPException(status_code=404, detail="Run 不存在")
    record = repository.get_tool_call(run_id, step_id)
    if not record:
        raise HTTPException(status_code=404, detail="工具调用记录不存在")
    return {
        "step_id": step_id,
        "tool": record.get("tool"),
        "status": record.get("status"),
        "summary": record.get("summary"),
        "error": record.get("error"),
        "raw_output": record.get("raw_output"),
        "duration_ms": record.get("duration_ms"),
        "retry_count": record.get("retry_count"),
    }


# ===================== 第三阶段：审计日志 =====================


@router.get("/runs/{run_id}/audit")
def get_audit_logs(
    run_id: str,
    action: Optional[str] = Query(None),
    limit: int = Query(500, ge=1, le=2000),
):
    """查看 Run 的审计日志。可选 ?action=xxx 按类型筛选，按时间倒序。

    审计记录只读，不可删除。涵盖：
    run_created / plan_approved / plan_rejected / approval_decided /
    run_controlled / tool_called / run_completed / run_failed /
    step_retried / step_skipped / user_asked / run_retried / memory_deleted
    """
    s = agent_runner.manager.get_run(run_id)
    if not s:
        raise HTTPException(status_code=404, detail="Run 不存在")
    items = repository.list_audit_logs(run_id, action_filter=action, limit=limit)
    return {"items": items, "total": len(items)}


# ===================== 第三阶段：运行历史增强 =====================


@router.delete("/runs/{run_id}")
def delete_run(run_id: str):
    """删除 Run（级联删除事件/工具调用/审批/产物/记忆/审计日志）。

    若 Run 仍在运行（非终态），先停止后台任务再删除。
    """
    s = agent_runner.manager.get_run(run_id)
    if s:
        # 标记取消，停止后台任务
        s.cancelled = True
        if run_id in agent_runner.manager._tasks:
            task = agent_runner.manager._tasks[run_id]
            if not task.done():
                task.cancel()
            agent_runner.manager._tasks.pop(run_id, None)
        agent_runner.manager._runs.pop(run_id, None)
        agent_events.bus.unregister(run_id)
    # 持久化级联删除
    ok = repository.delete_agent_run_cascade(run_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Run 不存在")
    return {"status": "ok", "run_id": run_id}


@router.post("/runs/{run_id}/clone")
async def clone_run(run_id: str, authorization: Optional[str] = Header(None)):
    """基于已有 Run 的 file_id 创建一个全新 Run（"基于此合同重新审查"）。

    新 Run 独立走完整流程，不继承原 Run 的状态/记忆。
    """
    s = agent_runner.manager.get_run(run_id)
    if not s and not repository.get_agent_run(run_id):
        raise HTTPException(status_code=404, detail="Run 不存在")
    # 取原 Run 的 file_id
    orig = repository.get_agent_run(run_id)
    file_id = (orig or {}).get("file_id") or (s.file_id if s else None)
    if not file_id:
        raise HTTPException(status_code=400, detail="无法获取原 Run 的 file_id")
    file_record = repository.get_file(file_id)
    if not file_record:
        raise HTTPException(status_code=400, detail="原合同文件已不存在")
    token = auth_utils.parse_bearer(authorization)
    user_id = auth_utils.get_user_id_by_token(token) if token else None
    new_state = agent_runner.manager.create_run(file_id, user_id=user_id)
    return {
        "run_id": new_state.run_id,
        "file_id": new_state.file_id,
        "goal": new_state.goal,
        "status": new_state.status,
        "plan": new_state.plan,
    }


@router.post("/runs/compare")
def compare_runs(req: CompareRunsRequest):
    """多份对比（第三阶段）：横向对比 2-5 份历史 Run 的审查结果。

    对比维度：风险评分、风险等级、合同类型、引用法条、关键产物。
    差异由前端按维度高亮，本接口只返回各 Run 的结构化数据。
    """
    run_ids = req.run_ids or []
    if len(run_ids) < 2:
        raise HTTPException(status_code=400, detail="至少选择 2 份 Run 进行对比")
    if len(run_ids) > 5:
        raise HTTPException(status_code=400, detail="最多支持 5 份 Run 对比")

    items = []
    for rid in run_ids:
        run = repository.get_agent_run(rid)
        if not run:
            raise HTTPException(status_code=404, detail=f"Run 不存在：{rid}")
        file_id = run.get("file_id")
        file_record = repository.get_file(file_id) if file_id else None
        filename = file_record.get("filename") if file_record else (run.get("goal") or rid)
        report = repository.get_analysis_report(file_id) if file_id else None
        # 引用法条（cited_laws 字段为 list[str]）
        cited_laws = run.get("cited_laws") or []
        items.append({
            "run_id": rid,
            "file_id": file_id,
            "filename": filename,
            "status": run.get("status"),
            "contract_type": report.get("contract_type") if report else None,
            "overall_risk": report.get("overall_risk") if report else None,
            "risk_score": report.get("risk_score") if report else None,
            "cited_laws": cited_laws,
            "elapsed_ms": run.get("elapsed_ms"),
            "created_at": run.get("created_at"),
            "clauses_count": len((report.get("clauses") or []) if report else []),
        })
    return {"items": items, "total": len(items)}


@router.get("/reports")
def list_reports(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    authorization: Optional[str] = Header(None),
):
    """我的报告列表（第三阶段）：关联 file_id/run_id/合同类型/风险评分。"""
    token = auth_utils.parse_bearer(authorization)
    user_id = auth_utils.get_user_id_by_token(token) if token else None
    items = repository.list_reports(user_id=user_id, limit=limit, offset=offset)
    return {"items": items, "total": len(items), "limit": limit, "offset": offset}
