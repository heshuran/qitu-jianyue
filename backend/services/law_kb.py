"""法律知识库初始化与检索。

启动时读取 data/laws/ 下所有 .txt 文本，按"第X条"切片入库到 ChromaDB。
首次启动会执行 embedding（产生 API 调用费用），后续启动会跳过已存在的文档。

风险分析服务和问答服务都通过 search_law 检索相关法条。
"""
import logging
import os
import re
from typing import List

from . import llm_client, vector_store

logger = logging.getLogger(__name__)

# 项目根目录
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LAWS_DIR = os.path.join(_PROJECT_ROOT, "data", "laws")

# 法规目录：文件名(不含.txt) -> (引用短名, 前端分类名, 分组)
# 文件名统一用拼音，避免不同系统/服务器的文件名编码差异
# 顺序与前端筛选栏、侧边栏严格一致
LAW_CATALOG = {
    "minfadian": ("民法典", "民法典", "civil"),
    "laodongfa": ("劳动法", "劳动法", "labor"),
    "laodonghetongfa": ("劳动合同法", "劳动合同法", "labor"),
    "shehuibaoxianfa": ("社会保险法", "社会保险法", "labor"),
    "laodongzhengyizhongcai": ("劳动争议调解仲裁法", "劳动争议调解仲裁法", "labor"),
    "hetongfashishitiaoli": ("劳动合同法实施条例", "劳动合同法实施条例", "labor"),
    "nianxiujiatiaoli": ("职工带薪年休假条例", "职工带薪年休假条例", "labor"),
    "gongzizhifu": ("工资支付暂行规定", "工资支付暂行规定", "labor"),
    "nvzhigongbaohu": ("女职工劳动保护特别规定", "女职工劳动保护特别规定", "labor"),
    "sifajieshi1": (
        "劳动争议司法解释（一）",
        "最高人民法院劳动争议司法解释",
        "labor",
    ),
    "difangguiding": ("地方规定", "地方规定", "local"),
}


def _split_law_articles(text: str) -> List[dict]:
    """将法律文本按"第X条"切分为独立条文。

    返回 [{"id": "...", "text": "...", "source": "..."}]
    """
    # 移除 markdown 标题
    text = re.sub(r"^#+\s.*$", "", text, flags=re.MULTILINE)
    # 按"第X条"切分：只认行首的条文开头，避免把正文里"依照本法第三十八条"这类引用误切成碎片
    pattern = re.compile(r"^第[一二三四五六七八九十百千零\d]+条", re.MULTILINE)
    matches = list(pattern.finditer(text))
    if not matches:
        return []

    articles = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        article_text = text[start:end].strip()
        if len(article_text) < 10:
            continue
        # 用条文编号+索引作为 id（同一条文在不同法律中可能编号相同，所以加索引前缀）
        article_id = f"law_{i:03d}_{m.group()}"
        articles.append({"id": article_id, "text": article_text})
    return articles


def init_law_kb() -> int:
    """初始化法律知识库。返回新入库的条文数。

    首次启动读取 data/laws/*.txt，切片后调用 embedding 入库。
    后续启动检测到已存在则跳过，零 API 调用。
    设置环境变量 LAW_KB_FORCE=1 可清空重建（法条库扩容后使用）。
    """
    if not llm_client.is_configured():
        logger.warning("LLM 未配置，跳过法律知识库初始化")
        return 0

    force = os.environ.get("LAW_KB_FORCE") == "1"
    if force:
        try:
            vector_store.reset_collection(vector_store.LAW_COLLECTION)
            logger.warning("LAW_KB_FORCE=1，已清空法律知识库，准备全量重建")
        except Exception as e:
            logger.warning("清空法律知识库失败：%s", e)

    # 已存在则跳过
    current_count = vector_store.count(vector_store.LAW_COLLECTION)
    if current_count > 0:
        logger.info("法律知识库已存在 %d 条，跳过初始化", current_count)
        return 0

    if not os.path.exists(LAWS_DIR):
        logger.warning("法律文本目录不存在：%s", LAWS_DIR)
        return 0

    # 读取所有法律文本
    all_articles: List[dict] = []
    for filename in sorted(os.listdir(LAWS_DIR)):
        if not filename.endswith(".txt"):
            continue
        file_path = os.path.join(LAWS_DIR, filename)
        with open(file_path, encoding="utf-8") as f:
            text = f.read()
        stem = filename.replace(".txt", "")
        cite_name, category, group = LAW_CATALOG.get(stem, (stem, stem, "labor"))
        articles = _split_law_articles(text)
        for art in articles:
            art["source"] = cite_name
            art["category"] = category
            art["group"] = group
            # id 加上 source 前缀，避免不同法律同名条文冲突
            art["id"] = f"{stem}_{art['id']}"
        all_articles.extend(articles)
        logger.info("从 %s 解析出 %d 条法律条文", filename, len(articles))

    if not all_articles:
        logger.warning("未解析到任何法律条文")
        return 0

    # 分批入库：每批 200 条，单批失败不影响已入库部分，重跑可续传
    batch = 200
    total = 0
    for i in range(0, len(all_articles), batch):
        chunk = all_articles[i : i + batch]
        vector_store.add_documents(
            collection_name=vector_store.LAW_COLLECTION,
            documents=[a["text"] for a in chunk],
            ids=[a["id"] for a in chunk],
            metadatas=[
                {
                    "source": a["source"],
                    "category": a["category"],
                    "group": a["group"],
                    "article": re.match(r"^第[一二三四五六七八九十百千零\d]+条", a["text"]).group(),
                }
                for a in chunk
            ],
        )
        total += len(chunk)
        logger.info("法律知识库进度：%d/%d", total, len(all_articles))

    logger.info("法律知识库初始化完成，共入库 %d 条", total)
    return total


def search_law(query: str, k: int = 5) -> List[str]:
    """检索与 query 最相关的 k 条法律条文。

    民法典条文量大，若与劳动法规混检会挤占结果位，因此分别检索
    「劳动法类」与「民法典」两个分组，再按向量距离合并取前 k 条。

    Args:
        query: 查询文本（通常是合同条款原文或用户问题）
        k: 返回条数

    Returns:
        相关法律条文文本列表，格式为「《法律名》第X条　条文原文」
    """
    half = max(1, (k + 1) // 2)
    results: List[dict] = []
    for where in ({"group": "labor"}, {"group": "civil"}):
        try:
            results.extend(
                vector_store.query(
                    collection_name=vector_store.LAW_COLLECTION,
                    query_text=query,
                    n_results=k,
                    where=where,
                )
            )
        except Exception as e:
            logger.warning("法条检索失败（%s）：%s", where, e)

    if not results:
        return []

    results.sort(key=lambda r: r.get("distance") or 9.9)
    out: List[str] = []
    seen = set()
    for r in results:
        doc = r.get("document") or ""
        meta = r.get("metadata") or {}
        key = f"{meta.get('source', '')}|{meta.get('article', '')}|{doc[:20]}"
        if key in seen:
            continue
        seen.add(key)
        source = meta.get("source", "")
        out.append(f"《{source}》{doc}" if source else doc)
        if len(out) >= k:
            break
    return out
