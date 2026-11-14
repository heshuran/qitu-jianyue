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
    """
    if not llm_client.is_configured():
        logger.warning("LLM 未配置，跳过法律知识库初始化")
        return 0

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
        source = filename.replace(".txt", "")
        articles = _split_law_articles(text)
        for art in articles:
            art["source"] = source
            # id 加上 source 前缀，避免不同法律同名条文冲突
            art["id"] = f"{source}_{art['id']}"
        all_articles.extend(articles)
        logger.info("从 %s 解析出 %d 条法律条文", filename, len(articles))

    if not all_articles:
        logger.warning("未解析到任何法律条文")
        return 0

    # 入库
    documents = [a["text"] for a in all_articles]
    ids = [a["id"] for a in all_articles]
    metadatas = [{"source": a.get("source", ""), "article": a["text"][:30]} for a in all_articles]

    vector_store.add_documents(
        collection_name=vector_store.LAW_COLLECTION,
        documents=documents,
        ids=ids,
        metadatas=metadatas,
    )
    logger.info("法律知识库初始化完成，共入库 %d 条", len(all_articles))
    return len(all_articles)


def search_law(query: str, k: int = 5) -> List[str]:
    """检索与 query 最相关的 k 条法律条文。

    Args:
        query: 查询文本（通常是合同条款原文或用户问题）
        k: 返回条数

    Returns:
        相关法律条文文本列表
    """
    results = vector_store.query(
        collection_name=vector_store.LAW_COLLECTION,
        query_text=query,
        n_results=k,
    )
    return [r["document"] for r in results if r.get("document")]
