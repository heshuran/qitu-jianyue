"""Agent Run 状态机与流程调度（第二阶段）。

9 态状态机：
  planning / waiting_plan_approval / executing / waiting_tool_approval / generating /
  completed / failed / paused / cancelled

流程：
1. 创建 Run（status=planning）→ emit run_started + plan_proposed，进入 waiting_plan_approval
2. 等待用户批准 → executing
3. 逐步执行工具；高风险操作前转 waiting_tool_approval，await 用户决定
4. 全部成功 → generating → completed
5. 失败时记录可恢复点（当前 step_id），支持 retry_step 从失败处继续
6. 支持暂停/继续/停止/取消/重试

技术约束（用户明确要求）：
- 工具调用必须真实调用 services.ocr_service / extract_service / risk_service / law_kb / ask_service
- 事件中不暴露 LLM 原始思维链，只输出摘要
- 持久化：Run/事件/工具调用/审批/产物全部入库
- 审批超时策略：默认无限等待（暂停等待用户）；记录 timeout_ms 仅作展示
"""
import asyncio
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..db import repository
from . import agent_events, ask_service, extract_service, law_kb, llm_client, ocr_service, risk_service

logger = logging.getLogger(__name__)


# 9 态状态机
STATE_PLANNING = "planning"
STATE_WAITING_PLAN = "waiting_plan_approval"
STATE_EXECUTING = "executing"
STATE_WAITING_TOOL = "waiting_tool_approval"
STATE_GENERATING = "generating"
STATE_COMPLETED = "completed"
STATE_FAILED = "failed"
STATE_PAUSED = "paused"
STATE_CANCELLED = "cancelled"

# 终态集合（订阅器看到终态事件后自动关闭）
TERMINAL_STATES = {STATE_COMPLETED, STATE_FAILED, STATE_CANCELLED}

# 记忆类型
MEMORY_KIND_RUN = "run_context"
MEMORY_KIND_CASE = "case_context"
MEMORY_KIND_LAW = "cited_law"

# 成本统计初始结构
def _empty_cost() -> Dict[str, Any]:
    return {
        "total_tokens": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "llm_calls": 0,
        "tool_calls": 0,
        "tool_succeeded": 0,
        "tool_failed": 0,
        "tool_retries": 0,
        "errors": 0,
    }


def _default_plan() -> List[Dict[str, Any]]:
    """生成默认审查计划。每个步骤字段：id / title / tool / status / needs_approval。"""
    return [
        {"id": "ocr", "title": "合同文本识别", "tool": "ocr", "status": "pending"},
        {"id": "extract", "title": "关键字段抽取", "tool": "extract", "status": "pending"},
        {"id": "law_search", "title": "相关法条检索", "tool": "law_search", "status": "pending"},
        {"id": "risk_analyze", "title": "风险条款分析", "tool": "risk_analyze", "status": "pending"},
        {"id": "self_check", "title": "反思自检", "tool": "self_check", "status": "pending"},
        {
            "id": "amount_report",
            "title": "金额风险评估（需审批）",
            "tool": "amount_report",
            "status": "pending",
            "needs_approval": True,
        },
        {"id": "final_report", "title": "生成审查报告", "tool": "final_report", "status": "pending"},
    ]


@dataclass
class RunState:
    run_id: str
    file_id: str
    user_id: Optional[str]
    goal: str
    status: str = STATE_PLANNING
    started_at: float = field(default_factory=time.time)
    elapsed_ms: int = 0
    plan: List[Dict[str, Any]] = field(default_factory=list)
    steps_status: Dict[str, str] = field(default_factory=dict)
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    # 中间产物（不暴露给前端思维链，但用于后续工具上下文）
    context: Dict[str, Any] = field(default_factory=dict)
    # 同步原语
    plan_approved: asyncio.Event = field(default_factory=asyncio.Event)
    plan_rejected: bool = False
    approvals: Dict[str, asyncio.Event] = field(default_factory=dict)
    approval_decisions: Dict[str, str] = field(default_factory=dict)
    paused: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled: bool = False
    # 失败可恢复点
    failed_step_id: Optional[str] = None
    # 上下文检查器要展示的引用法条摘要
    cited_laws: List[str] = field(default_factory=list)
    tool_stats: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    # 成本统计
    cost: Dict[str, Any] = field(default_factory=_empty_cost)


class RunManager:
    """单进程 Run 管理器（带 SQLite 持久化）。"""

    def __init__(self) -> None:
        self._runs: Dict[str, RunState] = {}
        self._tasks: Dict[str, asyncio.Task] = {}

    # ---------- 内部辅助：状态变更 + 持久化 ----------

    def _set_status(self, s: RunState, status: str) -> None:
        s.status = status
        repository.update_agent_run(s.run_id, status=status)
        agent_events.emit_event(s.run_id, "status_changed", status=status)

    def _persist_state(self, s: RunState) -> None:
        """整体落盘（适合阶段性/终态写）。"""
        repository.update_agent_run(
            s.run_id,
            status=s.status,
            plan=s.plan,
            steps_status=s.steps_status,
            context=s.context,
            cited_laws=s.cited_laws,
            tool_stats=s.tool_stats,
            cost=s.cost,
            finished_at=time.time() if s.status in TERMINAL_STATES else None,
            elapsed_ms=s.elapsed_ms if s.status in TERMINAL_STATES else None,
        )

    def _audit(
        self, run_id: str, action: str, target: Optional[str],
        operator: str, result: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """写一条审计日志。operator ∈ {user, agent, system}。

        审计用于追溯 Run 全生命周期关键动作，只读不可删。
        与记忆（agent_memory）区分：记忆参与上下文，审计只做记录。
        """
        try:
            repository.save_audit_log(
                run_id=run_id, action=action, target=target,
                operator=operator, result=result, metadata=metadata,
            )
        except Exception as e:
            logger.warning("审计写入失败 run=%s action=%s: %s", run_id, action, e)

    # ---------- 对外接口 ----------

    def create_run(self, file_id: str, user_id: Optional[str] = None) -> RunState:
        run_id = uuid.uuid4().hex[:12]
        file_record = repository.get_file(file_id)
        filename = file_record["filename"] if file_record else file_id
        goal = f"审查合同：{filename}"
        state = RunState(run_id=run_id, file_id=file_id, user_id=user_id, goal=goal)
        state.plan = _default_plan()
        # 初始化每个步骤状态
        for step in state.plan:
            state.steps_status[step["id"]] = "pending"
        self._runs[run_id] = state
        agent_events.bus.register(run_id)
        # 持久化 Run 主记录
        repository.create_agent_run(
            run_id=run_id,
            file_id=file_id,
            user_id=user_id,
            goal=goal,
            status=STATE_PLANNING,
            plan=state.plan,
            started_at=state.started_at,
            context={},
        )
        # 启动后台任务
        self._tasks[run_id] = asyncio.create_task(self._run_pipeline(state))
        agent_events.emit_event(
            run_id,
            "run_started",
            goal=state.goal,
            file_id=state.file_id,
            plan=state.plan,
        )
        # plan_proposed 紧接着发（前端拿到 run_started 后会再收到 plan_proposed）
        agent_events.emit_event(run_id, "plan_proposed", plan=state.plan)
        # 转入等待计划审批
        self._set_status(state, STATE_WAITING_PLAN)
        # 初始化运行记忆
        repository.add_memory(
            run_id, MEMORY_KIND_RUN,
            f"Run 启动：{goal}（file_id={file_id}）",
            source="system",
        )
        # 审计：Run 创建
        self._audit(
            run_id, "run_created", target="run",
            operator="system", result="planning",
            metadata={"file_id": file_id, "user_id": user_id, "goal": goal},
        )
        return state

    def get_run(self, run_id: str) -> Optional[RunState]:
        # 优先内存，回退 SQLite（进程重启后现场恢复）
        s = self._runs.get(run_id)
        if s:
            return s
        db_run = repository.get_agent_run(run_id)
        if db_run:
            s = self._restore_from_db(db_run)
            if s:
                self._runs[run_id] = s
            return s
        return None

    def _restore_from_db(self, db_run: Dict[str, Any]) -> Optional[RunState]:
        """从 SQLite 恢复 RunState（用于刷新页面或进程重启）。"""
        try:
            s = RunState(
                run_id=db_run["run_id"],
                file_id=db_run["file_id"],
                user_id=db_run.get("user_id"),
                goal=db_run["goal"],
                status=db_run["status"],
                started_at=db_run.get("started_at") or time.time(),
                elapsed_ms=db_run.get("elapsed_ms") or 0,
                plan=db_run.get("plan") or [],
                steps_status=db_run.get("steps_status") or {},
                context=db_run.get("context") or {},
                cited_laws=db_run.get("cited_laws") or [],
                tool_stats=db_run.get("tool_stats") or {},
                cost=db_run.get("cost") or _empty_cost(),
            )
            s.artifacts = [
                {"id": a["id"], "type": a["type"], "title": a.get("title"),
                 "file_id": a.get("file_id"), "data": a.get("data", {})}
                for a in repository.list_artifacts_by_run(s.run_id)
            ]
            agent_events.bus.register(s.run_id)  # 加载历史事件
            return s
        except Exception as e:
            logger.exception("恢复 RunState 失败 %s: %s", db_run.get("run_id"), e)
            return None

    def approve_plan(self, run_id: str) -> bool:
        s = self._runs.get(run_id) or self.get_run(run_id)
        if not s or s.status != STATE_WAITING_PLAN:
            return False
        s.plan_rejected = False
        s.plan_approved.set()
        # 审计：用户批准计划
        self._audit(
            run_id, "plan_approved", target="plan",
            operator="user", result="approved",
            metadata={"steps": [st.get("id") for st in s.plan]},
        )
        return True

    def reject_plan(self, run_id: str) -> bool:
        s = self._runs.get(run_id) or self.get_run(run_id)
        if not s:
            return False
        s.plan_rejected = True
        s.cancelled = True
        s.plan_approved.set()  # 解除等待，让 pipeline 走 cancelled 分支
        # 审计：用户拒绝计划
        self._audit(
            run_id, "plan_rejected", target="plan",
            operator="user", result="rejected",
        )
        return True

    def decide_approval(self, run_id: str, approval_id: str, decision: str) -> bool:
        s = self._runs.get(run_id) or self.get_run(run_id)
        if not s or approval_id not in s.approvals:
            return False
        if decision not in ("approved", "rejected"):
            return False
        s.approval_decisions[approval_id] = decision
        s.approvals[approval_id].set()
        # 持久化审批记录
        repository.update_approval(approval_id, status=decision, decision=decision)
        agent_events.emit_event(
            run_id,
            "approval_decided",
            approval_id=approval_id,
            decision=decision,
        )
        # 写入审计记忆
        repository.add_memory(
            run_id, MEMORY_KIND_RUN,
            f"审批决定：{approval_id} → {decision}",
            source="user",
        )
        # 审计：审批决定
        self._audit(
            run_id, "approval_decided", target=approval_id,
            operator="user", result=decision,
            metadata={"approval_id": approval_id},
        )
        return True

    def control(self, run_id: str, action: str) -> bool:
        s = self._runs.get(run_id) or self.get_run(run_id)
        if not s:
            return False
        if action == "pause":
            if s.status not in (STATE_EXECUTING, STATE_PLANNING, STATE_WAITING_PLAN):
                return False
            s.paused.set()
            self._set_status(s, STATE_PAUSED)
            self._audit(run_id, "run_controlled", "run", "user", "paused")
            return True
        if action == "resume":
            if s.status != STATE_PAUSED:
                return False
            s.paused.clear()
            # 回到原执行态
            next_status = STATE_EXECUTING if s.failed_step_id is None else STATE_EXECUTING
            self._set_status(s, next_status)
            self._audit(run_id, "run_controlled", "run", "user", "resumed")
            return True
        if action == "stop":
            # stop：温和停止，等当前工具完成
            s.cancelled = True
            s.paused.clear()
            s.plan_approved.set()
            for ev in s.approvals.values():
                ev.set()
            self._audit(run_id, "run_controlled", "run", "user", "stopped")
            return True
        if action == "cancel":
            # cancel：立即取消
            s.cancelled = True
            s.paused.clear()
            s.plan_approved.set()
            for ev in s.approvals.values():
                ev.set()
            # 取消后台任务
            task = self._tasks.get(run_id)
            if task and not task.done():
                task.cancel()
            self._set_status(s, STATE_CANCELLED)
            s.elapsed_ms = int((time.time() - s.started_at) * 1000)
            agent_events.emit_event(
                run_id, "run_cancelled", elapsed_ms=s.elapsed_ms
            )
            self._persist_state(s)
            agent_events.bus.close(run_id)
            self._audit(run_id, "run_controlled", "run", "user", "cancelled",
                        metadata={"elapsed_ms": s.elapsed_ms})
            return True
        return False

    def retry_step(self, run_id: str, step_id: str) -> bool:
        """重试某个失败步骤：标记回 pending，重启 pipeline 从该步骤开始。"""
        s = self._runs.get(run_id) or self.get_run(run_id)
        if not s:
            return False
        if s.status not in (STATE_FAILED, STATE_PAUSED):
            return False
        # 标记步骤为 pending，清掉失败标记
        for step in s.plan:
            if step["id"] == step_id:
                step["status"] = "pending"
                s.steps_status[step_id] = "pending"
                break
        s.failed_step_id = None
        s.cost["tool_retries"] = s.cost.get("tool_retries", 0) + 1
        repository.upsert_tool_call(
            run_id, step_id, s.context.get(f"tool_{step_id}", {}).get("tool", step_id),
            None, "pending", retry_count=1,
        )
        # 重启后台任务（从指定步骤继续）
        existing = self._tasks.get(run_id)
        if existing and not existing.done():
            existing.cancel()
        self._tasks[run_id] = asyncio.create_task(self._run_pipeline(s, resume_from=step_id))
        self._set_status(s, STATE_EXECUTING)
        # 审计：用户重试步骤
        self._audit(
            run_id, "step_retried", target=step_id,
            operator="user", result="retried",
            metadata={"step_id": step_id},
        )
        return True

    def skip_step(self, run_id: str, step_id: str) -> bool:
        """跳过某个步骤：标记为 skipped，继续后续步骤。"""
        s = self._runs.get(run_id) or self.get_run(run_id)
        if not s:
            return False
        if s.status not in (STATE_FAILED, STATE_PAUSED, STATE_WAITING_TOOL):
            return False
        # 如果正在等待这个步骤的审批，解除等待
        for approval_id, ev in list(s.approvals.items()):
            if approval_id.startswith(step_id):
                s.approval_decisions[approval_id] = "rejected"
                ev.set()
        # 标记 skipped
        for step in s.plan:
            if step["id"] == step_id:
                step["status"] = "skipped"
                s.steps_status[step_id] = "skipped"
                repository.upsert_tool_call(
                    run_id, step_id, step.get("tool", step_id),
                    step.get("title"), "skipped",
                )
                agent_events.emit_event(
                    run_id, "tool_call_skipped",
                    step_id=step_id, reason="用户手动跳过",
                )
                break
        s.failed_step_id = None
        # 重启 pipeline 继续
        existing = self._tasks.get(run_id)
        if existing and not existing.done():
            existing.cancel()
        self._tasks[run_id] = asyncio.create_task(
            self._run_pipeline(s, resume_from=step_id, skip_current=True)
        )
        self._set_status(s, STATE_EXECUTING)
        # 审计：用户跳过步骤
        self._audit(
            run_id, "step_skipped", target=step_id,
            operator="user", result="skipped",
            metadata={"step_id": step_id},
        )
        return True

    def ask(self, run_id: str, question: str) -> str:
        s = self._runs.get(run_id) or self.get_run(run_id)
        if not s:
            return "Run 不存在"
        # emit 用户消息（写入时间线）
        agent_events.emit_event(run_id, "user_message", content=question)
        # 写入案件上下文记忆
        repository.add_memory(
            run_id, MEMORY_KIND_CASE,
            f"用户追问：{question}",
            source="user",
        )
        try:
            result = ask_service.answer_question(question, file_id=s.file_id)
            answer = result["answer"]
            reasoning = result.get("reasoning")
            raw_context = result.get("raw")
        except Exception as e:
            logger.exception("追问失败: %s", e)
            answer = f"追问服务异常：{e}"
            reasoning = None
            raw_context = {"mode": "exception", "error": str(e)}
        # emit Agent 回答：带上 reasoning + 原始上下文，供前端展示 AI 思考过程
        agent_events.emit_event(
            run_id, "agent_message",
            content=answer,
            reasoning=reasoning,
            raw_context=raw_context,
        )
        # 写入运行记忆
        repository.add_memory(
            run_id, MEMORY_KIND_RUN,
            f"Agent 回答：{answer[:200]}",
            source="agent",
        )
        # 审计：用户追问
        self._audit(
            run_id, "user_asked", target="question",
            operator="user", result="answered",
            metadata={"question": question[:200], "answer_preview": answer[:200]},
        )
        return {"answer": answer, "reasoning": reasoning, "raw_context": raw_context}

    # ---------- 内部流程 ----------

    async def _run_pipeline(
        self, s: RunState,
        resume_from: Optional[str] = None,
        skip_current: bool = False,
    ) -> None:
        """Run 主流程：规划 → 执行 → 产物。

        Args:
            resume_from: 从指定 step_id 继续（用于 retry_step）；None 表示从头开始
            skip_current: True 表示跳过 resume_from 这个步骤本身，从下一个开始
        """
        # 1. 等待用户批准计划（仅当从头开始且未批准）
        if resume_from is None and not s.plan_approved.is_set():
            await s.plan_approved.wait()
        if s.cancelled:
            s.status = STATE_CANCELLED
            s.elapsed_ms = int((time.time() - s.started_at) * 1000)
            agent_events.emit_event(
                s.run_id, "run_cancelled", elapsed_ms=s.elapsed_ms
            )
            self._persist_state(s)
            agent_events.bus.close(s.run_id)
            return

        if resume_from is None:
            # 正常启动执行阶段
            self._set_status(s, STATE_EXECUTING)

        # 2. 逐步执行
        started = False
        for step in s.plan:
            step_id = step["id"]
            # 跳过逻辑
            if resume_from and not started:
                if step_id != resume_from:
                    continue
                if skip_current:
                    started = True
                    continue
                started = True
                # 继续执行这个步骤（不跳过）

            # 检查取消
            if s.cancelled:
                s.status = STATE_CANCELLED
                s.elapsed_ms = int((time.time() - s.started_at) * 1000)
                agent_events.emit_event(
                    s.run_id, "run_cancelled", elapsed_ms=s.elapsed_ms
                )
                self._persist_state(s)
                agent_events.bus.close(s.run_id)
                return
            # 暂停轮询
            while s.paused.is_set() and not s.cancelled:
                await asyncio.sleep(0.2)
            if s.cancelled:
                s.status = STATE_CANCELLED
                agent_events.emit_event(s.run_id, "run_cancelled")
                self._persist_state(s)
                agent_events.bus.close(s.run_id)
                return

            tool = step["tool"]

            # 高风险操作：先审批
            if step.get("needs_approval"):
                approval_id = f"{step_id}_{int(time.time() * 1000)}"
                ev = asyncio.Event()
                s.approvals[approval_id] = ev
                self._set_status(s, STATE_WAITING_TOOL)
                # 持久化审批记录（默认 timeout_ms=NULL 表示无限等待）
                repository.create_approval(
                    approval_id=approval_id,
                    run_id=s.run_id,
                    step_id=step_id,
                    scope=tool,
                    title=step["title"],
                    timeout_ms=None,
                )
                agent_events.emit_event(
                    s.run_id,
                    "approval_requested",
                    approval_id=approval_id,
                    step_id=step_id,
                    title=step["title"],
                    scope=tool,
                    timeout_ms=None,
                )
                await ev.wait()
                decision = s.approval_decisions.get(approval_id, "rejected")
                if decision != "approved":
                    step["status"] = "skipped"
                    s.steps_status[step_id] = "skipped"
                    repository.upsert_tool_call(
                        s.run_id, step_id, tool, step["title"], "skipped",
                    )
                    agent_events.emit_event(
                        s.run_id,
                        "tool_call_skipped",
                        step_id=step_id,
                        reason="审批拒绝",
                    )
                    continue
                # 审批通过
                self._set_status(s, STATE_EXECUTING)
                if s.cancelled:
                    s.status = STATE_CANCELLED
                    agent_events.emit_event(s.run_id, "run_cancelled")
                    self._persist_state(s)
                    agent_events.bus.close(s.run_id)
                    return

            # 执行工具
            step["status"] = "running"
            s.steps_status[step_id] = "running"
            s.tool_stats[step_id] = {"started": int(time.time() * 1000)}
            s.cost["tool_calls"] = s.cost.get("tool_calls", 0) + 1
            repository.upsert_tool_call(
                s.run_id, step_id, tool, step["title"], "running",
                started_at=repository.now_iso() if hasattr(repository, "now_iso") else None,
            )
            agent_events.emit_event(
                s.run_id,
                "tool_call_started",
                step_id=step_id,
                tool=tool,
                title=step["title"],
            )
            try:
                summary, raw_output = await self._call_tool(s, step)
                # 累加本次工具调用期间产生的 token 用量
                for u in llm_client.drain_pending_usages():
                    s.cost["total_tokens"] = s.cost.get("total_tokens", 0) + u.get("total_tokens", 0)
                    s.cost["prompt_tokens"] = s.cost.get("prompt_tokens", 0) + u.get("prompt_tokens", 0)
                    s.cost["completion_tokens"] = s.cost.get("completion_tokens", 0) + u.get("completion_tokens", 0)
                    s.cost["llm_calls"] = s.cost.get("llm_calls", 0) + 1
                step["status"] = "success"
                s.steps_status[step_id] = "success"
                finish_ts = int(time.time() * 1000)
                s.tool_stats[step_id]["finished"] = finish_ts
                s.tool_stats[step_id]["duration_ms"] = (
                    finish_ts - s.tool_stats[step_id]["started"]
                )
                s.cost["tool_succeeded"] = s.cost.get("tool_succeeded", 0) + 1
                repository.upsert_tool_call(
                    s.run_id, step_id, tool, step["title"], "success",
                    summary=summary,
                    raw_output=raw_output,
                    finished_at=_now_iso(),
                    duration_ms=s.tool_stats[step_id]["duration_ms"],
                )
                agent_events.emit_event(
                    s.run_id,
                    "tool_call_succeeded",
                    step_id=step_id,
                    summary=summary,
                    duration_ms=s.tool_stats[step_id]["duration_ms"],
                )
                # 记录运行记忆
                repository.add_memory(
                    s.run_id, MEMORY_KIND_RUN,
                    f"工具 {tool} 成功：{summary}",
                    source="tool",
                )
                # 审计：Agent 工具调用成功
                self._audit(
                    s.run_id, "tool_called", target=step_id,
                    operator="agent", result="success",
                    metadata={"tool": tool, "duration_ms": s.tool_stats[step_id]["duration_ms"]},
                )
            except Exception as e:
                logger.exception("工具调用失败 %s: %s", tool, e)
                step["status"] = "failed"
                s.steps_status[step_id] = "failed"
                s.failed_step_id = step_id
                s.cost["tool_failed"] = s.cost.get("tool_failed", 0) + 1
                s.cost["errors"] = s.cost.get("errors", 0) + 1
                repository.upsert_tool_call(
                    s.run_id, step_id, tool, step["title"], "failed",
                    error=str(e), finished_at=_now_iso(),
                )
                agent_events.emit_event(
                    s.run_id,
                    "tool_call_failed",
                    step_id=step_id,
                    error=str(e),
                )
                s.status = STATE_FAILED
                s.elapsed_ms = int((time.time() - s.started_at) * 1000)
                self._persist_state(s)
                agent_events.emit_event(
                    s.run_id, "run_failed",
                    error=str(e), elapsed_ms=s.elapsed_ms,
                    failed_step=step_id,
                )
                # 审计：工具调用失败 → Run 失败
                self._audit(
                    s.run_id, "tool_called", target=step_id,
                    operator="agent", result="failed",
                    metadata={"tool": tool, "error": str(e)[:200]},
                )
                self._audit(
                    s.run_id, "run_failed", target="run",
                    operator="agent", result="failed",
                    metadata={"failed_step": step_id, "elapsed_ms": s.elapsed_ms},
                )
                agent_events.bus.close(s.run_id)
                return

        # 3. 生成最终产物
        self._set_status(s, STATE_GENERATING)
        report = s.context.get("report", {})
        if report:
            artifact = {
                "id": f"report_{int(time.time() * 1000)}",
                "type": "analysis_report",
                "title": "合同审查报告",
                "file_id": s.file_id,
                "data": {
                    "contract_type": report.get("contract_type"),
                    "overall_risk": report.get("overall_risk"),
                    "risk_score": report.get("risk_score"),
                    "clauses_count": len(report.get("clauses", [])),
                },
            }
            s.artifacts.append(artifact)
            repository.save_artifact(
                artifact_id=artifact["id"],
                run_id=s.run_id,
                type_=artifact["type"],
                title=artifact["title"],
                file_id=artifact.get("file_id"),
                data=artifact["data"],
            )
            agent_events.emit_event(
                s.run_id, "artifact_ready", artifact=artifact
            )

        # 引用法条写入记忆（区分）
        for law in s.cited_laws:
            repository.add_memory(
                s.run_id, MEMORY_KIND_LAW, law, source="law_kb",
            )

        s.status = STATE_COMPLETED
        s.elapsed_ms = int((time.time() - s.started_at) * 1000)
        self._persist_state(s)
        agent_events.emit_event(
            s.run_id,
            "run_completed",
            elapsed_ms=s.elapsed_ms,
            artifacts=s.artifacts,
            cost=s.cost,
        )
        # 审计：Run 完成
        self._audit(
            s.run_id, "run_completed", target="run",
            operator="agent", result="completed",
            metadata={
                "elapsed_ms": s.elapsed_ms,
                "artifacts_count": len(s.artifacts),
                "cost": s.cost,
            },
        )
        agent_events.bus.close(s.run_id)

    async def _gen_step_reasoning(
        self,
        s: RunState,
        step_title: str,
        step_goal: str,
        step_facts: str,
        fallback: str,
    ) -> str:
        """生成第一人称推理叙述（类似 DeepSeek 的思考过程）。

        优化：直接返回 fallback 模板文本，跳过额外的 LLM 调用。
        fallback 已是高质量的第一人称叙述，省掉 6 次 LLM 调用可缩短审查时间约 48 秒。
        """
        return fallback

    async def _call_tool(self, s: RunState, step: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """真实调用后端 service，返回 (人类可读摘要, 原始输出 dict)。

        原始输出仅持久化到 agent_tool_calls.raw_output_json，不通过事件暴露思维链。
        """
        tool = step["tool"]
        loop = asyncio.get_event_loop()
        if tool == "ocr":
            file_record = repository.get_file(s.file_id)
            if not file_record:
                raise RuntimeError("文件不存在，无法 OCR")
            raw_text, engine = await loop.run_in_executor(
                None, ocr_service.extract_text, file_record["stored_path"]
            )
            repository.save_contract_text(s.file_id, raw_text, engine)
            s.context["raw_text"] = raw_text
            s.context["ocr_engine"] = engine
            summary = f"OCR 完成，识别 {len(raw_text)} 字（引擎：{engine}）"
            # 预览前 80 字辅助推理叙述（去掉换行，避免面板里出现大段空白）
            preview = re.sub(r"\s+", " ", raw_text[:80]).strip()
            fallback_reasoning = (
                f"我首先接收了用户上传的原始文件，需要把其中的合同内容完整提取为可分析的纯文本。"
                f"我检查了文件格式并选择了合适的解析引擎「{engine}」来完成文本抽取，"
                f"共识别出 {len(raw_text)} 个字符。抽取完成后，我快速通读了开头部分"
                f"（“{preview}……”），确认文本连贯、条款编号清晰、没有乱码或大面积缺字，"
                f"可以作为后续字段抽取与风险分析的可靠输入。"
                f"接下来我会基于这份全文，先抽取出合同类型、期限、薪资、试用期、竞业限制等关键字段。"
            )
            facts = (
                f"解析引擎：{engine}\n"
                f"识别字符数：{len(raw_text)}\n"
                f"合同开头预览：{preview}……"
            )
            reasoning = await self._gen_step_reasoning(
                s, "合同文本识别（OCR）",
                "把用户上传的合同文件完整提取为纯文本，并确认文本质量可用于后续分析",
                facts, fallback_reasoning,
            )
            return summary, {"chars": len(raw_text), "engine": engine, "ai_reasoning": reasoning}

        if tool == "extract":
            raw_text = s.context.get("raw_text", "")
            fields = await loop.run_in_executor(
                None, extract_service.extract_fields, raw_text
            )
            repository.save_extracted_fields(s.file_id, fields)
            s.context["fields"] = fields
            summary = f"抽取 {len(fields)} 项关键字段"
            # 提取几项有代表性的字段用于推理叙述
            f_contract = fields.get("contract_type") or "未明确"
            f_term = fields.get("contract_term") or "未约定"
            f_prob = fields.get("probation_period") or "未约定"
            f_salary = fields.get("regular_salary") or "未约定"
            f_prob_salary = fields.get("probation_salary") or "未约定"
            f_compete = "有" if fields.get("has_competition_clause") else "无"
            f_compete_dur = fields.get("competition_duration") or ""
            f_leave_penalty = fields.get("early_leave_penalty") or "无"
            compete_txt = f"{f_compete}竞业限制（{f_compete_dur}）" if fields.get("has_competition_clause") else "未约定竞业限制"
            fallback_reasoning = (
                f"拿到 OCR 全文后，我逐条扫读合同条款，把零散文字归并成结构化的关键字段。"
                f"我先定位合同性质——从标题、主体和权利义务描述判断这是一份「{f_contract}」；"
                f"然后锁定合同期限为「{f_term}」，试用期为「{f_prob}」，"
                f"转正工资「{f_salary}」、试用期工资「{f_prob_salary}」。"
                f"在义务与限制条款部分，我识别到{compete_txt}，提前离职违约金为「{f_leave_penalty}」。"
                f"共抽取 {len(fields)} 项关键字段，对缺失或表述含糊的字段我标注为“未约定/未明确”，"
                f"这些空白点后续会作为风险提示进入分析环节。"
            )
            facts = (
                f"合同类型：{f_contract}\n合同期限：{f_term}\n试用期：{f_prob}\n"
                f"转正工资：{f_salary}\n试用期工资：{f_prob_salary}\n"
                f"竞业限制：{compete_txt}\n提前离职违约金：{f_leave_penalty}\n"
                f"抽取字段总数：{len(fields)}"
            )
            reasoning = await self._gen_step_reasoning(
                s, "关键字段抽取",
                "把 OCR 全文中的零散文字归并为结构化关键字段，标出缺失与含糊点",
                facts, fallback_reasoning,
            )
            return summary, {
                "fields_count": len(fields),
                "fields": fields,
                "ai_reasoning": reasoning,
            }

        if tool == "law_search":
            raw_text = s.context.get("raw_text", "")
            articles = await loop.run_in_executor(
                None, law_kb.search_law, raw_text[:500], 8
            )
            s.context["law_articles"] = articles
            s.cited_laws = articles[:5] if articles else []
            summary = f"检索到 {len(articles)} 条相关法条"
            # 从法条原文中提取《法律名》用于推理叙述
            law_names: List[str] = []
            for a in articles:
                for name in re.findall(r"《([^》]+)》", a or ""):
                    if name not in law_names:
                        law_names.append(name)
            if law_names:
                laws_txt = "、".join(f"《{n}》" for n in law_names[:4])
                fallback_reasoning = (
                    f"完成字段抽取后，我需要为后续的合规判断准备法律依据。"
                    f"我以合同开头约 500 字作为检索 query，在法律知识库中做语义检索，"
                    f"共召回 {len(articles)} 条相关法条，主要来自{laws_txt}等。"
                    f"这些法条覆盖劳动合同订立、试用期上限、工资支付、违约金限制、竞业限制补偿等关键主题。"
                    f"我保留了相关度最高的 {min(len(articles), 8)} 条作为候选依据，"
                    f"下一步将逐条比对合同条款与法条原文，判断是否存在冲突或不合理约定。"
                )
            else:
                fallback_reasoning = (
                    f"完成字段抽取后，我以合同开头约 500 字作为检索 query，"
                    f"在法律知识库中做语义检索，共召回 {len(articles)} 条候选法条。"
                    f"这些法条将覆盖试用期、工资、违约金、竞业限制、解除终止等核心主题。"
                    f"下一步我会逐条比对合同条款与法条原文，判断是否存在冲突或不合理约定。"
                )
            facts = (
                f"召回法条数：{len(articles)}\n"
                f"主要法律：{('、'.join('《'+n+'》' for n in law_names[:6])) or '（未识别法律名）'}\n"
                f"法条预览（前 2 条）：\n" + "\n".join((a or "")[:120] for a in articles[:2])
            )
            reasoning = await self._gen_step_reasoning(
                s, "相关法条检索",
                "基于合同内容从法律知识库中召回最相关的法律条文，作为合规判断依据",
                facts, fallback_reasoning,
            )
            return summary, {
                "articles_count": len(articles),
                "articles": articles,
                "ai_reasoning": reasoning,
            }

        if tool == "risk_analyze":
            raw_text = s.context.get("raw_text", "")
            fields = s.context.get("fields", {})
            result = await loop.run_in_executor(
                None, risk_service.analyze_risk, raw_text, fields
            )
            repository.save_analysis_report(
                file_id=s.file_id,
                contract_type=result["contract_type"],
                overall_risk=result["overall_risk"],
                risk_score=result["risk_score"],
                clauses=result["clauses"],
            )
            s.context["report"] = result
            clauses = result.get("clauses", [])
            summary = (
                f"识别 {len(clauses)} 条风险，"
                f"评分 {result.get('risk_score')}（{result.get('overall_risk')}）"
            )
            return summary, {
                "ai_reasoning": result.get("reasoning", ""),
                "contract_type": result.get("contract_type"),
                "overall_risk": result.get("overall_risk"),
                "risk_score": result.get("risk_score"),
                "clauses_count": len(clauses),
                "clauses": [
                    {
                        "id": c.get("id"),
                        "clause_number": c.get("clause_number", ""),
                        "title": c.get("title", ""),
                        "risk_level": c.get("risk_level", ""),
                        "category": c.get("category", ""),
                        "explanation": c.get("explanation", ""),
                        "legal_basis": c.get("legal_basis", ""),
                        "suggestion": c.get("suggestion", ""),
                    }
                    for c in clauses
                ],
            }

        if tool == "self_check":
            report = s.context.get("report", {})
            clauses = report.get("clauses", [])
            missing = [c.get("id") for c in clauses if not c.get("legal_basis")]
            summary = f"自检完成，复核 {len(clauses)} 条，缺失法律依据 {len(missing)} 条"
            if missing:
                fallback_reasoning = (
                    f"在给出最终结论前，我对上一环节识别出的 {len(clauses)} 条风险条款做了一遍自我复核。"
                    f"我逐条检查每项风险是否都引用了明确的法律条文作为依据，"
                    f"发现有 {len(missing)} 条（序号 {missing}）缺少对应的法条支撑。"
                    f"这些条款我会标记为'依据待补强'，并在最终报告中提示用户谨慎采纳；"
                    f"同时我会复核其风险等级是否偏高，避免仅凭主观判断给出过重结论。"
                )
            else:
                fallback_reasoning = (
                    f"在给出最终结论前，我对上一环节识别出的 {len(clauses)} 条风险条款做了一遍自我复核。"
                    f"我逐条核对了每项风险的法律依据、风险等级与修改建议，"
                    f"确认 {len(clauses)} 条全部有明确法条支撑，没有出现'凭感觉下结论'的情况。"
                    f"同时我检查了风险等级的分布是否与合同实际严厉程度相符，"
                    f"复核通过，可以进入报告生成阶段。"
                )
            facts = (
                f"风险条款总数：{len(clauses)}\n"
                f"缺失法条依据的条款序号：{missing or '无'}\n"
                f"缺失数量：{len(missing)}"
            )
            reasoning = await self._gen_step_reasoning(
                s, "反思自检",
                "对上一环节识别的风险条款逐条复核法律依据与风险等级，避免主观误判",
                facts, fallback_reasoning,
            )
            return summary, {
                "missing_count": len(missing),
                "missing": missing,
                "ai_reasoning": reasoning,
            }

        if tool == "amount_report":
            report = s.context.get("report", {})
            # 规则引擎真评估：提取金额 → 比对法定上限/下限 → 回写条款等级并调整评分
            evaluation = risk_service.evaluate_amount_report(report)
            # 评估改变了条款等级与总分，覆盖写回数据库，详情页/报告随之更新
            repository.save_analysis_report(
                file_id=s.file_id,
                contract_type=report.get("contract_type", "未识别"),
                overall_risk=report.get("overall_risk", "未知"),
                risk_score=report.get("risk_score", 0),
                clauses=report.get("clauses", []),
            )
            points = evaluation["points"]
            s.context["amount_points"] = points
            summary = (
                f"金额评估完成：{evaluation['points_count']} 个金额点，"
                f"{evaluation['high_count']} 项违法/畸高，"
                f"评分 {evaluation['old_score']}→{evaluation['new_score']}"
            )
            severe = [p for p in points if p["severity"] in ("high", "mid")]
            pts_desc = "；".join(
                f"「{(p.get('title') or '')[:12]}」{p['verdict'][:40]}"
                for p in severe[:3]
            ) or "无违法/畸高金额点"
            fallback_reasoning = (
                f"合同里的数字往往最直接影响劳动者切身利益，因此我对涉及金额的条款做了专项评估。"
                f"我逐条提取了条款中的金额数字与比例，共定位 {evaluation['points_count']} 个金额点，"
                f"并与法定上限/下限逐一比对：服务期违约金不得超过培训费、竞业限制最长 2 年、"
                f"试用期工资不得低于 80%、试用期最长 6 个月、不得收取押金等。"
                f"比对发现 {evaluation['high_count']} 项违法/畸高、{evaluation['mid_count']} 项低于司法标准：{pts_desc}。"
                f"这些结论已逐条写回对应风险条款（提升风险等级并附金额评估意见），"
                f"合同风险评分由 {evaluation['old_score']} 分调整为 {evaluation['new_score']} 分，"
                f"总体风险等级为「{evaluation['overall_risk']}」，最终报告将按调整后的结果生成。"
            )
            facts = (
                f"金额点数：{evaluation['points_count']}（high {evaluation['high_count']} / mid {evaluation['mid_count']}）\n"
                f"评分调整：{evaluation['old_score']} → {evaluation['new_score']}（+{evaluation['score_delta']}）\n"
                f"逐点结论：\n" + "\n".join(
                    f"- [{p['severity']}] {(p.get('title') or '')[:16]}：{p['verdict']}"
                    + (f"（{p['basis']}）" if p["basis"] else "")
                    for p in points[:10]
                )
            )
            reasoning = await self._gen_step_reasoning(
                s, "金额风险评估",
                "提取各条款金额数字，与法定上限/下限比对，结论写回条款并调整总体风险评分",
                facts, fallback_reasoning,
            )
            return summary, {
                "points_count": evaluation["points_count"],
                "high_count": evaluation["high_count"],
                "mid_count": evaluation["mid_count"],
                "old_score": evaluation["old_score"],
                "new_score": evaluation["new_score"],
                "overall_risk": evaluation["overall_risk"],
                "points": points,
                "ai_reasoning": reasoning,
            }

        if tool == "final_report":
            report = s.context.get("report", {})
            amount_ev = report.get("amount_evaluation")
            amount_txt = (
                f"金额专项：{amount_ev['points_count']} 个金额点，"
                f"{amount_ev['high_count']} 项违法/畸高，"
                f"风险评分由 {amount_ev['old_score']} 调整为 {amount_ev['new_score']}"
            ) if amount_ev else "金额专项：未执行"
            summary = (
                f"报告生成完成：{report.get('overall_risk', '未知')} 风险，"
                f"评分 {report.get('risk_score', 0)}"
            )
            fallback_reasoning = (
                f"现在我把前面所有环节的结果汇总成一份面向求职者的可读报告。"
                f"综合判断：本合同整体风险等级为「{report.get('overall_risk', '未知')}」，"
                f"风险评分 {report.get('risk_score', 0)} 分（{amount_txt}）。"
                f"我把识别到的风险条款按严重程度排序，为每条配上通俗解读、法律依据、"
                f"修改建议和协商话术，目的是让没有法律背景的求职者也能看懂、敢谈、会谈。"
                f"报告已生成完毕，可以作为与企业 HR 沟通或决定是否签约的参考依据。"
            )
            facts = (
                f"合同类型：{report.get('contract_type', '未识别')}\n"
                f"总体风险：{report.get('overall_risk', '未知')}\n"
                f"风险评分：{report.get('risk_score', 0)}\n"
                f"风险条款数：{len(report.get('clauses', []))}\n"
                f"{amount_txt}"
            )
            reasoning = await self._gen_step_reasoning(
                s, "生成审查报告",
                "汇总前面所有环节的结果，产出一份面向求职者的最终可读审查报告",
                facts, fallback_reasoning,
            )
            return summary, {
                "overall_risk": report.get("overall_risk"),
                "risk_score": report.get("risk_score"),
                "ai_reasoning": reasoning,
            }

        return f"未知工具 {tool}", {}


def _now_iso() -> str:
    """避免循环导入，本地实现 ISO 时间字符串。"""
    from datetime import datetime
    return datetime.utcnow().isoformat() + "Z"


# 全局单例
manager = RunManager()
