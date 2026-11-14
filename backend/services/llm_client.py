"""通义千问 LLM 统一调用封装。

通义千问兼容 OpenAI 协议，base_url 使用 dashscope 的 compatible-mode。
提供 chat 与 embed 两类核心能力，供 extract/risk/ask 三个服务调用。

调用前需要 .env 中配置：
  LLM_API_KEY / LLM_BASE_URL / LLM_MODEL / LLM_EMBEDDING_MODEL

第二阶段新增：
- 每次调用记录 token usage 到模块级 pending list（带锁）
- 暴露 drain_pending_usages() 供 agent_runner 累加到 Run.cost
"""
import json
import logging
import os
import threading
from typing import Any, Dict, List, Optional

from openai import OpenAI

logger = logging.getLogger(__name__)

# ---- 从环境变量读取配置 ----
_LLM_API_KEY: str = os.environ.get("LLM_API_KEY", "")
_LLM_BASE_URL: str = os.environ.get("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
_LLM_MODEL: str = os.environ.get("LLM_MODEL", "qwen-max")
_LLM_EMBEDDING_MODEL: str = os.environ.get("LLM_EMBEDDING_MODEL", "text-embedding-v3")

# 单例 client
_client: Optional[OpenAI] = None

# Pending usage list：每次 chat/chat_json 调用后追加，agent_runner 在 _call_tool 后取出累加
_pending_usages: List[Dict[str, int]] = []
_pending_lock = threading.Lock()


def _get_client() -> OpenAI:
    """获取 OpenAI client 单例。"""
    global _client
    if _client is None:
        _client = OpenAI(api_key=_LLM_API_KEY, base_url=_LLM_BASE_URL)
    return _client


def is_configured() -> bool:
    """LLM 是否已配置可用。"""
    return bool(_LLM_API_KEY)


def get_model_name() -> str:
    return _LLM_MODEL


def get_embedding_model_name() -> str:
    return _LLM_EMBEDDING_MODEL


def _record_usage(resp: Any) -> None:
    """从 OpenAI 响应中提取 token usage 写入 pending list。"""
    try:
        u = getattr(resp, "usage", None)
        if u is None:
            return
        usage = {
            "prompt_tokens": getattr(u, "prompt_tokens", 0) or 0,
            "completion_tokens": getattr(u, "completion_tokens", 0) or 0,
            "total_tokens": getattr(u, "total_tokens", 0) or 0,
            "model": _LLM_MODEL,
        }
        with _pending_lock:
            _pending_usages.append(usage)
    except Exception as e:
        logger.warning("记录 token usage 失败：%s", e)


def drain_pending_usages() -> List[Dict[str, int]]:
    """取出并清空 pending usage list（agent_runner 在每次 _call_tool 后调用）。"""
    with _pending_lock:
        items = list(_pending_usages)
        _pending_usages.clear()
        return items


# ------------------------- chat 对话 -------------------------

def chat(
    messages: List[Dict[str, str]],
    temperature: float = 0.3,
    max_tokens: int = 4096,
) -> str:
    """调用 LLM 对话，返回纯文本响应。

    Args:
        messages: OpenAI 格式消息 [{"role": "system"|"user"|"assistant", "content": "..."}]
        temperature: 温度，0 最稳定，1 更发散
        max_tokens: 最大响应长度

    Returns:
        LLM 响应文本
    """
    client = _get_client()
    resp = client.chat.completions.create(
        model=_LLM_MODEL,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    _record_usage(resp)
    return resp.choices[0].message.content or ""


def chat_json(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.0,
) -> Dict:
    """调用 LLM 并强制返回 JSON 对象。

    Args:
        system_prompt: 系统提示词（角色与任务说明）
        user_prompt: 用户输入（含具体待处理内容）
        temperature: 0 最稳定，保证结构化输出

    Returns:
        解析后的 dict

    Raises:
        ValueError: LLM 返回内容无法解析为 JSON
    """
    client = _get_client()
    resp = client.chat.completions.create(
        model=_LLM_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=temperature,
        response_format={"type": "json_object"},
    )
    _record_usage(resp)
    content = resp.choices[0].message.content or "{}"
    # 尝试从 markdown 代码块中提取 JSON（LLM 有时会用 ```json ... ``` 包裹）
    stripped = content.strip()
    if stripped.startswith("```"):
        # 提取代码块内容：去掉开头的 ```json 或 ```，以及结尾的 ```
        lines = stripped.split("\n")
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    # 再尝试从原始内容中查找第一个 { 到最后一个 } 的子串
    start = content.find("{")
    end = content.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(content[start : end + 1])
        except json.JSONDecodeError as e:
            logger.error("LLM 返回非 JSON：%r", content[:500])
            raise ValueError(f"LLM 返回内容无法解析为 JSON: {e}") from e
    logger.error("LLM 返回非 JSON：%r", content[:500])
    raise ValueError("LLM 返回内容无法解析为 JSON")


# ------------------------- embedding 向量化 -------------------------

def embed(texts: List[str]) -> List[List[float]]:
    """调用 embedding 模型批量生成向量。

    通义千问 text-embedding-v3 单次最大输入 10 条文本，这里自动分批。

    Args:
        texts: 待向量化的文本列表

    Returns:
        顺序与输入一致的向量列表
    """
    if not texts:
        return []
    client = _get_client()
    all_vecs: List[List[float]] = []
    batch_size = 10
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        resp = client.embeddings.create(
            model=_LLM_EMBEDDING_MODEL,
            input=batch,
        )
        # 按 index 排序保证顺序
        sorted_data = sorted(resp.data, key=lambda x: x.index)
        all_vecs.extend([item.embedding for item in sorted_data])
    return all_vecs
