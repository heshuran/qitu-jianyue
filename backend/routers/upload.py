"""上传合同接口。"""

from typing import Optional

from fastapi import APIRouter, File, Header, HTTPException, UploadFile

from ..db import repository
from ..models.schemas import UploadResponse
from ..utils import auth as auth_utils
from ..utils import file_utils

router = APIRouter(tags=["upload"])


@router.post("/api/upload", response_model=UploadResponse)
async def upload_file(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(None),
) -> UploadResponse:
    """上传合同文件并保存到 uploads/ 目录。

    - 校验文件是否存在、文件名是否安全
    - 生成唯一 file_id（UUID）
    - 保存文件到 uploads/ 目录
    - 写入 files 表，status 为 uploaded
    - 若携带 Authorization: Bearer <token>，将 file_id 关联到当前用户
    - 否则作为游客上传，user_id 为 NULL（仍可正常审查）
    """
    # 校验文件是否存在
    if not file or not file.filename:
        raise HTTPException(status_code=400, detail="未接收到文件或文件名为空")

    filename = file_utils.safe_filename(file.filename)
    ext = file_utils.get_extension(filename)

    # 校验扩展名
    if ext not in file_utils.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件格式：{ext or '无扩展名'}，"
            f"仅支持 {', '.join(file_utils.ALLOWED_EXTENSIONS)}",
        )

    # 读取文件内容
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="文件内容为空")

    # 解析 token 得到 user_id（游客为 None）
    token = auth_utils.parse_bearer(authorization)
    user_id = auth_utils.get_user_id_by_token(token)  # None 时即游客上传

    # 生成 file_id 并保存文件
    file_id = file_utils.generate_file_id()
    stored_path, size = file_utils.save_upload_file(content, file_id, filename)

    # 写入数据库（带 user_id）
    repository.create_file_with_user(
        file_id=file_id,
        filename=filename,
        stored_path=stored_path,
        content_type=file.content_type,
        size=size,
        user_id=user_id,
        status="uploaded",
    )

    return UploadResponse(file_id=file_id, filename=filename, status="success")
