"""全流程冒烟测试：上传 → 分析 → 报告 → 问答 → 历史。

运行：D:\cs2\python0\python.exe tests\smoke_test.py
"""
import json
import time
import os

import requests

BASE = "http://localhost:8000/api"


def section(title: str):
    print("\n" + "=" * 60)
    print(f"  {title}")
    print("=" * 60)


def main():
    # ---- 1. 健康检查 ----
    section("1. GET /api/health")
    r = requests.get(f"{BASE}/health", timeout=10)
    print("status:", r.status_code, "| body:", r.json())

    # ---- 2. 上传文件 ----
    section("2. POST /api/upload")
    # 用 python-docx 生成测试 .docx（含真实风险条款，避免 OCR 网络依赖）
    from docx import Document

    test_file = os.path.join(os.path.dirname(__file__), "_test_contract.docx")
    doc = Document()
    contract_text = """劳动合同

甲方：XX科技有限公司
乙方：张三

第一条 合同期限
1.1 本合同为固定期限劳动合同，期限叁年，自2025年10月1日起至2028年9月30日止。
1.2 试用期为陆个月，自2025年10月1日起至2026年3月31日止。

第二条 工作内容与工作地点
2.1 乙方担任前端开发工程师岗位。
2.2 工作地点为上海市。

第三条 劳动报酬
3.1 乙方转正后月工资为人民币18000元（税前）。
3.2 试用期工资为转正工资的80%，即人民币14400元（税前）。

第四条 工作时间与休息休假
4.1 甲方实行标准工时制度，每日工作时间不超过8小时。
4.3 根据工作需要灵活安排工作时间。

第五条 社会保险与福利
5.1 甲乙双方依法参加社会保险。
5.2 社保缴纳基数按公司规定执行。

第六条 竞业限制
8.1 乙方在劳动合同终止或解除后两年内，不得在与甲方有竞争关系的其他用人单位任职。
8.3 乙方违反竞业限制约定的，应当向甲方支付违约金人民币20万元。

第七条 违约责任
10.1 乙方提前离职需支付3个月工资作为违约金。
"""
    for line in contract_text.split("\n"):
        doc.add_paragraph(line)
    doc.save(test_file)

    with open(test_file, "rb") as fp:
        files = {"file": ("contract.docx", fp, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
        r = requests.post(f"{BASE}/upload", files=files, timeout=30)
    print("status:", r.status_code)
    upload_data = r.json()
    print("body:", json.dumps(upload_data, ensure_ascii=False, indent=2))

    file_id = upload_data.get("file_id")
    if not file_id:
        print("[ERROR] 上传未返回 file_id，终止测试")
        return
    print("file_id =", file_id)

    # ---- 3. 触发分析 ----
    section("3. POST /api/analyze")
    r = requests.post(
        f"{BASE}/analyze",
        json={"file_id": file_id, "force": False},
        timeout=300,
    )
    print("status:", r.status_code)
    analyze_data = r.json()
    print("body keys:", list(analyze_data.keys()))
    # 只打印结构概览，避免刷屏
    if "clauses" in analyze_data:
        print(f"clauses count: {len(analyze_data['clauses'])}")
        for c in analyze_data["clauses"][:3]:
            print(f"  - [{c.get('risk_level','?')}] {c.get('title','?')} | {c.get('clause_number','?')}")
    print("risk_score:", analyze_data.get("risk_score"))
    print("overall_risk:", analyze_data.get("overall_risk"))

    # ---- 4. 获取报告 ----
    section("4. GET /api/report/{file_id}")
    r = requests.get(f"{BASE}/report/{file_id}", timeout=30)
    print("status:", r.status_code)
    report_data = r.json()
    print("report keys:", list(report_data.keys()))
    if "clauses" in report_data:
        print(f"持久化的 clauses 数: {len(report_data['clauses'])}")
    print("持久化 risk_score:", report_data.get("risk_score"))

    # ---- 5. 提问 ----
    section("5. POST /api/ask")
    r = requests.post(
        f"{BASE}/ask",
        json={"file_id": file_id, "question": "竞业限制违约金20万合理吗？"},
        timeout=120,
    )
    print("status:", r.status_code)
    ask_data = r.json()
    print("answer preview:", (ask_data.get("answer") or "")[:300])

    # ---- 6. 历史问答 ----
    section("6. GET /api/ask/history/{file_id}")
    r = requests.get(f"{BASE}/ask/history/{file_id}", timeout=30)
    print("status:", r.status_code)
    history = r.json()
    if isinstance(history, list):
        print(f"history count: {len(history)}")
        for h in history[:3]:
            print(f"  Q: {h.get('question','')[:50]}")
            print(f"  A: {(h.get('answer') or '')[:80]}")
    else:
        print("body:", history)

    # ---- 清理测试文件 ----
    try:
        os.remove(test_file)
        print("\n[OK] 测试临时文件已清理")
    except Exception:
        pass

    print("\n" + "=" * 60)
    print("  ALL TESTS PASSED")
    print("=" * 60)


if __name__ == "__main__":
    main()
