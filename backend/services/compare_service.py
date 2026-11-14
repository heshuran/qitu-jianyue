"""多份合同对比服务。

输入：多份已分析合同的 file_id 列表
输出：结构化对比报告（关键字段横向对比 + 综合推荐排序 + 整体结论）

实现策略：
1. 优先调用通义千问 LLM，给定各合同的字段摘要与风险概况，生成结构化对比 JSON
2. LLM 失败或未配置时，降级到基于规则的对比（按字段横向对齐 + 风险评分排序）
"""
import json
import logging
from typing import Any, Dict, List, Optional

from . import llm_client
from ..db import repository

logger = logging.getLogger(__name__)


# 抽取字段 -> 中文维度名（用于横向对比表格）
_FIELD_LABELS: List[tuple] = [
    ("position", "岗位"),
    ("work_location", "工作地点"),
    ("contract_type", "合同类型"),
    ("contract_term", "合同期限"),
    ("probation_period", "试用期长度"),
    ("probation_salary", "试用期工资"),
    ("regular_salary", "转正后月工资"),
    ("social_insurance_base", "社保缴纳基数"),
    ("has_competition_clause", "是否含竞业限制"),
    ("competition_duration", "竞业限制期限"),
    ("compensation_geography", "竞业限制地域"),
    ("competition_penalty", "竞业限制违约金"),
    ("early_leave_penalty", "提前离职违约金"),
]


def _value_to_str(val: Any) -> str:
    """把字段值转为可读字符串。"""
    if val is None:
        return "未约定"
    if isinstance(val, bool):
        return "是" if val else "否"
    if isinstance(val, (int, float)):
        return str(val)
    s = str(val).strip()
    return s if s else "未约定"


def _count_risks(clauses: List[Dict[str, Any]]) -> Dict[str, int]:
    """统计高/中/低风险条款数量。"""
    counts = {"high": 0, "mid": 0, "low": 0}
    for c in clauses:
        lvl = str(c.get("risk_level", "")).lower()
        if lvl in counts:
            counts[lvl] += 1
    return counts


def collect_contract_data(file_ids: List[str]) -> List[Dict[str, Any]]:
    """按 file_id 顺序收集每份合同的摘要数据。

    返回列表中每项包含：file_id, filename, contract_type, overall_risk,
    risk_score, high/mid/low_risk_count, fields
    """
    results: List[Dict[str, Any]] = []
    for fid in file_ids:
        file_rec = repository.get_file(fid)
        if not file_rec:
            continue
        report = repository.get_analysis_report(fid)
        fields_rec = repository.get_extracted_fields(fid)
        fields = fields_rec.get("fields") if fields_rec else None

        clauses = report.get("clauses", []) if report else []
        risks = _count_risks(clauses)

        results.append(
            {
                "file_id": fid,
                "filename": file_rec.get("filename", fid),
                "contract_type": report.get("contract_type") if report else None,
                "overall_risk": report.get("overall_risk") if report else None,
                "risk_score": report.get("risk_score") if report else None,
                "high_risk_count": risks["high"],
                "mid_risk_count": risks["mid"],
                "low_risk_count": risks["low"],
                "fields": fields or {},
            }
        )
    return results


def _build_dimensions(contracts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """基于抽取字段构造横向对比维度（规则实现，LLM 失败时兜底）。"""
    dimensions: List[Dict[str, Any]] = []
    for field_key, label in _FIELD_LABELS:
        values = [_value_to_str(c.get("fields", {}).get(field_key)) for c in contracts]
        # 跳过所有合同都"未约定"的维度，减少噪音
        if all(v == "未约定" for v in values):
            continue
        dimensions.append({"dimension": label, "values": values})
    return dimensions


def _build_ranking(contracts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """基于规则生成综合推荐排序（LLM 失败时兜底）。

    排序规则（得分越高越推荐）：
    - 风险评分越低越好（risk_score 越小，得分越高）
    - 高风险条款越少越好
    - 薪资维度做简单加分（正则抽取数字，越大越好）
    """
    import re

    def salary_score(fields: Dict[str, Any]) -> float:
        """从薪资字段粗略抽取数值，越大越好。"""
        text = " ".join(
            str(fields.get(k, ""))
            for k in ("regular_salary", "probation_salary")
        )
        nums = re.findall(r"(\d+(?:\.\d+)?)", text)
        if not nums:
            return 0.0
        # 取最大数值作为薪资参考
        return max(float(n) for n in nums)

    scored = []
    for c in contracts:
        risk_score = c.get("risk_score") or 50
        high = c.get("high_risk_count", 0)
        # 综合分：风险越低分越高，薪资越高分越高
        score = (100 - risk_score) * 0.6 + (0 if high == 0 else -high * 5) + min(salary_score(c.get("fields", {})), 50) * 0.4
        scored.append((score, c))

    scored.sort(key=lambda x: x[0], reverse=True)

    ranking = []
    for rank, (_, c) in enumerate(scored, start=1):
        reasons = []
        risk = c.get("overall_risk") or "未评估"
        if risk == "低":
            reasons.append("整体风险较低")
        elif risk == "高":
            reasons.append("整体风险较高，需谨慎")
        if c.get("high_risk_count", 0) == 0:
            reasons.append("无高风险条款")
        else:
            reasons.append(f"含 {c['high_risk_count']} 条高风险条款")
        salary = _value_to_str(c.get("fields", {}).get("regular_salary"))
        reasons.append(f"转正薪资：{salary}")
        ranking.append(
            {
                "rank": rank,
                "file_id": c["file_id"],
                "filename": c["filename"],
                "recommend_score": round(max(0, min(100, scored[rank - 1][0])), 1),
                "reasons": reasons,
            }
        )
    return ranking


def _build_overall_summary(contracts: List[Dict[str, Any]], ranking: List[Dict[str, Any]]) -> str:
    """基于规则生成整体对比结论。"""
    if not ranking:
        return "暂无足够数据生成对比结论。"
    best = ranking[0]
    parts = [
        f"本次共对比 {len(contracts)} 份合同。",
        f"综合风险与薪资等维度，推荐优先考虑「{best['filename']}」。",
    ]
    # 风险概况
    high_risk_contracts = [c for c in contracts if (c.get("overall_risk") == "高")]
    if high_risk_contracts:
        names = "、".join(c["filename"] for c in high_risk_contracts)
        parts.append(f"其中「{names}」整体风险评级为高，签约前建议重点协商或慎重考虑。")
    low_risk_contracts = [c for c in contracts if c.get("overall_risk") == "低"]
    if low_risk_contracts:
        names = "、".join(c["filename"] for c in low_risk_contracts)
        parts.append(f"「{names}」风险评级较低，条款相对友好。")
    return "".join(parts)


_SYSTEM_PROMPT = """你是劳动法领域的合同对比分析专家，立场站在求职者一方。
给定多份劳动合同的关键字段摘要与风险概况，请输出一份结构化的横向对比 JSON 报告，帮助求职者在多份 offer 之间做决策。

只返回 JSON 对象本身，不要 markdown 代码块，不要额外文字。

输出 JSON 结构：
{
  "dimensions": [
    {"dimension": "维度名称（如：转正后月工资）", "values": ["合同A取值", "合同B取值", ...]}
  ],
  "ranking": [
    {
      "rank": 1,
      "file_id": "合同对应的 file_id",
      "filename": "合同文件名",
      "recommend_score": 0-100 的推荐指数（越高越推荐）,
      "reasons": ["推荐理由1", "推荐理由2"]
    }
  ],
  "overall_summary": "整体对比结论（200-400字，站在求职者角度给出决策建议，兼顾风险与权益）"
}

要求：
1. dimensions 覆盖：岗位、工作地点、合同期限、试用期、转正薪资、社保基数、竞业限制（是否/期限/地域/违约金）、提前离职违约金等关键维度；若某维度所有合同都未约定，可不列出
2. ranking 按推荐指数从高到低排序，综合考虑：风险评分越低越好、高风险条款越少越好、薪资与权益越友好越好
3. overall_summary 要给出明确的倾向性建议，并提醒风险较高合同的注意事项
"""


def compare_contracts(file_ids: List[str]) -> Dict[str, Any]:
    """多份合同对比主入口。

    Args:
        file_ids: 已分析合同的 file_id 列表

    Returns:
        对比报告 dict：contracts / dimensions / ranking / overall_summary
    """
    contracts = collect_contract_data(file_ids)
    if len(contracts) < 2:
        raise ValueError("至少需要 2 份已分析的合同才能进行对比")

    # 性能优化：直接走规则实现（毫秒级本地计算），跳过 LLM 调用（原需 8-15 秒）
    # LLM 版本的 _call_llm_compare 保留但不再主流程调用，如需启用可恢复上方分支
    dimensions = _build_dimensions(contracts)
    ranking = _build_ranking(contracts)
    overall_summary = _build_overall_summary(contracts, ranking)
    return {
        "contracts": contracts,
        "dimensions": dimensions,
        "ranking": ranking,
        "overall_summary": overall_summary,
    }


def _call_llm_compare(
    contracts: List[Dict[str, Any]],
    rule_dimensions: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """调用 LLM 生成对比报告。失败返回 None。"""
    # 构造每份合同的简要摘要
    contract_briefs = []
    for idx, c in enumerate(contracts, start=1):
        fields = c.get("fields", {})
        brief = {
            "序号": idx,
            "file_id": c["file_id"],
            "文件名": c["filename"],
            "合同类型": c.get("contract_type") or "未知",
            "整体风险": c.get("overall_risk") or "未评估",
            "风险评分": c.get("risk_score"),
            "高风险条款数": c.get("high_risk_count", 0),
            "中风险条款数": c.get("mid_risk_count", 0),
            "关键字段": {
                label: _value_to_str(fields.get(key))
                for key, label in _FIELD_LABELS
            },
        }
        contract_briefs.append(brief)

    user_prompt = (
        "请对比以下 " + str(len(contracts)) + " 份劳动合同，按系统提示的 JSON 结构输出对比报告。\n\n"
        + json.dumps(contract_briefs, ensure_ascii=False, indent=2)
    )

    result = llm_client.chat_json(
        system_prompt=_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.0,
    )

    # 校验并规范化返回
    dimensions = result.get("dimensions")
    if not isinstance(dimensions, list):
        dimensions = rule_dimensions
    else:
        norm_dims = []
        for d in dimensions:
            if not isinstance(d, dict):
                continue
            dim = d.get("dimension")
            vals = d.get("values")
            if not dim or not isinstance(vals, list):
                continue
            # 补齐 values 长度
            while len(vals) < len(contracts):
                vals.append("未约定")
            norm_dims.append({"dimension": str(dim), "values": [str(v) for v in vals]})
        dimensions = norm_dims or rule_dimensions

    ranking = result.get("ranking")
    if isinstance(ranking, list):
        norm_ranking = []
        for idx, r in enumerate(ranking, start=1):
            if not isinstance(r, dict):
                continue
            norm_ranking.append(
                {
                    "rank": r.get("rank", idx),
                    "file_id": r.get("file_id", ""),
                    "filename": r.get("filename", ""),
                    "recommend_score": r.get("recommend_score", 0),
                    "reasons": r.get("reasons") or [],
                }
            )
        ranking = norm_ranking
    else:
        ranking = None

    overall_summary = result.get("overall_summary")
    if not isinstance(overall_summary, str) or not overall_summary.strip():
        overall_summary = None

    return {
        "dimensions": dimensions,
        "ranking": ranking,
        "overall_summary": overall_summary,
    }
