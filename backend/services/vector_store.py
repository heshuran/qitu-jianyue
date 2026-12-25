"""ChromaDB 向量库封装。

法律知识库和合同条款库都存在同一个 ChromaDB 中，通过 collection 区分。
持久化目录在 data/chroma/，首次启动自动创建。
"""
import logging
import os
from typing import Dict, List, Optional

import chromadb
from chromadb.config import Settings

from . import llm_client

logger = logging.getLogger(__name__)

# 项目根目录
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHROMA_DIR = os.path.join(_PROJECT_ROOT, "data", "chroma")

# collection 名字
LAW_COLLECTION = "law_kb"
CONTRACT_COLLECTION = "contract_clauses"

# 单例 client
_chroma_client: Optional[chromadb.api.client.Client] = None


def _get_chroma() -> chromadb.api.client.Client:
    """获取 ChromaDB client 单例。"""
    global _chroma_client
    if _chroma_client is None:
        os.makedirs(CHROMA_DIR, exist_ok=True)
        _chroma_client = chromadb.PersistentClient(path=CHROMA_DIR)
    return _chroma_client


def get_collection(name: str):
    """获取或创建一个 collection。"""
    client = _get_chroma()
    return client.get_or_create_collection(
        name=name,
        metadata={"hnsw:space": "cosine"},
    )


def add_documents(
    collection_name: str,
    documents: List[str],
    ids: List[str],
    metadatas: Optional[List[Dict]] = None,
) -> None:
    """向 collection 批量添加文档（先 embedding 再 upsert）。

    Args:
        collection_name: collection 名
        documents: 文档文本列表
        ids: 文档 ID 列表（必须唯一）
        metadatas: 元数据列表（可选）
    """
    if not documents:
        return
    collection = get_collection(collection_name)

    # 过滤已存在的 id，避免重复 embedding 浪费成本
    existing_ids = set()
    try:
        existing = collection.get(ids=ids)
        if existing and existing.get("ids"):
            existing_ids = set(existing["ids"])
    except Exception:
        pass

    new_docs, new_ids, new_metas = [], [], []
    for i, doc in enumerate(documents):
        if ids[i] in existing_ids:
            continue
        new_docs.append(doc)
        new_ids.append(ids[i])
        if metadatas:
            new_metas.append(metadatas[i])

    if not new_docs:
        logger.info("[%s] 所有文档已存在，跳过 embedding", collection_name)
        return

    logger.info("[%s] 开始 embedding %d 条文档...", collection_name, len(new_docs))
    embeddings = llm_client.embed(new_docs)
    collection.upsert(
        ids=new_ids,
        documents=new_docs,
        embeddings=embeddings,
        metadatas=new_metas if new_metas else None,
    )
    logger.info("[%s] 入库完成", collection_name)


def query(
    collection_name: str,
    query_text: str,
    n_results: int = 5,
    where: Optional[Dict] = None,
) -> List[Dict]:
    """向量检索：返回最相似的 n 条文档。

    Args:
        collection_name: collection 名
        query_text: 查询文本
        n_results: 返回条数
        where: 元数据过滤条件（Chroma where 语法），如 {"group": "labor"}

    Returns:
        [{"document": str, "metadata": dict, "distance": float}]
    """
    collection = get_collection(collection_name)
    if collection.count() == 0:
        return []

    query_embedding = llm_client.embed([query_text])[0]
    result = collection.query(
        query_embeddings=[query_embedding],
        n_results=min(n_results, collection.count()),
        where=where,
        include=["documents", "metadatas", "distances"],
    )

    docs = result.get("documents", [[]])[0]
    metas = result.get("metadatas", [[]])[0]
    dists = result.get("distances", [[]])[0]

    return [
        {"document": docs[i], "metadata": metas[i] if i < len(metas) else {}, "distance": dists[i]}
        for i in range(len(docs))
    ]


def count(collection_name: str) -> int:
    """返回 collection 中文档数量。"""
    try:
        return get_collection(collection_name).count()
    except Exception:
        return 0


def reset_collection(collection_name: str) -> None:
    """删除并重建 collection（法条库扩容后清空重建用）。"""
    client = _get_chroma()
    try:
        client.delete_collection(collection_name)
    except Exception as e:
        logger.warning("删除 collection %s 失败：%s", collection_name, e)
    client.get_or_create_collection(name=collection_name, metadata={"hnsw:space": "cosine"})
