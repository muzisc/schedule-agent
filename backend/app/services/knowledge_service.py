"""知识库检索（RAG 的"R"）。

知识库存的是**非结构化说明**：校历、宿舍门禁、图书馆开放、校区通勤指南。
注意校车时刻表不在这里——它要参与排程计算，存在 `bus_schedule` 结构化表里。

检索结果带 `source`，前端可以显示"依据：校园通勤指南"，这就是可解释性。
"""

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeChunk, KnowledgeDoc
from app.services.retrieval import search as tfidf_search


def split_chunks(content: str, max_len: int = 80) -> list[str]:
    """按句号切块，太长的再按长度切。块小一点，检索更准。"""
    sentences = [piece.strip() for piece in content.replace("；", "。").split("。") if piece.strip()]
    chunks: list[str] = []
    buffer = ""
    for sentence in sentences:
        if len(buffer) + len(sentence) + 1 <= max_len:
            buffer = f"{buffer}。{sentence}" if buffer else sentence
        else:
            if buffer:
                chunks.append(buffer + "。")
            buffer = sentence
    if buffer:
        chunks.append(buffer + "。")
    return chunks


def _doc_payload(doc: KnowledgeDoc, chunk_count: int) -> dict:
    preview = doc.content.strip()
    if len(preview) > 80:
        preview = preview[:80] + "…"
    return {
        "id": doc.id,
        "title": doc.title,
        "category": doc.category,
        "version": doc.version,
        "chunk_count": chunk_count,
        "preview": preview,
    }


def get_document(db: Session, doc_id: int) -> dict | None:
    """文档详情：正文 + 切块结果，供前端点击查看。"""
    doc = db.get(KnowledgeDoc, doc_id)
    if doc is None:
        return None
    chunks = db.scalars(
        select(KnowledgeChunk)
        .where(KnowledgeChunk.doc_id == doc_id)
        .order_by(KnowledgeChunk.seq)
    ).all()
    payload = _doc_payload(doc, len(chunks))
    payload["content"] = doc.content
    payload["chunks"] = [{"seq": chunk.seq, "content": chunk.content} for chunk in chunks]
    return payload


def list_documents(db: Session) -> list[dict]:
    """知识库文档列表。文档是全局的，不区分用户。"""
    docs = db.scalars(select(KnowledgeDoc).order_by(KnowledgeDoc.id.desc())).all()
    counts = dict(
        db.execute(
            select(KnowledgeChunk.doc_id, func.count()).group_by(KnowledgeChunk.doc_id)
        ).all()
    )
    return [_doc_payload(doc, counts.get(doc.id, 0)) for doc in docs]


def add_document(
    db: Session,
    *,
    title: str,
    category: str,
    content: str,
    version: str = "2026",
) -> dict:
    """新增一篇知识文档，并立即切块。下一次检索就能命中，不需要重建索引。"""
    doc = KnowledgeDoc(
        title=title.strip(),
        category=(category or "general").strip(),
        content=content.strip(),
        version=version.strip(),
    )
    db.add(doc)
    db.flush()

    chunks = split_chunks(doc.content)
    for seq, chunk in enumerate(chunks):
        db.add(KnowledgeChunk(doc_id=doc.id, seq=seq, content=chunk, embedding=[]))
    db.commit()
    db.refresh(doc)
    return _doc_payload(doc, len(chunks))


def delete_document(db: Session, doc_id: int) -> bool:
    """删除文档和它的所有片段。"""
    doc = db.get(KnowledgeDoc, doc_id)
    if doc is None:
        return False
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.doc_id == doc_id))
    db.delete(doc)
    db.commit()
    return True


def search(db: Session, query: str, top_k: int = 3) -> list[dict]:
    rows = db.execute(
        select(KnowledgeChunk, KnowledgeDoc).join(
            KnowledgeDoc, KnowledgeChunk.doc_id == KnowledgeDoc.id
        )
    ).all()
    if not rows:
        return []

    docs = [
        {
            "text": chunk.content,
            "meta": {
                "chunk_id": chunk.id,
                "title": doc.title,
                "category": doc.category,
                "source": f"知识库·{doc.title}",
            },
        }
        for chunk, doc in rows
    ]

    results = []
    for score, doc in tfidf_search(query, docs, top_k=top_k):
        results.append(
            {
                "score": round(score, 3),
                "text": doc["text"],
                "title": doc["meta"]["title"],
                "category": doc["meta"]["category"],
                "source": doc["meta"]["source"],
            }
        )
    return results


def context_for_prompt(snippets: list[dict]) -> str:
    """把检索结果拼成给模型的上下文。"""
    if not snippets:
        return "（无相关资料）"
    lines = [f"- [{item['source']}] {item['text']}" for item in snippets]
    return "\n".join(lines)
