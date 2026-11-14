"""合同分析接口 + 获取已保存报告接口。"""

from typing import Optional

from fastapi import APIRouter, HTTPException

from ..db import repository
from ..models.schemas import AnalyzeRequest, AnalysisReport
from ..services import extract_service, ocr_service, risk_service

router = APIRouter(tags=["analyze"])


def _get_fields(file_id: str) -> Optional[dict]:
    """获取抽取字段，不存在返回 None。"""
    fields_record = repository.get_extracted_fields(file_id)
    if fields_record:
        return fields_record.get("fields")
    return None


@router.post("/api/analyze", response_model=AnalysisReport)
def analyze_contract(req: AnalyzeRequest) -> AnalysisReport:
    """分析合同，返回风险报告。

    处理流程：
    1. 根据 file_id 查询文件记录，不存在返回 404
    2. 若 force=False 且已有报告，直接返回已保存报告
    3. 否则调用 OCR -> 信息抽取 -> 风险分析，并保存各阶段结果
    """
    # 1. 校验文件是否存在
    file_record = repository.get_file(req.file_id)
    if not file_record:
        raise HTTPException(status_code=404, detail="文件不存在，请先上传合同")

    # 2. 已有报告且不强制重新分析，直接返回
    if not req.force:
        existing = repository.get_analysis_report(req.file_id)
        if existing:
            return AnalysisReport(
                contract_type=existing["contract_type"],
                overall_risk=existing["overall_risk"],
                risk_score=existing["risk_score"],
                clauses=existing["clauses"],
                fields=_get_fields(req.file_id),
            )

    # 3. OCR 提取文本并保存
    raw_text, ocr_engine = ocr_service.extract_text(file_record["stored_path"])
    repository.save_contract_text(req.file_id, raw_text, ocr_engine)

    # 4. 信息抽取并保存
    fields = extract_service.extract_fields(raw_text)
    repository.save_extracted_fields(req.file_id, fields)

    # 5. 风险分析并保存
    result = risk_service.analyze_risk(raw_text, fields)
    repository.save_analysis_report(
        file_id=req.file_id,
        contract_type=result["contract_type"],
        overall_risk=result["overall_risk"],
        risk_score=result["risk_score"],
        clauses=result["clauses"],
    )

    return AnalysisReport(**result, fields=fields)


@router.get("/api/report/{file_id}", response_model=AnalysisReport)
def get_report(file_id: str) -> AnalysisReport:
    """获取已保存的分析报告（用于前端刷新后恢复）。"""
    report = repository.get_analysis_report(file_id)
    if not report:
        raise HTTPException(status_code=404, detail="该文件暂无分析报告")
    return AnalysisReport(
        contract_type=report["contract_type"],
        overall_risk=report["overall_risk"],
        risk_score=report["risk_score"],
        clauses=report["clauses"],
        fields=_get_fields(file_id),
    )
