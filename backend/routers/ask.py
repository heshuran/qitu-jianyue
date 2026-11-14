"""追问接口 + 获取追问历史接口。"""

import json

from fastapi import APIRouter, HTTPException, Header
from typing import Optional

from ..db import repository
from ..models.schemas import AskHistoryResponse, AskRequest, AskResponse, HistoryItem
from ..services import ask_service
from ..utils import auth

router = APIRouter(tags=["ask"])


@router.post("/api/ask", response_model=AskResponse)
def ask_question(req: AskRequest, authorization: Optional[str] = Header(None)) -> AskResponse:
    """针对合同进行追问。

    1. 校验 file_id 是否存在
    2. 调用 ask_service 获取回答
    3. 将问答保存到 ask_history（仅登录用户）
    """
    # 1. 校验文件是否存在
    file_record = repository.get_file(req.file_id)
    if not file_record:
        raise HTTPException(status_code=404, detail="文件不存在，请先上传合同")

    if not req.question or not req.question.strip():
        raise HTTPException(status_code=400, detail="问题不能为空")

    # 解析登录态：游客也允许追问，但不保存历史
    token = auth.parse_bearer(authorization)
    user_id = auth.get_user_id_by_token(token) if token else None

    # 2. 调用服务获取回答（传 file_id 以便 RAG 取合同上下文）
    result = ask_service.answer_question(req.question.strip(), file_id=req.file_id)
    answer_text = result.get("answer") if isinstance(result, dict) else str(result)
    if not isinstance(answer_text, str):
        answer_text = json.dumps(result, ensure_ascii=False)

    # 3. 保存追问历史（仅登录用户）
    repository.save_ask_history(req.file_id, req.question.strip(), answer_text, user_id=user_id)

    return AskResponse(
        answer=answer_text,
        reasoning=result.get("reasoning") if isinstance(result, dict) else None,
        raw=result.get("raw") if isinstance(result, dict) else None,
    )


@router.get("/api/ask/history/{file_id}", response_model=AskHistoryResponse)
def get_ask_history(file_id: str, authorization: Optional[str] = Header(None)) -> AskHistoryResponse:
    """获取某文件的追问历史（用于前端刷新后恢复）。登录用户返回自己的历史，游客返回空。"""
    token = auth.parse_bearer(authorization)
    user_id = auth.get_user_id_by_token(token) if token else None
    history_rows = repository.get_ask_history(file_id, user_id=user_id)
    history = [
        HistoryItem(
            id=r["id"],
            question=r["question"],
            answer=r["answer"],
            created_at=r["created_at"],
        )
        for r in history_rows
    ]
    return AskHistoryResponse(file_id=file_id, history=history)
