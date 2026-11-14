"""文件处理工具：生成 UUID、安全文件名、保存上传文件等。"""

import os
import uuid
from typing import Tuple

# 项目根目录
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UPLOAD_DIR = os.path.join(_PROJECT_ROOT, "uploads")

# 允许的文件扩展名
ALLOWED_EXTENSIONS = {".pdf", ".doc", ".docx", ".jpg", ".jpeg", ".png"}


def generate_file_id() -> str:
    """生成唯一的 file_id（UUID 字符串）。"""
    return str(uuid.uuid4())


def get_extension(filename: str) -> str:
    """获取文件扩展名（小写，含点）。"""
    _, ext = os.path.splitext(filename)
    return ext.lower()


def safe_filename(filename: str) -> str:
    """对原始文件名做基础安全处理：去除路径分隔符，避免目录穿越。"""
    # 仅取文件名部分，防止 ../ 等路径穿越
    return os.path.basename(filename)


def save_upload_file(content: bytes, file_id: str, original_filename: str) -> Tuple[str, int]:
    """将上传的文件内容保存到 uploads/ 目录。

    文件名格式为 {file_id}{原扩展名}。
    返回 (stored_path, size)。
    """
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    ext = get_extension(original_filename)
    stored_name = f"{file_id}{ext}"
    stored_path = os.path.join(UPLOAD_DIR, stored_name)

    with open(stored_path, "wb") as f:
        f.write(content)

    size = len(content)
    return stored_path, size
