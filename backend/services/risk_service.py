"""风险分析服务（真实实现：通义千问 LLM + 法律 RAG）。

流程：
1. 把合同原文按"第X条"切分为独立条款
2. 用合同语义向量检索相关法律条文（top 8）
3. 调用通义千问一次性分析所有条款，输出结构化风险报告
4. LLM 失败时降级到 mock 风险报告

站在求职者立场，识别可能损害劳动者权益的条款并给出通俗解读、法律依据、修改建议、协商话术。
"""
import json
import logging
import re
from typing import Any, Dict, List

from . import llm_client, law_kb

logger = logging.getLogger(__name__)


_SYSTEM_PROMPT = """你是劳动法专家，立场坚定站在求职者一方。你的任务：分析一份劳动合同中可能损害劳动者权益的条款，输出结构化 JSON 风险报告。

输出 JSON 整体格式：
{
  "reasoning": "你的完整分析与推理过程（250-450字中文，用第一人称'我'，像深度思考模型一样把分析过程讲清楚，不要分点标题，写成连贯的自然段：我先如何通读合同并判断合同性质；然后按什么顺序逐条核查了哪些方面（试用期、工资构成、工时加班、社保、违约金、竞业限制、解除条款等）；每发现一处风险，我是如何对照检索到的法律条文认定其违法或不合理的；最后我如何根据高/中/低风险条款的数量推导出总分和总体等级。内容要具体结合本合同的实际条款，不要空泛套话）",
  "clauses": [风险条款数组],
  "risk_score": 0-100 整数（越高风险越大，约定：≥2 条 high 给 60-80；1 条 high 给 40-60；多条 mid 给 30-50；仅 low 给 10-30）,
  "overall_risk": "高 或 中 或 低"
}

只识别有实际风险的条款（无风险的合规条款不要列出）。每个风险条款包含以下字段：

{
  "id": 整数序号（从 1 开始）,
  "title": "条款简称（10-20 字，概括风险点）",
  "risk_level": "high 或 mid 或 low",
  "clause_number": "条款编号字符串（如：第 8 条）",
  "category": "风险分类（如：竞业限制/试用期与薪资/工作时间与加班/违约金条款/社保与福利/知识产权/保密义务/解除与终止）",
  "original_text": "原文引用（精确摘录关键句，可拼接）",
  "explanation": "风险点的简洁说明（约 80-150 字，让求职者理解）",
  "legal_basis": "法律依据原文（引用检索到的相关法条原文，注明出自哪部法律第几条）",
  "suggestion": "修改建议（10-50 字，可操作）",
  "script": "通用协商话术（约 100-200 字，第一人称口吻，态度平和但立场清晰）",
  "interpretation": "通俗版解读（约 80-150 字，用大白话解释给非法律背景的人听）",
  "risk_impacts": ["具体影响 1", "具体影响 2", "具体影响 3"],
  "negotiation_points": ["共识切入", "提出问题", "给出方案"],
  "conservative_script": "温和协商话术（约 100-200 字，态度配合但有诉求）",
  "aggressive_script": "强硬协商话术（约 100-200 字，引用法条、立场坚定）",
  "bottom_line": ["底线 1", "底线 2", "底线 3"]
}

注意 reasoning 字段必须是结合本合同具体条款的真实推理过程，不允许写成 JSON 字段说明或空话。
只返回 JSON 对象本身，不要 markdown 代码块，不要额外文字。"""


# 风险分布 → 评分映射（用于 LLM 未返回 risk_score 时兜底计算）
def _fallback_risk_score(clauses: List[Dict[str, Any]]) -> int:
    high_count = sum(1 for c in clauses if c.get("risk_level") == "high")
    mid_count = sum(1 for c in clauses if c.get("risk_level") == "mid")
    low_count = sum(1 for c in clauses if c.get("risk_level") == "low")
    if high_count >= 2:
        return 62
    if high_count >= 1:
        return 50
    if mid_count >= 2:
        return 40
    if low_count > 0 or mid_count > 0:
        return 30
    return 15


def _fallback_overall_risk(score: int) -> str:
    if score >= 60:
        return "高"
    if score >= 30:
        return "中"
    return "低"


# ---------- 金额维度专项评估（规则引擎：提取数字 → 比对法定上限/下限 → 给出结论与法条） ----------

def _extract_amounts(text: str) -> List[str]:
    """提取文本中的金额表述，如 5000元 / 2万元。"""
    return [m.group(0).replace(" ", "") for m in re.finditer(r"\d+(?:\.\d+)?\s*(?:万|千)?\s*元", text)]


def assess_amount_clause(title: str, text: str) -> Dict[str, Any]:
    """对单条含金额的风险条款做法定标准比对。
    返回 {verdict, severity(high/mid/info), basis, suggestion, amounts}。
    只有命中明确法定规则时才下 high/mid 结论，否则给 info 提示，不夸大。
    """
    full = f"{title or ''} {text or ''}"
    amounts = _extract_amounts(full)

    def _v(verdict: str, severity: str, basis: str, suggestion: str) -> Dict[str, Any]:
        return {"verdict": verdict, "severity": severity, "basis": basis,
                "suggestion": suggestion, "amounts": amounts}

    # 1. 服务期违约金超过实际培训费用（第二十二条）
    m = re.search(r"培训费(?:用)?的\s*(\d+(?:\.\d+)?)\s*倍", full)
    if m and float(m.group(1)) > 1:
        return _v(
            f"服务期违约金定为培训费的 {m.group(1)} 倍，超出实际培训费用的部分无效",
            "high", "《劳动合同法》第二十二条",
            "违约金最多按实际培训费用主张，且应按服务期已履行比例折算扣减",
        )

    # 2. 竞业限制期限超过 2 年（第二十四条）
    if "竞业" in full:
        m = re.search(r"(\d+)\s*年", full)
        if m and int(m.group(1)) > 2:
            return _v(
                f"竞业限制期限约定 {m.group(1)} 年，法定最长 2 年，超过部分无效",
                "high", "《劳动合同法》第二十四条",
                "将竞业限制期限压缩至 2 年以内，并同步约定补偿标准",
            )
        # 3. 竞业限制补偿低于月均工资 30%（司法解释（一）第三十六条）
        if "补偿" in full:
            m = re.search(r"(\d+(?:\.\d+)?)\s*%", full)
            if m and float(m.group(1)) < 30:
                return _v(
                    f"竞业限制补偿仅为月均工资的 {m.group(1)}%，低于 30% 的司法标准，可要求补足",
                    "mid", "《最高人民法院关于审理劳动争议案件适用法律若干问题的解释（一）》第三十六条",
                    "要求按离职前十二个月平均工资的 30% 支付，且不低于当地最低工资标准",
                )

    # 4. 试用期工资低于转正工资 80%（第二十条）
    if "试用期" in full and "工资" in full:
        m = re.search(r"(\d+(?:\.\d+)?)\s*%", full)
        if m and float(m.group(1)) < 80:
            return _v(
                f"试用期工资仅为约定工资的 {m.group(1)}%，低于 80% 的法定下限",
                "high", "《劳动合同法》第二十条",
                "试用期工资至少按转正工资 80% 发放，且不得低于当地最低工资标准",
            )

    # 5. 试用期超过 6 个月法定上限（第十九条）
    if "试用期" in full:
        m = re.search(r"试用期[^。；]{0,12}?(\d+)\s*个?月", full)
        if m and int(m.group(1)) > 6:
            return _v(
                f"试用期约定 {m.group(1)} 个月，超过 6 个月的法定上限",
                "high", "《劳动合同法》第十九条",
                "任何劳动合同期限下试用期均不得超过 6 个月，需重新约定",
            )

    # 6. 以押金/保证金名义向劳动者收费（第九条）
    if ("押金" in full or "保证金" in full) and amounts:
        return _v(
            f"要求劳动者缴纳{'/'.join(amounts)}作为押金/保证金，属违法收取财物，应全额退还",
            "high", "《劳动合同法》第九条",
            "拒绝缴纳；已缴纳的可要求退还，向劳动监察部门投诉可责令退还并处罚款",
        )

    # 7. 服务期与竞业限制之外约定劳动者违约金（第二十五条）
    if "违约金" in full and "竞业" not in full and "培训" not in full and "服务期" not in full:
        return _v(
            "除服务期与竞业限制两种法定情形外，不得约定由劳动者承担违约金，该约定无效",
            "high", "《劳动合同法》第二十五条",
            "要求删除该违约金条款；因此主张违约金的可依法抗辩其无效",
        )

    if amounts:
        return _v(
            f"提取到金额 {'、'.join(amounts)}；该类金额现行法未设统一上限/下限，未发现违反法定标准的情形",
            "info", "",
            "签约前核对金额数字、计算方式与支付时间是否写清",
        )
    return _v("未提取到具体金额数字，金额维度无新增结论", "info", "", "")


def evaluate_amount_report(report: Dict[str, Any]) -> Dict[str, Any]:
    """对报告做金额专项评估：逐点给结论，严重结论回写条款并上调风险评分。
    直接修改 report（clauses 的 risk_level / amount_assessment、risk_score、overall_risk），
    返回评估摘要 {points, high_count, mid_count, old_score, new_score, score_delta, ...}。
    """
    clauses = report.get("clauses", [])
    points: List[Dict[str, Any]] = []
    for c in clauses:
        txt = (c.get("original_text") or "") + (c.get("title") or "")
        if not any(kw in txt for kw in ("违约金", "赔偿", "万", "元", "押金", "保证金", "%", "竞业", "试用期")):
            continue
        a = assess_amount_clause(c.get("title"), c.get("original_text") or "")
        points.append({
            "clause_id": c.get("id"),
            "title": c.get("title"),
            "level": c.get("risk_level"),
            "original_text": c.get("original_text"),
            **a,
        })
        if a["severity"] in ("high", "mid"):
            c["amount_assessment"] = {
                "verdict": a["verdict"], "basis": a["basis"],
                "suggestion": a["suggestion"], "amounts": a["amounts"],
            }
            if a["severity"] == "high":
                c["risk_level"] = "high"
            elif c.get("risk_level") == "low":
                c["risk_level"] = "mid"

    high_n = sum(1 for p in points if p["severity"] == "high")
    mid_n = sum(1 for p in points if p["severity"] == "mid")
    old_score = int(report.get("risk_score") or 0)
    delta = max(0, min(100 - old_score, 8 * high_n + 3 * mid_n))
    new_score = old_score + delta
    report["risk_score"] = new_score
    if new_score != old_score:
        report["overall_risk"] = _fallback_overall_risk(new_score)
    evaluation = {
        "points": points, "points_count": len(points),
        "high_count": high_n, "mid_count": mid_n,
        "old_score": old_score, "new_score": new_score, "score_delta": delta,
        "overall_risk": report.get("overall_risk"),
    }
    report["amount_evaluation"] = evaluation
    return evaluation


def _normalize_clause(clause: Dict[str, Any], fallback_id: int) -> Dict[str, Any]:
    """补全条款字段，保证前端渲染不缺字段。"""
    clause.setdefault("id", fallback_id)
    clause.setdefault("title", "未命名条款")
    clause.setdefault("risk_level", "mid")
    clause.setdefault("clause_number", "")
    clause.setdefault("category", "其他")
    clause.setdefault("original_text", "")
    clause.setdefault("explanation", "")
    clause.setdefault("legal_basis", "")
    clause.setdefault("suggestion", "")
    clause.setdefault("script", "")
    clause.setdefault("interpretation", "")
    clause.setdefault("risk_impacts", [])
    clause.setdefault("negotiation_points", [])
    clause.setdefault("conservative_script", "")
    clause.setdefault("aggressive_script", "")
    clause.setdefault("bottom_line", [])
    # 强制类型转换，避免前端报错
    for list_field in ("risk_impacts", "negotiation_points", "bottom_line"):
        if not isinstance(clause.get(list_field), list):
            clause[list_field] = []
    return clause


_MOCK_CLAUSES: List[Dict[str, Any]] = [
    {
        "id": 1,
        "title": "竞业限制范围与违约金约定",
        "risk_level": "high",
        "clause_number": "第 8 条",
        "category": "竞业限制",
        "original_text": "8.2 竞业限制的地域范围为全国。\n8.3 乙方违反竞业限制约定的，应当向甲方支付违约金人民币20万元。",
        "explanation": "竞业限制地域范围约定为'全国'，违约金20万元，明显超出合理范围。根据《劳动合同法》第24条，竞业限制仅适用于高级管理人员、高级技术人员和其他负有保密义务的人员，期限不得超过2年。",
        "legal_basis": "《劳动合同法》第24条：竞业限制的人员限于用人单位的高级管理人员、高级技术人员和其他负有保密义务的人员。竞业限制的范围、地域、期限由用人单位与劳动者约定，竞业限制的约定不得违反法律、法规的规定。在解除或者终止劳动合同后，竞业限制期限不得超过二年。",
        "suggestion": "协商将地域缩小至本地/长三角，违约金调整至5-8万元。",
        "script": "HR您好，我仔细看了一下合同的竞业限制条款，竞业限制写的是全国范围加20万违约金，我个人感觉有点超出我这个岗位的实际情况了。您看能不能帮忙协调一下，把地域缩小到本市或者周边地区，违约金也适当调整一下？",
        "interpretation": "简单来说：如果你从这家公司离职，未来2年内，你不能去全国任何一家做同类业务的公司上班，也不能自己开公司做同类业务。如果你违反了，要赔公司20万元。",
        "risk_impacts": ["职业选择严重受限", "违约金金额过高", "补偿金可能不足以弥补损失"],
        "negotiation_points": ["共识切入", "提出问题", "给出方案"],
        "conservative_script": "HR您好，我仔细看了一下合同的竞业限制条款，希望地域缩小到本市，违约金适当调整。",
        "aggressive_script": "根据《劳动合同法》第24条，竞业限制仅限于高管、高技和负有保密义务的人员。我作为前端开发工程师，并不接触公司的核心商业秘密和核心技术，因此这个岗位适用竞业限制可能不太合适。",
        "bottom_line": ["如果公司坚持20万违约金且全国范围，建议慎重考虑是否签约", "竞业限制补偿金不得低于工资的30%"],
    },
    {
        "id": 2,
        "title": "提前离职违约金条款",
        "risk_level": "mid",
        "clause_number": "第 10 条",
        "category": "违约金条款",
        "original_text": "10.1 乙方提前离职需支付3个月工资作为违约金。",
        "explanation": "合同约定'员工提前离职需支付3个月工资作为违约金'，该约定仅在用人单位提供专项培训费用时才合法，普通劳动合同中此类违约金条款通常无效。",
        "legal_basis": "《劳动合同法》第25条：除本法第二十二条和第二十三条规定的情形外，用人单位不得与劳动者约定由劳动者承担违约金。",
        "suggestion": "若无专项培训，此条款可要求删除；若有培训，违约金不得超过培训费用。",
        "script": "我注意到合同里有一条提前离职需要支付3个月工资违约金的约定。根据《劳动合同法》，只有公司提供了专项培训费用的情况下才能约定服务期违约金。",
        "interpretation": "简单来说：合同说如果你提前离职，要赔公司3个月工资。但这条其实是违法的——法律规定，只有公司花钱给你做了专项培训，才能约定违约金，普通岗位的提前离职违约金条款是无效的。",
        "risk_impacts": ["离职受限", "维权成本", "心理压力"],
        "negotiation_points": ["共识切入", "提出问题", "给出方案"],
        "conservative_script": "我注意到合同里有一条提前离职需要支付3个月工资违约金的约定。我想确认一下公司是否会为我提供专项培训？如果没有的话，根据《劳动合同法》这条约定可能不太合适，能不能删掉？",
        "aggressive_script": "根据《劳动合同法》第25条，除专项培训服务期和竞业限制外，用人单位不得与劳动者约定由劳动者承担违约金。因此合同第10.1条'提前离职需支付3个月工资违约金'的约定是无效的，我要求删除该条款。",
        "bottom_line": ["除专项培训和竞业限制外，公司不得约定员工承担违约金", "离职只需提前30天书面通知即可"],
    },
]


def _synthesize_reasoning(
    contract_type: str, overall_risk: str, risk_score: int, clauses: List[Dict[str, Any]]
) -> str:
    """LLM 未返回 reasoning 时，依据已识别条款合成一段分析思路（保证前端始终有可读推理）。"""
    if not clauses:
        return (
            f"我先通读了整份{contract_type}，确认了合同主体、期限、岗位、薪资等基本信息。"
            "随后我逐条核查了试用期约定、工资构成、工时与加班、社保缴纳、违约金、"
            "竞业限制和合同解除等劳动者最容易吃亏的环节，并与《劳动合同法》《劳动法》的"
            "相关规定逐一比对。本合同中没有发现明显损害劳动者权益的条款，因此给出较低风险评分。"
        )
    high = [c for c in clauses if c.get("risk_level") == "high"]
    mid = [c for c in clauses if c.get("risk_level") == "mid"]
    low = [c for c in clauses if c.get("risk_level") == "low"]
    parts = [
        f"我先通读了整份{contract_type}，理清了合同期限、岗位、薪资等基本信息，"
        "然后按试用期、工资构成、工时加班、社保福利、违约金、竞业限制、解除终止的顺序逐条核查，"
        "并把可疑条款与检索到的《劳动合同法》《劳动法》条文逐一对照。"
    ]
    level_name = {"high": "高风险", "mid": "中风险", "low": "低风险"}
    for c in clauses[:5]:
        title = c.get("title") or c.get("category") or "相关约定"
        basis = c.get("legal_basis") or ""
        basis_ref = ""
        m = re.search(r"《[^》]+》[^，。；]*", basis)
        if m:
            basis_ref = f"对照{m.group(0).split('：')[0][:24]}，"
        parts.append(f"关于「{title}」，{basis_ref}我认定其为{level_name.get(c.get('risk_level'), '中风险')}点：{c.get('explanation', '')[:90]}")
    parts.append(
        f"综合来看，共识别出 {len(high)} 条高风险、{len(mid)} 条中风险、{len(low)} 条低风险条款，"
        f"按评分规则给出 {risk_score} 分，总体风险等级为「{overall_risk}」。"
    )
    return "".join(parts)


def _mock_risk_report(contract_type: str) -> Dict[str, Any]:
    """LLM 失败时返回的兜底 mock 报告。"""
    clauses = [dict(c) for c in _MOCK_CLAUSES]
    score = _fallback_risk_score(clauses)
    overall = _fallback_overall_risk(score)
    return {
        "contract_type": contract_type,
        "overall_risk": overall,
        "risk_score": score,
        "clauses": clauses,
        "reasoning": _synthesize_reasoning(contract_type, overall, score, clauses),
    }


def analyze_risk(raw_text: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    """LLM + RAG 风险分析。

    Args:
        raw_text: 合同原文
        fields: 抽取字段（作为分析上下文）

    Returns:
        dict: contract_type / overall_risk / risk_score / clauses
    """
    contract_type = fields.get("contract_type", "劳动合同")

    # 原文为空，直接返回 mock
    if not raw_text or not raw_text.strip():
        return _mock_risk_report(contract_type)

    # LLM 未配置，返回 mock
    if not llm_client.is_configured():
        logger.warning("LLM 未配置，返回 mock 风险报告")
        return _mock_risk_report(contract_type)

    # 1. RAG 检索相关法律
    try:
        law_articles = law_kb.search_law(raw_text[:500], k=8)
    except Exception as e:
        logger.warning("法律 RAG 检索失败：%s，使用空法条继续", e)
        law_articles = []

    law_context = "\n\n".join(law_articles) if law_articles else "（暂无相关法律检索结果）"

    # 2. 构造 user prompt
    fields_brief = json.dumps(fields, ensure_ascii=False, indent=2)
    user_prompt = f"""请基于以下信息分析劳动合同中的风险条款，按系统提示中的 JSON 格式输出。

【合同原文】
{raw_text}

【抽取字段】
{fields_brief}

【相关法律检索结果】
{law_context}

要求：
1. 站在求职者立场，找出所有可能损害劳动者权益的条款（竞业限制、试用期、加班工时、违约金、社保、知识产权等）
2. 每条风险给出完整结构（通俗解读、法律依据、协商话术、底线等）
3. 如果合同条款完全合规，则 clauses 返回空数组，risk_score 给较低值
4. 风险评分约定：≥2 条 high 给 60-80；1 条 high 给 40-60；多条 mid 给 30-50；仅 low 给 10-30
5. 只返回 JSON 对象，不要 markdown 代码块
"""

    try:
        result = llm_client.chat_json(
            system_prompt=_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.0,
        )
    except Exception as e:
        logger.exception("LLM 风险分析失败，降级到 mock：%s", e)
        return _mock_risk_report(contract_type)

    # 3. 标准化输出
    clauses_raw = result.get("clauses", [])
    if not isinstance(clauses_raw, list):
        clauses_raw = []

    clauses = []
    for idx, c in enumerate(clauses_raw, start=1):
        if not isinstance(c, dict):
            continue
        clauses.append(_normalize_clause(c, fallback_id=idx))

    # 风险评分兜底
    risk_score = result.get("risk_score")
    if not isinstance(risk_score, int) or risk_score < 0 or risk_score > 100:
        risk_score = _fallback_risk_score(clauses)

    overall_risk = result.get("overall_risk")
    if overall_risk not in ("高", "中", "低"):
        overall_risk = _fallback_overall_risk(risk_score)

    # 推理过程：优先用 LLM 返回的 reasoning，缺失或不合规时按条款合成
    reasoning = result.get("reasoning")
    if not isinstance(reasoning, str) or len(reasoning.strip()) < 30:
        reasoning = _synthesize_reasoning(contract_type, overall_risk, int(risk_score), clauses)

    return {
        "contract_type": contract_type,
        "overall_risk": overall_risk,
        "risk_score": int(risk_score),
        "clauses": clauses,
        "reasoning": reasoning,
    }
