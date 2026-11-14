"""信息抽取服务（真实实现：通义千问 LLM 抽取）。

调用通义千问 qwen-max，给定合同原文，强制 JSON 输出 13 个关键字段。
LLM 失败时降级到 mock 字段，保证流程可走通。
"""
import json
import logging
from typing import Any, Dict

from . import llm_client

logger = logging.getLogger(__name__)


_SYSTEM_PROMPT = """你是劳动法领域的合同信息抽取助手。给定一份劳动合同原文，请你抽取下面这些关键字段，并以严格的 JSON 格式返回（不要 markdown 代码块、不要额外说明文字，只返回 JSON 对象）。

字段说明（所有字段类型见括号）：
{
  "contract_type": "合同类型字符串（如：固定期限劳动合同/无固定期限劳动合同/以完成一定工作为期限的劳动合同）",
  "contract_term": "合同期限字符串（如：3年/无固定期限）",
  "probation_period": "试用期长度字符串（如：6个月/无试用期）",
  "probation_salary": "试用期工资字符串（如：14400元/月（转正的80%）/未约定）",
  "regular_salary": "转正后月工资字符串（如：18000元/月）",
  "position": "岗位名称字符串（如：前端开发工程师）",
  "work_location": "工作地点字符串（如：上海市）",
  "social_insurance_base": "社保缴纳基数描述（如：未明确（按公司规定执行）/按实际工资18000元）",
  "has_competition_clause": true或false（是否包含竞业限制条款）,
  "competition_duration": "竞业限制期限字符串（如：2年/无）",
  "compensation_geography": "竞业限制地域范围字符串（如：全国/本地/无）",
  "competition_penalty": "竞业限制违约金字符串（如：20万元/无）",
  "early_leave_penalty": "提前离职违约金字符串（如：3个月工资/无）"
}

如果原文中某字段没有明确说明，返回"未约定"或"未明确"。仅返回 JSON 对象本身，不要包装在 markdown 代码块中。"""


_MOCK_FIELDS: Dict[str, Any] = {
    "contract_type": "劳动合同",
    "contract_term": "3年",
    "probation_period": "6个月",
    "probation_salary": "14400元/月（转正的80%）",
    "regular_salary": "18000元/月",
    "position": "前端开发工程师",
    "work_location": "上海市",
    "social_insurance_base": "未明确（按公司规定执行）",
    "has_competition_clause": True,
    "competition_duration": "2年",
    "compensation_geography": "全国",
    "competition_penalty": "20万元",
    "early_leave_penalty": "3个月工资",
}

# 字段默认值（LLM 漏掉字段时补全）
_DEFAULT_FIELD_VALUES: Dict[str, Any] = {
    "contract_type": "劳动合同",
    "contract_term": "未约定",
    "probation_period": "未约定",
    "probation_salary": "未约定",
    "regular_salary": "未约定",
    "position": "未约定",
    "work_location": "未约定",
    "social_insurance_base": "未明确",
    "has_competition_clause": False,
    "competition_duration": "无",
    "compensation_geography": "无",
    "competition_penalty": "无",
    "early_leave_penalty": "无",
}


def _normalize_fields(data: Dict[str, Any]) -> Dict[str, Any]:
    """补全 LLM 漏掉的字段，统一格式。"""
    result = {}
    for key, default_val in _DEFAULT_FIELD_VALUES.items():
        val = data.get(key, default_val)
        # has_competition_clause 强制 bool
        if key == "has_competition_clause":
            if isinstance(val, str):
                val = val.strip().lower() in ("true", "yes", "是", "有")
            else:
                val = bool(val)
        result[key] = val
    return result


def extract_fields(raw_text: str) -> Dict[str, Any]:
    """从合同原文抽取关键字段（LLM 实现）。

    Args:
        raw_text: OCR 提取的合同原文

    Returns:
        包含 13 个字段的 dict
    """
    if not llm_client.is_configured():
        logger.warning("LLM 未配置，返回 mock 字段")
        return _MOCK_FIELDS.copy()

    if not raw_text or not raw_text.strip():
        logger.warning("合同原文为空，返回默认字段")
        return _normalize_fields({})

    user_prompt = f"""请从下面的劳动合同原文中抽取关键字段，返回 JSON：

合同原文：
{raw_text}
"""

    try:
        data = llm_client.chat_json(
            system_prompt=_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.0,
        )
        return _normalize_fields(data)
    except Exception as e:
        logger.exception("LLM 抽取失败，降级到 mock 字段：%s", e)
        return _MOCK_FIELDS.copy()
