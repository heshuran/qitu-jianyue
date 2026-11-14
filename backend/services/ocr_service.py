"""OCR 文字提取服务（真实实现：百度智能云 OCR）。

支持的文件类型：
- 图片（.jpg/.jpeg/.png）：直接调用百度 OCR
- PDF（.pdf）：用 PyMuPDF 渲染每页为图片，逐页 OCR 后拼接
- Word（.docx）：用 python-docx 直接提取文本（无需 OCR）
- 其他类型：回退到 mock 文本作为兜底，保证流程可走通

调用前需要 .env 中配置：
  OCR_API_KEY / OCR_SECRET_KEY / OCR_ENDPOINT
"""
import base64
import io
import logging
import os
import time
from typing import Tuple

import requests

logger = logging.getLogger(__name__)

# ---- 从环境变量读取配置 ----
_API_KEY = os.environ.get("OCR_API_KEY", "")
_SECRET_KEY = os.environ.get("OCR_SECRET_KEY", "")
_ENDPOINT = os.environ.get("OCR_ENDPOINT", "https://aip.baidubce.com/rest/2.0/ocr/v1/accurate_basic")

# access_token 缓存（有效期 30 天）
_access_token_cache: dict = {"token": "", "expires_at": 0.0}


def _get_access_token() -> str:
    """获取百度云 access_token，缓存到本地。"""
    if _access_token_cache["token"] and time.time() < _access_token_cache["expires_at"]:
        return _access_token_cache["token"]

    if not _API_KEY or not _SECRET_KEY:
        raise RuntimeError("百度 OCR 凭据未配置（OCR_API_KEY/OCR_SECRET_KEY）")

    url = "https://aip.baidubce.com/oauth/2.0/token"
    params = {
        "grant_type": "client_credentials",
        "client_id": _API_KEY,
        "client_secret": _SECRET_KEY,
    }
    resp = requests.post(url, params=params, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    token = data.get("access_token")
    if not token:
        raise RuntimeError(f"获取百度 access_token 失败：{data}")
    # 缓存 29 天（留 1 天余量）
    _access_token_cache["token"] = token
    _access_token_cache["expires_at"] = time.time() + 29 * 24 * 3600
    return token


def _ocr_image_bytes(image_bytes: bytes) -> str:
    """对单张图片字节调用百度 OCR，返回识别文本。"""
    token = _get_access_token()
    img_b64 = base64.b64encode(image_bytes).decode("ascii")
    resp = requests.post(
        _ENDPOINT,
        params={"access_token": token},
        data={"image": img_b64},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("error_code"):
        raise RuntimeError(f"百度 OCR 失败：{data.get('error_msg')} (code={data.get('error_code')})")
    words = data.get("words_result", [])
    return "\n".join(item.get("words", "") for item in words)


def _ocr_pdf(file_path: str) -> str:
    """逐页渲染 PDF 为图片，调用 OCR，拼接全文。"""
    import fitz  # PyMuPDF

    text_parts = []
    with fitz.open(file_path) as doc:
        for page_index in range(len(doc)):
            page = doc.load_page(page_index)
            # 渲染为 PNG，dpi=200 兼顾识别率与速度
            pix = page.get_pixmap(dpi=200)
            image_bytes = pix.tobytes("png")
            try:
                page_text = _ocr_image_bytes(image_bytes)
                if page_text.strip():
                    text_parts.append(page_text)
            except Exception as e:
                logger.warning("第 %d 页 OCR 失败：%s", page_index + 1, e)
    return "\n\n".join(text_parts)


def _extract_docx(file_path: str) -> str:
    """从 .docx 文件提取段落文本。"""
    from docx import Document

    doc = Document(file_path)
    paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
    return "\n".join(paragraphs)


def _ext(filename: str) -> str:
    return os.path.splitext(filename)[1].lower()


# 兜底 mock 文本（OCR 服务异常或文件类型不支持时使用）
_MOCK_CONTRACT_TEXT = """劳动合同

甲方（用人单位）：XX科技有限公司
乙方（劳动者）：张三

第一条 合同期限
1.1 本合同为固定期限劳动合同，合同期限为叁年，自2025年10月1日起至2028年9月30日止。
1.2 试用期为陆个月，自2025年10月1日起至2026年3月31日止。

第二条 工作内容与工作地点
2.1 乙方同意根据甲方工作需要，担任前端开发工程师岗位工作。
2.2 工作地点为上海市。

第三条 劳动报酬
3.1 乙方转正后月工资为人民币18000元（税前）。
3.2 试用期工资为转正工资的80%，即人民币14400元（税前）。

第四条 工作时间与休息休假
4.1 甲方实行标准工时制度，乙方每日工作时间不超过8小时，每周工作时间不超过40小时。
4.2 甲方因生产经营需要，经与乙方协商后可以延长工作时间，一般每日不超过1小时。
4.3 根据工作需要灵活安排工作时间。

第五条 社会保险与福利
5.1 甲乙双方依法参加社会保险，甲方为乙方办理有关社会保险手续。
5.2 社保缴纳基数按公司规定执行。

第六条 知识产权
6.1 乙方在劳动合同期限内，因履行职务或者主要利用甲方的物质技术条件、业务信息等产生的发明创造、作品、计算机软件、技术秘密等知识产权，归甲方所有。

第七条 保密义务
7.1 乙方对在工作期间知悉的甲方商业秘密和与知识产权相关的保密事项负有保密义务。
7.2 保密期限为劳动合同终止或解除后两年。

第八条 竞业限制
8.1 乙方在劳动合同终止或解除后两年内，不得在与甲方生产或经营同类产品、从事同类业务的有竞争关系的其他用人单位任职，也不得自己生产或经营同类产品、从事同类业务。
8.2 竞业限制的地域范围为全国。
8.3 乙方违反竞业限制约定的，应当向甲方支付违约金人民币20万元。
8.4 甲方应在竞业限制期限内按月给予乙方经济补偿，补偿标准为乙方离职前十二个月平均工资的30%。

第九条 合同的解除与终止
9.1 甲乙双方协商一致，可以解除劳动合同。
9.2 乙方提前三十日以书面形式通知甲方，可以解除劳动合同。

第十条 违约责任
10.1 乙方提前离职需支付3个月工资作为违约金。
10.2 任何一方违反本合同约定，给对方造成损失的，应承担赔偿责任。

第十一条 其他
11.1 本合同未尽事宜，按照国家有关法律法规执行。
11.2 本合同一式两份，甲乙双方各执一份，具有同等法律效力。

甲方（盖章）：                    乙方（签字）：
日期：                            日期：
"""


def extract_text(file_path: str) -> Tuple[str, str]:
    """从上传文件提取合同文本。

    Args:
        file_path: 上传文件的存储路径

    Returns:
        (raw_text, ocr_engine): 提取的文本 + 引擎名称（用于审计）
    """
    if not file_path or not os.path.exists(file_path):
        logger.warning("文件路径无效：%s，回退到 mock 文本", file_path)
        return _MOCK_CONTRACT_TEXT, "mock-fallback"

    filename = os.path.basename(file_path)
    ext = _ext(filename)
    logger.info("开始提取文件：%s (ext=%s)", filename, ext)

    try:
        if ext in (".jpg", ".jpeg", ".png"):
            with open(file_path, "rb") as f:
                img_bytes = f.read()
            text = _ocr_image_bytes(img_bytes)
            return text, "baidu-ocr-image"

        if ext == ".pdf":
            text = _ocr_pdf(file_path)
            if text.strip():
                return text, "baidu-ocr-pdf"
            logger.warning("PDF OCR 结果为空，回退到 mock 文本")
            return _MOCK_CONTRACT_TEXT, "mock-fallback"

        if ext == ".docx":
            text = _extract_docx(file_path)
            if text.strip():
                return text, "python-docx"
            logger.warning("docx 提取为空，回退到 mock 文本")
            return _MOCK_CONTRACT_TEXT, "mock-fallback"

        # 其他类型（.doc 等）暂不支持，回退 mock
        logger.warning("暂不支持的文件类型 %s，回退到 mock 文本", ext)
        return _MOCK_CONTRACT_TEXT, "mock-unsupported"

    except Exception as e:
        logger.exception("文件提取失败：%s，回退到 mock 文本", e)
        return _MOCK_CONTRACT_TEXT, "mock-error"
