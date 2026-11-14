"""鉴权工具：密码哈希与 token 管理。

设计选择：
- 密码哈希使用标准库 hashlib.pbkdf2_hmac（SHA256 + 随机 salt + 10万次迭代），不引入额外依赖
- token 使用 secrets.token_urlsafe(32) 生成，存 SQLite（重启不丢失）
- token 通过 HTTP header 传递：Authorization: Bearer <token>
"""
import hashlib
import os
import secrets
from datetime import datetime
from typing import Optional

from ..db.database import get_connection, now_iso

# PBKDF2 迭代次数（10万次，平衡安全与性能）
_ITERATIONS = 100_000


def hash_password(password: str) -> str:
    """生成密码哈希。返回格式：iterations$salt_hex$hash_hex"""
    salt = os.urandom(16)
    hash_bytes = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _ITERATIONS
    )
    return f"{_ITERATIONS}${salt.hex()}${hash_bytes.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """校验密码。stored 是 hash_password 返回的字符串。"""
    try:
        iter_str, salt_hex, hash_hex = stored.split("$")
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, AttributeError):
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    # 常量时间比较，避免时序攻击
    return secrets.compare_digest(actual, expected)


def create_token(user_id: str) -> str:
    """为用户签发新 token，持久化到 SQLite。"""
    token = secrets.token_urlsafe(32)
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO auth_tokens (token, user_id, created_at) VALUES (?, ?, ?)",
            (token, user_id, now_iso()),
        )
        conn.commit()
    return token


def get_user_id_by_token(token: Optional[str]) -> Optional[str]:
    """根据 token 解析 user_id，无效返回 None。"""
    if not token:
        return None
    with get_connection() as conn:
        row = conn.execute(
            "SELECT user_id FROM auth_tokens WHERE token = ?", (token,)
        ).fetchone()
    return row[0] if row else None


def revoke_token(token: Optional[str]) -> None:
    if token:
        with get_connection() as conn:
            conn.execute("DELETE FROM auth_tokens WHERE token = ?", (token,))
            conn.commit()


def generate_verification_code(length: int = 6) -> str:
    """生成数字验证码（注册/忘记密码用），默认 6 位。"""
    import secrets as _secrets
    return "".join(str(_secrets.randbelow(10)) for _ in range(length))


def parse_bearer(authorization: Optional[str]) -> Optional[str]:
    """从 Authorization header 中解析 Bearer token。"""
    if not authorization:
        return None
    if not authorization.startswith("Bearer "):
        return None
    return authorization[len("Bearer "):].strip() or None
