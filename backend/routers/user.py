"""用户数据路由：我的数据、最近审查记录、完整历史、个人资料、偏好设置。

所有接口都要求登录（Authorization: Bearer <token>）。
数据严格按当前登录用户 user_id 过滤，不返回他人数据。
"""
import json
import logging
import os
import re
from typing import List, Optional

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel

from ..db import repository
from ..models.schemas import (
    HistoryListResponse,
    RecentRecordItem,
    RecentRecordsResponse,
    UserStatsResponse,
)
from ..utils import auth as auth_utils

router = APIRouter(prefix="/api/user", tags=["user"])
logger = logging.getLogger(__name__)


def _require_user_id(authorization: Optional[str]) -> str:
    """从 Authorization header 解析 token 并返回 user_id，未登录 401。"""
    token = auth_utils.parse_bearer(authorization)
    user_id = auth_utils.get_user_id_by_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="未登录或登录已失效")
    return user_id


def _to_item(row: dict) -> RecentRecordItem:
    """把数据库行转换为 API 响应 item。"""
    return RecentRecordItem(
        file_id=row["file_id"],
        filename=row["filename"],
        created_at=row["created_at"],
        contract_type=row.get("contract_type"),
        overall_risk=row.get("overall_risk"),
        risk_score=row.get("risk_score"),
        high_risk_count=row.get("high_risk_count", 0),
    )


def _extract_risk_amount(clauses_json: Optional[str]) -> int:
    """从 clauses_json 中提取违约金总额（元）。"""
    if not clauses_json:
        return 0
    try:
        clauses = json.loads(clauses_json)
    except json.JSONDecodeError:
        return 0
    total = 0
    for c in clauses:
        # 遍历所有字段，寻找"X万元"或"XXX元"
        for v in c.values():
            if not isinstance(v, str):
                continue
            # 匹配 "20万元" / "20000元" / "5000 元"
            m = re.search(r"(\d+(?:\.\d+)?)\s*万元", v)
            if m:
                total += int(float(m.group(1)) * 10000)
                continue
            m = re.search(r"(\d+)\s*元", v)
            if m:
                total += int(m.group(1))
    return total


def _format_amount(yuan: int) -> str:
    """把元金额格式化为前端展示用字符串。"""
    if yuan <= 0:
        return "¥0"
    wan = yuan / 10000.0
    if wan >= 1:
        return f"¥{wan:.1f}万"
    return f"¥{yuan}"


@router.get("/stats", response_model=UserStatsResponse)
def get_stats(authorization: Optional[str] = Header(None)) -> UserStatsResponse:
    """我的数据：已审查合同数、高风险项总数、预估潜在权益风险金额。"""
    user_id = _require_user_id(authorization)
    files = repository.list_files_by_user(user_id)

    # 只统计有分析报告的文件
    reviewed = [f for f in files if f.get("clauses_json")]
    high_count = sum(f.get("high_risk_count", 0) for f in reviewed)
    amount_yuan = sum(_extract_risk_amount(f.get("clauses_json")) for f in reviewed)

    return UserStatsResponse(
        reviewed_count=len(reviewed),
        high_risk_count=high_count,
        estimated_risk_amount=_format_amount(amount_yuan),
    )


@router.get("/recent", response_model=RecentRecordsResponse)
def get_recent(
    authorization: Optional[str] = Header(None),
    limit: int = Query(3, ge=1, le=20),
) -> RecentRecordsResponse:
    """最近审查记录（默认 3 条）。"""
    user_id = _require_user_id(authorization)
    rows = repository.list_files_by_user(user_id, limit=limit)
    items: List[RecentRecordItem] = [_to_item(r) for r in rows]
    return RecentRecordsResponse(items=items)


@router.get("/history", response_model=HistoryListResponse)
def get_history(authorization: Optional[str] = Header(None)) -> HistoryListResponse:
    """完整审查历史。"""
    user_id = _require_user_id(authorization)
    rows = repository.list_files_by_user(user_id)
    items: List[RecentRecordItem] = [_to_item(r) for r in rows]
    return HistoryListResponse(items=items)


@router.delete("/history/{file_id}")
def delete_history(file_id: str, authorization: Optional[str] = Header(None)) -> dict:
    """删除某条审查历史记录。

    安全约束：
    - 必须登录
    - 仅当该 file_id 归当前用户所有时才删除（repository 内双条件校验）
    - 同时删除 uploads/ 下的物理文件
    - 返回明确的存在性语义（200 成功 / 404 不存在或不归该用户）
    """
    user_id = _require_user_id(authorization)
    stored_path = repository.delete_file_by_user(file_id, user_id)
    if stored_path is None:
        raise HTTPException(status_code=404, detail="记录不存在或不属于当前用户")

    # 清理物理文件
    if stored_path and os.path.exists(stored_path):
        try:
            os.remove(stored_path)
        except OSError as e:
            logger.warning("删除物理文件失败（数据库记录已删）：%s, %s", stored_path, e)

    return {"status": "ok", "file_id": file_id}


# ==================== 个人资料 ====================

class ProfileUpdateRequest(BaseModel):
    """个人资料更新请求体（自由 JSON，前端传什么存什么）。"""
    careerStage: Optional[str] = None
    industry: Optional[str] = None
    contractTypes: Optional[List[str]] = None
    legalSupport: Optional[str] = None
    province: Optional[str] = None
    city: Optional[str] = None
    district: Optional[str] = None
    experience: Optional[str] = None


@router.get("/profile")
def get_profile(authorization: Optional[str] = Header(None)) -> dict:
    """获取当前用户的个人资料。"""
    user_id = _require_user_id(authorization)
    profile = repository.get_user_profile(user_id)
    return {"profile": profile}


@router.put("/profile")
def update_profile(
    req: ProfileUpdateRequest,
    authorization: Optional[str] = Header(None),
) -> dict:
    """更新当前用户的个人资料（写入数据库）。

    前端完善个人资料后调用此接口，将资料持久化到 users.profile_json。
    """
    user_id = _require_user_id(authorization)
    # 合并已有资料（增量更新）
    existing = repository.get_user_profile(user_id)
    new_data = req.model_dump(exclude_none=True)
    existing.update(new_data)
    repository.update_user_profile(user_id, existing)
    logger.info("用户 %s 更新个人资料：%d 个字段", user_id, len(new_data))
    return {"status": "ok", "profile": existing}


# ==================== 偏好设置 ====================

class PrefsUpdateRequest(BaseModel):
    """偏好设置更新请求体。"""
    riskLevel: Optional[str] = None
    contractType: Optional[str] = None
    theme: Optional[str] = None


@router.get("/prefs")
def get_prefs(authorization: Optional[str] = Header(None)) -> dict:
    """获取当前用户的偏好设置。"""
    user_id = _require_user_id(authorization)
    prefs = repository.get_user_prefs(user_id)
    return {"prefs": prefs}


@router.put("/prefs")
def update_prefs(
    req: PrefsUpdateRequest,
    authorization: Optional[str] = Header(None),
) -> dict:
    """更新当前用户的偏好设置（写入数据库）。"""
    user_id = _require_user_id(authorization)
    existing = repository.get_user_prefs(user_id)
    new_data = req.model_dump(exclude_none=True)
    existing.update(new_data)
    repository.update_user_prefs(user_id, existing)
    return {"status": "ok", "prefs": existing}
