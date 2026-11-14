# -*- coding: utf-8 -*-
"""
生成一份带风险条款的公司实习协议 .docx 文件
用途：作为"启途鉴约"AI 合同审查系统的测试样本
"""
import os
import sys

try:
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
except ImportError:
    print("python-docx 未安装，正在安装...")
    os.system(f'"{sys.executable}" -m pip install python-docx -q')
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement


def set_run_font(run, name="宋体", size=12, bold=False):
    """设置 run 字体（中英文）"""
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run._element.rPr.rFonts.set(qn('w:eastAsia'), name)


def add_title(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    run = p.add_run(text)
    set_run_font(run, "黑体", 22, True)


def add_heading(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    p.paragraph_format.space_before = Pt(6)
    run = p.add_run(text)
    set_run_font(run, "黑体", 14, True)


def add_para(doc, text, bold=False):
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    p.paragraph_format.first_line_indent = Pt(24)
    run = p.add_run(text)
    set_run_font(run, "宋体", 12, bold)


def add_clause(doc, num, title, body):
    """添加条款：编号+标题加粗，正文正常"""
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    p.paragraph_format.first_line_indent = Pt(24)
    run1 = p.add_run(f"第{num}条 {title}")
    set_run_font(run1, "宋体", 12, True)
    run2 = p.add_run(body)
    set_run_font(run2, "宋体", 12, False)


def main():
    doc = Document()

    # 页边距 A4 标准
    for section in doc.sections:
        section.top_margin = Cm(2.54)
        section.bottom_margin = Cm(2.54)
        section.left_margin = Cm(3.17)
        section.right_margin = Cm(3.17)

    # 添加页码
    footer = doc.sections[0].footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fldChar1 = OxmlElement('w:fldChar')
    fldChar1.set(qn('w:fldCharType'), 'begin')
    instrText = OxmlElement('w:instrText')
    instrText.set(qn('xml:space'), 'preserve')
    instrText.text = 'PAGE'
    fldChar2 = OxmlElement('w:fldChar')
    fldChar2.set(qn('w:fldCharType'), 'end')
    run = fp.add_run()
    run._element.append(fldChar1)
    run._element.append(instrText)
    run._element.append(fldChar2)

    # 标题
    add_title(doc, "公司实习协议")

    # 前言
    add_para(doc,
        "本协议由以下双方于____年____月____日在________________（地点）签订：")

    add_para(doc, "甲方（实习单位）：________________________", True)
    add_para(doc, "统一社会信用代码：________________________")
    add_para(doc, "法定代表人：________________________")
    add_para(doc, "注册地址：________________________")
    add_para(doc, "联系电话：________________________")
    add_para(doc, "")

    add_para(doc, "乙方（实习生）：________________________", True)
    add_para(doc, "身份证号码：________________________")
    add_para(doc, "住址：________________________")
    add_para(doc, "联系电话：________________________")
    add_para(doc, "就读学校及专业：________________________")
    add_para(doc, "")

    add_para(doc,
        "鉴于乙方系在校学生在甲方处进行实习实践活动，为明确双方权利义务，"
        "根据《中华人民共和国民法典》《中华人民共和国劳动合同法》等相关法律法规，"
        "双方在平等自愿、协商一致基础上，达成如下协议：")

    # 第一条 实习期限
    add_clause(doc, "一", "实习期限",
        "本协议实习期限为____个月，自____年____月____日起至____年____月____日止。"
        "其中实习试用期为____个月，自实习开始之日起算。实习试用期内，"
        "甲方有权随时解除本协议且不承担任何经济补偿责任。")

    # 第二条 实习岗位
    add_clause(doc, "二", "实习岗位及工作内容",
        "乙方在甲方____________部门担任____________岗位实习生。"
        "乙方应服从甲方的工作安排，按照甲方要求完成指派任务。"
        "甲方有权根据经营需要单方调整乙方实习岗位、工作内容、工作地点，"
        "乙方不得拒绝，否则视为乙方违反本协议。")

    # 第三条 实习津贴
    add_clause(doc, "三", "实习津贴",
        "甲方按月向乙方支付实习津贴人民币________元（大写：________________元整）。"
        "实习津贴按自然月计算，于次月____日前以银行转账方式支付。"
        "实习津贴为乙方在实习期间的全部对价，包含但不限于加班费、节假日补贴、"
        "高温津贴、交通补贴、餐补等所有费用。甲方无需为乙方缴纳社会保险及住房公积金。")

    # 第四条 工作时间（风险条款 - 超时工作）
    add_clause(doc, "四", "工作时间及休假",
        "乙方实行不定时工作制，每日工作时间由甲方根据工作需要安排，"
        "原则上每日工作不超过10小时，每周工作不超过6天。"
        "乙方在法定休假日、休息日加班的，视为乙方自愿无偿实习行为，甲方不另行支付加班费用。"
        "乙方年休假、病假、事假期间，甲方有权扣除相应实习津贴。")

    # 第五条 实习培训与服务期（风险条款 - 超额违约金）
    add_clause(doc, "五", "实习培训与服务期",
        "甲方为乙方提供专项实习培训，培训费用为人民币________元。"
        "乙方自培训结束之日起应在甲方处实习服务满____年。"
        "如乙方在服务期内提前终止实习的，应向甲方支付违约金，"
        "违约金金额为培训费用的5倍，并赔偿甲方因此遭受的全部损失。")

    # 第六条 保密条款（风险条款 - 范围过宽、期限过长）
    add_clause(doc, "六", "保密条款",
        "乙方在实习期间及实习结束后，对知悉的甲方商业秘密、技术信息、"
        "经营信息、客户资料、财务数据等承担保密义务。"
        "保密期限为自本协议签订之日起至商业秘密公开之日止，"
        "但不少于自实习结束之日起10年。"
        "乙方违反保密义务的，应向甲方支付违约金人民币________万元，"
        "并赔偿甲方因此遭受的全部损失。乙方的一切职务成果"
        "（包括但不限于作品、发明、设计、代码、文档）均归甲方所有，"
        "乙方不享有署名权及其他任何权利。")

    # 第七条 竞业限制（风险条款 - 期限超法定、无补偿）
    add_clause(doc, "七", "竞业限制",
        "乙方在实习期间及实习结束后3年内，不得在与甲方有竞争关系的单位任职，"
        "不得自行从事与甲方业务相同或类似的活动，"
        "不得以任何形式（包括但不限于投资、顾问、兼职）参与竞争性业务。"
        "竞业限制范围为全球范围。"
        "乙方违反竞业限制的，应向甲方支付违约金人民币________万元，"
        "并继续履行竞业限制义务。本协议项下竞业限制经济补偿已包含在实习津贴内，"
        "甲方不再另行支付。")

    # 第八条 实习期解约违约金（风险条款 - 违约金）
    add_clause(doc, "八", "提前解约责任",
        "乙方在实习期内未经甲方书面同意提前终止实习的，"
        "应向甲方支付违约金人民币________元（不低于实习津贴总额的3倍）。"
        "如因乙方提前解约给甲方造成损失，乙方还应全额赔偿，"
        "包括但不限于甲方为乙方支出的培训费、招聘费、管理费及预期收益损失。"
        "甲方有权从乙方应得款项中直接扣除上述违约金及赔偿金。")

    # 第九条 知识产权（风险条款 - 全部归属甲方）
    add_clause(doc, "九", "知识产权归属",
        "乙方在实习期间独立或合作完成的一切作品、发明、实用新型、外观设计、"
        "技术方案、算法模型、软件代码、数据集、研究报告等成果，"
        "不论是否在甲方场所或利用甲方设备完成，"
        "其全部知识产权（包括但不限于著作权、专利申请权、专利权、商业秘密权）"
        "均归甲方所有。乙方不享有任何署名权、获得报酬权及其他权利，"
        "且不可撤销地放弃一切相关人身及财产权利。")

    # 第十条 劳动保护（风险条款 - 免责）
    add_clause(doc, "十", "劳动保护与免责",
        "乙方在实习期间应自行注意人身及财产安全。"
        "乙方在实习期间、上下班途中及因实习活动外出期间发生的人身伤害、"
        "财产损失、疾病等，甲方不承担任何责任，"
        "不享受工伤保险待遇。乙方应自行购买商业保险。"
        "因乙方过错造成甲方或第三方损失的，乙方承担全部赔偿责任。")

    # 第十一条 考核与单方解除权（风险条款 - 单方权利）
    add_clause(doc, "十一", "考核与单方解除权",
        "甲方有权根据乙方实习表现进行不定期考核，"
        "考核结果甲方有权不予告知乙方。"
        "如甲方认定乙方考核不合格，有权单方解除本协议且不承担任何责任。"
        "乙方对本协议项下任何条款的解释如有异议，以甲方解释为准。")

    # 第十二条 争议解决
    add_clause(doc, "十二", "争议解决",
        "本协议项下争议应提交甲方所在地人民法院诉讼解决。"
        "在诉讼期间，乙方应继续履行本协议项下全部义务。"
        "败诉方应承担胜诉方因此支出的全部费用，包括但不限于律师费、诉讼费、"
        "保全费、鉴定费、差旅费等。")

    # 第十三条 其他
    add_clause(doc, "十三", "其他约定",
        "1. 本协议未尽事宜，按甲方规章制度及甲方解释执行。"
        "2. 甲方有权随时修改本协议条款，修改后即时生效，乙方应予接受。"
        "3. 本协议为格式协议，乙方一经签署即视为充分理解并同意全部条款。"
        "4. 本协议一式两份，甲方保存两份，乙方留存复印件，复印件与原件同等效力。")

    # 签署区
    add_para(doc, "")
    add_para(doc, "甲方（盖章）：________________________", True)
    add_para(doc, "法定代表人/授权代表签字：________________________")
    add_para(doc, "签订日期：____年____月____日")
    add_para(doc, "")
    add_para(doc, "乙方（签字）：________________________", True)
    add_para(doc, "签订日期：____年____月____日")

    # 保存到项目 uploads 目录之外的测试位置
    out_path = r"c:\Users\tree\Desktop\Qitujianyue\test_实习协议_含风险条款.docx"
    doc.save(out_path)
    print(f"OK 文件已生成：{out_path}")
    print(f"文件大小：{os.path.getsize(out_path)} 字节")


if __name__ == "__main__":
    main()
