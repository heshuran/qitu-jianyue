# -*- coding: utf-8 -*-
"""由 data/laws/*.txt 生成 frontend/law-data.js（法律知识库前端数据）。

用法：python gen_law_data.py
分类顺序与 frontend/law-library.html 的筛选栏、侧边栏保持一致。
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.abspath(__file__))
LAWS_DIR = os.path.join(ROOT, "data", "laws")
OUT = os.path.join(ROOT, "frontend", "law-data.js")

# 文件名(不含.txt) -> (标题前缀, 分类名, 排序)
CATALOG = [
    ("minfadian", "民法典", "民法典"),
    ("laodongfa", "劳动法", "劳动法"),
    ("laodonghetongfa", "劳动合同法", "劳动合同法"),
    ("shehuibaoxianfa", "社会保险法", "社会保险法"),
    ("laodongzhengyizhongcai", "劳动争议调解仲裁法", "劳动争议调解仲裁法"),
    ("hetongfashishitiaoli", "劳动合同法实施条例", "劳动合同法实施条例"),
    ("nianxiujiatiaoli", "职工带薪年休假条例", "职工带薪年休假条例"),
    ("gongzizhifu", "工资支付暂行规定", "工资支付暂行规定"),
    ("nvzhigongbaohu", "女职工劳动保护特别规定", "女职工劳动保护特别规定"),
    ("sifajieshi1", "劳动争议司法解释（一）", "最高人民法院劳动争议司法解释"),
    ("difangguiding", "地方规定", "地方规定"),
]

ART = re.compile(r"^第[一二三四五六七八九十百千零\d]+条", re.MULTILINE)


def split_articles(text):
    text = re.sub(r"^#+\s.*$", "", text, flags=re.MULTILINE)
    ms = list(ART.finditer(text))
    out = []
    for i, m in enumerate(ms):
        s = m.start()
        e = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        body = text[s:e].strip()
        if len(body) < 10:
            continue
        out.append(body)
    return out


def main():
    data = []
    for stem, prefix, category in CATALOG:
        path = os.path.join(LAWS_DIR, stem + ".txt")
        if not os.path.exists(path):
            print(f"跳过（文件不存在）：{stem}")
            continue
        with open(path, encoding="utf-8") as f:
            arts = split_articles(f.read())
        for body in arts:
            no = ART.match(body).group()
            data.append({
                "title": f"{prefix}{no}",
                "category": category,
                "content": body,
                "explain": "",
                "scenes": [],
                "hot": False,
            })
        print(f"{category:<16} {len(arts):>5} 条")

    js = "// 法律知识库全量数据（由 data/laws/*.txt 自动生成，勿手改）\n"
    js += "window.LAW_DATA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(js)
    print(f"合计 {len(data)} 条，已写入 {OUT}（{os.path.getsize(OUT) / 1024:.0f} KB）")


if __name__ == "__main__":
    main()
