"""追问回答服务（真实实现：通义千问 LLM + 法律 RAG + 合同上下文）。

回答流程：
1. 从 repository 取该 file_id 的合同原文 + 抽取字段
2. 用用户问题向量检索 top 5 相关法律条文
3. 把 合同原文 + 字段 + 法律 + 用户问题 一起交给 LLM，
   要求输出 JSON：{"reasoning": "AI 思考过程", "answer": "给用户的回答"}
4. LLM 失败时降级到关键词匹配的预设答案
"""
import json
import logging
import time
from typing import Any, Dict, List, Optional

from ..db import repository
from . import law_kb, llm_client

logger = logging.getLogger(__name__)


_SYSTEM_PROMPT = """你是站在求职者立场的劳动法专家助手。用户已经上传了一份劳动合同，并基于该合同向你提出追问。

你必须严格输出如下 JSON 格式（不要输出 JSON 以外的任何内容）：
{
  "reasoning": "你的思考过程（150-300字中文，用第一人称'我'，写成连贯的自然段：我先看用户问了什么；然后我从合同原文中定位到哪一条/哪几条相关约定；接着我对照了哪部法律第几条；最后我如何得出结论。要具体结合本合同实际内容，不要空泛套话）",
  "answer": "给用户的正式回答（200-400字中文，立场坚定站在求职者一方，专业准确通俗，避免过于法律化的术语，必要时用大白话解释；引用法律条文时注明出自哪部法律第几条；可用序号列出要点；如果问题超出劳动法范围或信息不足，诚实说明）"
}
"""


# LLM 失败时的关键词匹配兜底（保留原 mock 实现）
_KB_FALLBACK: List[Dict] = [
    {"keywords": ["竞业", "竞争"], "answer": (
        "关于竞业限制：仅限高管、高级技术人员和负有保密义务的人员；最长期限2年；"
        "公司必须按月支付补偿金（不低于工资30%且不低于当地最低工资）；违约金过高可请求法院调整；"
        "公司连续3个月不支付补偿金，竞业限制自动解除。"
    )},
    {"keywords": ["试用期", "试用"], "answer": (
        "关于试用期：合同期限3月-1年，试用期≤1月；1-3年≤2月；3年以上≤6月。"
        "工资不得低于转正工资80%且不低于当地最低工资；试用期必须缴社保；"
        "同一用人单位与同一劳动者只能约定一次试用期。"
    )},
    {"keywords": ["社保", "公积金", "五险"], "answer": (
        "关于社保：入职当月必须缴纳（含试用期），缴费基数应为本人实际工资，按最低基数缴纳属于违法，"
        "可向社保部门投诉要求补缴；公积金同样应按实际工资缴纳，缴存比例5%-12%。"
    )},
    {"keywords": ["加班", "工时", "工作时间"], "answer": (
        "关于加班：标准工时每日8小时、每周40小时；每月加班不得超过36小时且需与劳动者协商；"
        "加班费标准：工作日1.5倍、休息日2倍（不补休前提下）、法定节假日3倍。"
    )},
    {"keywords": ["违约金", "赔偿", "罚款"], "answer": (
        "关于违约金：法律仅允许两种违约金——专项培训服务期违约金、竞业限制违约金。"
        "其他违约金条款（如提前离职违约金）一律无效。培训违约金不得超过实际培训费用。"
    )},
]

_DEFAULT_ANSWER = (
    "感谢您的提问。建议从以下方面考虑：\n"
    "1. 查阅合同中相关条款的具体约定；\n"
    "2. 对照《劳动合同法》《劳动法》判断条款是否合法；\n"
    "3. 对不合理或不合法的条款，可与用人单位协商修改；\n"
    "4. 必要时咨询专业律师。\n"
    "您可以更具体地描述问题，例如涉及试用期、社保、竞业限制等关键词。"
)


def _fallback_answer(question: str) -> str:
    """LLM 失败时的兜底关键词匹配回答。"""
    q_lower = question.lower()
    for item in _KB_FALLBACK:
        if any(kw in q_lower for kw in item["keywords"]):
            return item["answer"]
    return _DEFAULT_ANSWER


def answer_question(question: str, file_id: Optional[str] = None) -> Dict[str, Any]:
    """基于合同原文 + 法律 RAG 回答用户问题。

    Args:
        question: 用户问题
        file_id: 当前合同 ID（用于取合同原文和字段作为上下文）

    Returns:
        dict:
          - reasoning: AI 思考过程（第一人称推理叙述；兜底时为 None）
          - answer: 给用户的正式回答文本
          - raw: 本次回答依据的原始数据（命中的法条、使用的字段、是否兜底等），供前端核对
    """
    # LLM 未配置：直接走兜底
    if not llm_client.is_configured():
        return {
            "reasoning": None,
            "answer": _fallback_answer(question),
            "raw": {"mode": "fallback_no_llm", "laws_used": [], "fields_used": []},
        }

    # 取合同原文
    raw_text = ""
    fields: Dict = {}
    if file_id:
        try:
            ct = repository.get_contract_text(file_id)
            if ct:
                raw_text = ct.get("raw_text", "") or ""
            ef = repository.get_extracted_fields(file_id)
            if ef:
                fields = ef.get("fields", {}) or {}
        except Exception as e:
            logger.warning("取合同上下文失败 file_id=%s: %s", file_id, e)

    # 取近 6 轮对话历史，让 LLM 有上下文记忆
    history: List[Dict] = []
    if file_id:
        try:
            rows = repository.get_ask_history(file_id)
            for r in rows[-6:]:
                history.append({"role": "user", "content": r.get("question", "")})
                history.append({"role": "assistant", "content": r.get("answer", "")})
        except Exception as e:
            logger.warning("取追问历史失败 file_id=%s: %s", file_id, e)

    # RAG 检索相关法律
    try:
        law_articles = law_kb.search_law(question, k=5)
    except Exception as e:
        logger.warning("法律 RAG 检索失败：%s", e)
        law_articles = []

    law_context = "\n\n".join(law_articles) if law_articles else "（暂无相关法律检索结果）"

    # 构造 user prompt
    contract_section = raw_text[:4000] if raw_text else "（用户未上传合同，或合同原文为空）"
    fields_section = "无" if not fields else str(fields)

    user_prompt = f"""请基于以下信息回答用户的问题，并严格按 JSON 格式输出（reasoning + answer）。

【用户上传的合同原文】
{contract_section}

【已抽取的字段】
{fields_section}

【相关法律检索结果】
{law_context}

【用户问题】
{question}

请输出 JSON："""

    # chat_json 不走多轮 messages（response_format 只接受 system+user），
    # 因此把对话历史拼进 user prompt 里
    if history:
        hist_text = "\n".join(
            ("用户：" if m["role"] == "user" else "助手：") + m["content"] for m in history
        )
        user_prompt = f"【对话历史】\n{hist_text}\n\n" + user_prompt

    try:
        t0 = time.time()
        result = llm_client.chat_json(
            system_prompt=_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.3,
        )
        reasoning_seconds = round(time.time() - t0, 1)
        reasoning = result.get("reasoning")
        answer = result.get("answer", "")
        if not isinstance(answer, str) or not answer.strip():
            # 模型没按格式返回 answer 字段：把整个返回当答案，reasoning 留空
            return {
                "reasoning": None,
                "answer": json.dumps(result, ensure_ascii=False) if result else _fallback_answer(question),
                "raw": {"mode": "llm_format_unexpected", "reasoning_seconds": reasoning_seconds, "laws_used": law_articles, "fields_used": list(fields.keys())},
            }
        return {
            "reasoning": reasoning if isinstance(reasoning, str) and len(reasoning.strip()) >= 10 else None,
            "answer": answer.strip(),
            "raw": {
                "mode": "llm",
                "reasoning_seconds": reasoning_seconds,
                "laws_used": law_articles,
                "fields_used": list(fields.keys()),
                "history_turns": len(history) // 2,
            },
        }
    except Exception as e:
        logger.exception("LLM 问答失败，降级到兜底：%s", e)
        return {
            "reasoning": None,
            "answer": _fallback_answer(question),
            "raw": {"mode": "fallback_llm_error", "error": str(e), "laws_used": law_articles},
        }
