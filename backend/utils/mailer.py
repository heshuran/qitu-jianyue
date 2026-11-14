"""邮件发送工具：通过 SMTP 发送验证码邮件。

调用前需要 .env 中配置：
  SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASS

QQ 邮箱示例（SMTP_PASS 为授权码，非登录密码）：
  SMTP_HOST=smtp.qq.com
  SMTP_PORT=465
  SMTP_USER=xxx@qq.com
  SMTP_PASS=十六位授权码
"""
import logging
import os
import smtplib
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Optional

logger = logging.getLogger(__name__)

_SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.qq.com")
_SMTP_PORT = int(os.environ.get("SMTP_PORT", "465"))
_SMTP_USER = os.environ.get("SMTP_USER", "")
_SMTP_PASS = os.environ.get("SMTP_PASS", "")

PURPOSE_SUBJECT = {
    "register": "注册验证码",
    "reset": "重置密码验证码",
}


def is_configured() -> bool:
    """SMTP 是否已配置。"""
    return bool(_SMTP_USER and _SMTP_PASS)


def send_code_email(to_email: str, code: str, purpose: str) -> bool:
    """发送 6 位验证码邮件。发送成功返回 True，失败抛异常或返回 False。

    purpose: register / reset
    """
    if not is_configured():
        logger.error("SMTP 未配置：请在 .env 中设置 SMTP_USER / SMTP_PASS")
        return False

    subject = PURPOSE_SUBJECT.get(purpose, "验证码")
    body = (
        f"【启途鉴约】你的{subject}是：{code}\n\n"
        f"验证码 5 分钟内有效，请勿泄露给他人。\n"
        f"如非本人操作，请忽略本邮件。"
    )
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    # QQ SMTP 要求 From 头符合 RFC5322/RFC2047：中文显示名必须编码，否则 550 拒收
    msg["From"] = formataddr((str(Header("启途鉴约", "utf-8")), _SMTP_USER))
    msg["To"] = to_email

    try:
        if _SMTP_PORT == 465:
            with smtplib.SMTP_SSL(_SMTP_HOST, _SMTP_PORT, timeout=15) as s:
                s.login(_SMTP_USER, _SMTP_PASS)
                s.send_message(msg)
        else:
            with smtplib.SMTP(_SMTP_HOST, _SMTP_PORT, timeout=15) as s:
                s.starttls()
                s.login(_SMTP_USER, _SMTP_PASS)
                s.send_message(msg)
        logger.info("验证码邮件已发送至 %s（purpose=%s）", to_email, purpose)
        return True
    except Exception:
        logger.exception("验证码邮件发送失败（to=%s）", to_email)
        return False
