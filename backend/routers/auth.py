"""鉴权路由：发送验证码/注册/登录/忘记密码/查当前用户/登出。

token 通过 Authorization: Bearer <token> 传递。
密码使用 PBKDF2-SHA256 存储；token 持久化在 SQLite（重启不丢失）。
注册与忘记密码均需邮箱验证码（5 分钟有效，一次性，60 秒重发限流）。
"""
import re
import uuid
from typing import Optional

from fastapi import APIRouter, Header, HTTPException

from ..db import repository
from ..models.schemas import (
    AuthResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserInfoResponse,
    SendCodeRequest,
    ResetPasswordRequest,
)
from ..utils import auth as auth_utils
from ..utils import mailer

router = APIRouter(prefix="/api/auth", tags=["auth"])

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def _validate_email_format(email: str) -> None:
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="邮箱格式不正确")


@router.post("/send-code")
def send_code(req: SendCodeRequest) -> dict:
    """发送邮箱验证码。

    - purpose=register：该邮箱未被注册才能发送
    - purpose=reset：该邮箱必须已注册
    - 同一邮箱同一用途 60 秒内限发一次
    """
    email = req.email.strip().lower()
    _validate_email_format(email)

    if req.purpose not in ("register", "reset"):
        raise HTTPException(status_code=400, detail="purpose 仅支持 register / reset")

    if req.purpose == "register" and repository.get_user_by_email(email):
        raise HTTPException(status_code=409, detail="该邮箱已注册，请直接登录")
    if req.purpose == "reset" and not repository.get_user_by_email(email):
        raise HTTPException(status_code=404, detail="该邮箱未注册")

    if repository.has_recent_code(email, req.purpose, within_seconds=60):
        raise HTTPException(status_code=429, detail="发送太频繁，请 60 秒后再试")

    code = auth_utils.generate_verification_code()
    repository.save_verification_code(email, code, req.purpose)

    if not mailer.send_code_email(email, code, req.purpose):
        raise HTTPException(status_code=503, detail="验证码邮件发送失败，请稍后重试")

    return {"sent": True, "email": email, "cooldown": 60}


@router.post("/register", response_model=AuthResponse)
def register(req: UserRegisterRequest) -> AuthResponse:
    """注册新用户：用户名 + 邮箱验证码校验。

    - username: 3-32 字符，唯一
    - email: 邮箱格式，唯一，验证码校验通过
    - password: 6-64 字符
    """
    username = req.username.strip()
    email = req.email.strip().lower()
    code = req.code.strip()
    password = req.password
    if not (3 <= len(username) <= 32):
        raise HTTPException(status_code=400, detail="用户名长度需为 3-32 字符")
    if not (6 <= len(password) <= 64):
        raise HTTPException(status_code=400, detail="密码长度需为 6-64 字符")
    _validate_email_format(email)

    # 检查用户名 / 邮箱重复
    if repository.get_user_by_username(username):
        raise HTTPException(status_code=409, detail="用户名已被占用")
    if repository.get_user_by_email(email):
        raise HTTPException(status_code=409, detail="该邮箱已注册，请直接登录")

    # 校验邮箱验证码（一次性，失败立即终止）
    if not code or len(code) != 6:
        raise HTTPException(status_code=400, detail="请输入 6 位邮箱验证码")
    if not repository.verify_code(email, "register", code):
        raise HTTPException(status_code=400, detail="验证码错误或已过期")

    user_id = str(uuid.uuid4())
    password_hash = auth_utils.hash_password(password)
    repository.create_user(user_id, username, password_hash, email=email)

    token = auth_utils.create_token(user_id)
    return AuthResponse(token=token, user_id=user_id, username=username)


@router.post("/login", response_model=AuthResponse)
def login(req: UserLoginRequest) -> AuthResponse:
    """账号密码登录。账号支持用户名或注册邮箱。"""
    account = req.username.strip()
    user = repository.get_user_by_username(account) or repository.get_user_by_email(account.lower())
    if not user or not auth_utils.verify_password(req.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="账号或密码错误")

    token = auth_utils.create_token(user["user_id"])
    return AuthResponse(token=token, user_id=user["user_id"], username=user["username"])


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest) -> dict:
    """忘记密码：邮箱验证码校验通过后重置密码。"""
    email = req.email.strip().lower()
    code = req.code.strip()
    new_password = req.new_password
    if not (6 <= len(new_password) <= 64):
        raise HTTPException(status_code=400, detail="新密码长度需为 6-64 字符")

    user = repository.get_user_by_email(email)
    if not user:
        raise HTTPException(status_code=404, detail="该邮箱未注册")

    if not code or len(code) != 6:
        raise HTTPException(status_code=400, detail="请输入 6 位邮箱验证码")
    if not repository.verify_code(email, "reset", code):
        raise HTTPException(status_code=400, detail="验证码错误或已过期")

    repository.update_user_password(user["user_id"], auth_utils.hash_password(new_password))
    return {"status": "ok", "message": "密码已重置，请使用新密码登录"}


@router.get("/me", response_model=UserInfoResponse)
def get_current_user(authorization: Optional[str] = Header(None)) -> UserInfoResponse:
    """获取当前登录用户信息。"""
    token = auth_utils.parse_bearer(authorization)
    user_id = auth_utils.get_user_id_by_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="未登录或登录已失效")
    user = repository.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    return UserInfoResponse(user_id=user_id, username=user["username"])


@router.post("/logout")
def logout(authorization: Optional[str] = Header(None)) -> dict:
    """登出，注销当前 token。"""
    token = auth_utils.parse_bearer(authorization)
    auth_utils.revoke_token(token)
    return {"status": "ok"}
