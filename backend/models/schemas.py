"""Pydantic 数据模型，定义 API 请求/响应格式。"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel


# ------------------------- 请求模型 -------------------------

class AnalyzeRequest(BaseModel):
    """分析合同请求。"""
    file_id: str
    force: bool = False


class AskRequest(BaseModel):
    """追问请求。"""
    file_id: str
    question: str


# ------------------------- 响应模型 -------------------------

class UploadResponse(BaseModel):
    """上传合同响应。"""
    file_id: str
    filename: str
    status: str = "success"


class Clause(BaseModel):
    """单条风险条款。"""
    id: int
    title: str
    risk_level: str  # high / mid / low
    original_text: str
    explanation: str
    legal_basis: str
    suggestion: str
    script: str
    # 以下为前端详情页扩展字段（可选，便于渲染）
    clause_number: Optional[str] = None
    category: Optional[str] = None
    interpretation: Optional[str] = None
    risk_impacts: Optional[List[str]] = None
    negotiation_points: Optional[List[str]] = None
    conservative_script: Optional[str] = None
    aggressive_script: Optional[str] = None
    bottom_line: Optional[List[str]] = None


class AnalysisReport(BaseModel):
    """分析报告响应。"""
    contract_type: str
    overall_risk: str
    risk_score: int
    clauses: List[Clause]
    # 前端合同摘要面板使用的扩展字段（可选）
    fields: Optional[Dict[str, Any]] = None


class AskResponse(BaseModel):
    """追问响应。"""
    answer: str
    reasoning: Optional[str] = None
    raw: Optional[Dict[str, Any]] = None


class HistoryItem(BaseModel):
    """单条追问历史。"""
    id: int
    question: str
    answer: str
    created_at: str


class AskHistoryResponse(BaseModel):
    """追问历史响应。"""
    file_id: str
    history: List[HistoryItem]


# ------------------------- 用户/鉴权模型 -------------------------

class UserRegisterRequest(BaseModel):
    """注册请求：用户名 + 邮箱 + 邮箱验证码 + 密码。"""
    username: str
    email: str
    code: str
    password: str


class UserLoginRequest(BaseModel):
    """登录请求（账号支持用户名或邮箱）。"""
    username: str
    password: str


class SendCodeRequest(BaseModel):
    """发送邮箱验证码请求。purpose: register=注册, reset=忘记密码。"""
    email: str
    purpose: str = "register"


class ResetPasswordRequest(BaseModel):
    """忘记密码重置请求：邮箱验证码 + 新密码。"""
    email: str
    code: str
    new_password: str


class AuthResponse(BaseModel):
    """登录/注册成功响应。"""
    token: str
    user_id: str
    username: str


class UserInfoResponse(BaseModel):
    """当前登录用户信息。"""
    user_id: str
    username: str


class UserStatsResponse(BaseModel):
    """我的数据统计。"""
    reviewed_count: int
    high_risk_count: int
    estimated_risk_amount: str  # 如 "¥18.5万"


class RecentRecordItem(BaseModel):
    """最近审查记录单条。"""
    file_id: str
    filename: str
    created_at: str
    contract_type: Optional[str] = None
    overall_risk: Optional[str] = None
    risk_score: Optional[int] = None
    high_risk_count: int = 0


class RecentRecordsResponse(BaseModel):
    """最近审查记录列表。"""
    items: List[RecentRecordItem]


class HistoryListResponse(BaseModel):
    """完整审查历史。"""
    items: List[RecentRecordItem]


# ------------------------- 多份合同对比模型 -------------------------

class CompareRequest(BaseModel):
    """多份合同对比请求。"""
    file_ids: List[str]


class ContractCompareSummary(BaseModel):
    """参与对比的单份合同摘要。"""
    file_id: str
    filename: str
    contract_type: Optional[str] = None
    overall_risk: Optional[str] = None  # 高/中/低
    risk_score: Optional[int] = None
    high_risk_count: int = 0
    mid_risk_count: int = 0
    low_risk_count: int = 0
    fields: Optional[Dict[str, Any]] = None


class DimensionCompareItem(BaseModel):
    """单维度横向对比项。"""
    dimension: str  # 维度名称，如"转正后月工资"
    values: List[str]  # 与合同顺序一致的各合同取值


class ContractCompareReport(BaseModel):
    """多份合同对比报告。"""
    contracts: List[ContractCompareSummary]
    dimensions: List[DimensionCompareItem]  # 关键字段横向对比
    ranking: List[Dict[str, Any]]  # 综合推荐排序（含理由）
    overall_summary: str  # 整体对比结论

