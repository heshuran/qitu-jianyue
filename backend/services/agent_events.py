"""Agent Run 事件总线（内存队列 + SQLite 持久化）。

设计要点：
- 每个 Run 拥有一个 asyncio.Queue，事件按顺序投递给订阅者
- 同时维护 history list，新订阅者连接时先回放全部历史事件再订阅增量
- emit 时同步写入 agent_events 表（含 run 内自增 seq），支持 from_seq 增量恢复
- 进程重启后通过 repository.list_agent_events(run_id, from_seq) 恢复现场
- 事件 type 与 payload 在 agent_runner 中约定
"""
import asyncio
import logging
from typing import Any, AsyncIterator, Dict, List, Optional

from ..db import repository

logger = logging.getLogger(__name__)


class EventBus:
    """单进程内存事件总线（同时持久化到 SQLite）。"""

    def __init__(self) -> None:
        # run_id → {"queue": asyncio.Queue, "history": [...], "closed": bool, "next_seq": int}
        self._runs: Dict[str, Dict[str, Any]] = {}

    def register(self, run_id: str) -> None:
        """Run 创建时调用，初始化队列。

        若该 Run 已存在历史事件（进程重启场景），从 SQLite 加载 next_seq 与 history。
        """
        existing_seq = repository.get_agent_event_seq(run_id)
        history: List[Dict[str, Any]] = repository.list_agent_events(run_id, from_seq=0) if existing_seq else []
        self._runs[run_id] = {
            "queue": asyncio.Queue(maxsize=1024),
            "history": history,
            "closed": False,
            "next_seq": existing_seq + 1,
        }

    def emit(self, run_id: str, event: Dict[str, Any]) -> None:
        """向指定 Run 投递事件，并同步写入 SQLite。

        Run 不存在则忽略。事件写入时分配 seq 与 event_id（SQLite 自增）。
        """
        rec = self._runs.get(run_id)
        if not rec:
            return
        # 分配 run 内自增 seq
        seq = rec["next_seq"]
        rec["next_seq"] = seq + 1
        event = dict(event)
        event["seq"] = seq
        # 同步持久化（同步 IO，但 SQLite 单文件写入很快）
        try:
            event_id = repository.append_agent_event(
                run_id=run_id,
                seq=seq,
                event_type=event.get("type", ""),
                payload={k: v for k, v in event.items() if k not in ("type", "run_id", "seq")},
            )
            event["event_id"] = event_id
        except Exception as e:
            logger.exception("持久化事件失败 run=%s seq=%s: %s", run_id, seq, e)
        rec["history"].append(event)
        try:
            rec["queue"].put_nowait(event)
        except asyncio.QueueFull:
            # 队列满直接丢弃增量，历史与 SQLite 有完整记录
            logger.warning("Run %s 事件队列已满，丢弃增量", run_id)

    async def subscribe(
        self, run_id: str, from_seq: int = 0
    ) -> AsyncIterator[Dict[str, Any]]:
        """异步迭代器：先回放 from_seq 之后的历史，再订阅增量，直到 Run 关闭。

        断线重连场景：客户端带上最后一个 seq，本方法只回放 seq > from_seq 的事件。
        """
        rec = self._runs.get(run_id)
        if not rec:
            # Run 不在内存中：可能已重启。直接从 SQLite 读取并返回终态标记
            for evt in repository.list_agent_events(run_id, from_seq=from_seq):
                yield evt
            return
        # 1. 回放内存历史中 seq > from_seq 的部分
        history_snapshot: List[Dict[str, Any]] = list(rec["history"])
        for evt in history_snapshot:
            if evt.get("seq", 0) > from_seq:
                yield evt
        # 2. 订阅增量
        while True:
            if rec["closed"] and rec["queue"].empty():
                return
            try:
                evt = await asyncio.wait_for(rec["queue"].get(), timeout=15.0)
            except asyncio.TimeoutError:
                yield {"type": "heartbeat", "run_id": run_id, "seq": 0}
                continue
            # 跳过已回放的旧事件（防止 history 期间已 yield 过）
            if evt.get("seq", 0) <= from_seq:
                continue
            yield evt
            if evt.get("type") in ("run_completed", "run_failed", "run_stopped", "run_cancelled"):
                rec["closed"] = True
                return

    def close(self, run_id: str) -> None:
        rec = self._runs.get(run_id)
        if rec:
            rec["closed"] = True

    def unregister(self, run_id: str) -> None:
        """Run 被删除时调用，从内存中移除队列与历史。

        已持久化的事件由 repository 层级联删除。
        """
        self._runs.pop(run_id, None)

    def history(self, run_id: str) -> List[Dict[str, Any]]:
        rec = self._runs.get(run_id)
        return list(rec["history"]) if rec else repository.list_agent_events(run_id, 0)


# 全局单例
bus = EventBus()


def emit_event(run_id: str, event_type: str, **payload) -> Dict[str, Any]:
    """构造事件并投递，返回事件 dict（含 seq / event_id）。"""
    event: Dict[str, Any] = {"type": event_type, "run_id": run_id}
    event.update(payload)
    bus.emit(run_id, event)
    return event
