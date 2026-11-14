"""多份合同对比接口。"""

from fastapi import APIRouter, HTTPException

from ..models.schemas import CompareRequest, ContractCompareReport
from ..services import compare_service

router = APIRouter(tags=["compare"])


@router.post("/api/compare", response_model=ContractCompareReport)
def compare_contracts(req: CompareRequest) -> ContractCompareReport:
    """对比多份已分析合同，返回横向对比报告。

    - 入参 file_ids：至少 2 份已分析合同的 file_id
    - 每份合同必须已有分析报告（先调用 /api/analyze），否则返回 400 提示
    - 报告包含：各合同摘要、关键字段横向对比、综合推荐排序、整体结论
    """
    file_ids = [fid.strip() for fid in req.file_ids if fid and fid.strip()]
    if len(file_ids) < 2:
        raise HTTPException(status_code=400, detail="至少需要 2 份合同才能进行对比")

    # 校验每份合同都有分析报告
    from ..db import repository

    missing = []
    for fid in file_ids:
        if not repository.get_file(fid):
            missing.append(fid)
            continue
        if not repository.get_analysis_report(fid):
            missing.append(fid)
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"以下合同尚未完成分析，请先单独审查后再对比：{', '.join(missing)}",
        )

    # 去重（保持顺序）
    seen = set()
    unique_ids = []
    for fid in file_ids:
        if fid not in seen:
            seen.add(fid)
            unique_ids.append(fid)
    if len(unique_ids) < 2:
        raise HTTPException(status_code=400, detail="请选择至少 2 份不同的合同进行对比")

    try:
        report = compare_service.compare_contracts(unique_ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return ContractCompareReport(**report)
