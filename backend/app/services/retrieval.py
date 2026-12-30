"""轻量检索：字符 n-gram TF-IDF + 余弦相似度。

为什么不用向量数据库和 embedding 模型：
- 知识库只有几十个片段，语料规模决定一切：T F-IDF 在这个量级上效果够用；
- 中文分词器（jieba）会把"校车""明故宫"这类词切错，字符 bigram 反而更稳；
- 零依赖、零下载、断网可用，演示不会因为模型下载失败而挂掉。

如果以后要换成真 embedding，只需要替换 `search()` 内部实现，
接口（返回带来源的片段）保持不变。
"""

import math
import re
from collections import Counter

CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
WORD = re.compile(r"[a-zA-Z0-9]+")


def tokenize(text: str) -> list[str]:
    """中文按相邻两字切，英文数字按词切。"""
    lowered = text.lower()
    tokens: list[str] = []
    for run in CJK_RUN.findall(lowered):
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[index : index + 2] for index in range(len(run) - 1))
    tokens.extend(WORD.findall(lowered))
    return tokens


def _vector(tokens: list[str], idf: dict[str, float]) -> dict[str, float]:
    counts = Counter(tokens)
    return {
        term: (1 + math.log(count)) * idf[term]
        for term, count in counts.items()
        if term in idf
    }


def search(query: str, docs: list[dict], top_k: int = 3) -> list[tuple[float, dict]]:
    """docs: [{"text": ..., "meta": {...}}]，返回 [(相似度, 文档)]。"""
    if not docs:
        return []

    doc_tokens = [tokenize(doc["text"]) for doc in docs]
    total = len(docs)

    df: Counter[str] = Counter()
    for tokens in doc_tokens:
        df.update(set(tokens))
    idf = {term: math.log((total + 1) / (count + 1)) + 1 for term, count in df.items()}

    query_vector = _vector(tokenize(query), idf)
    if not query_vector:
        return []
    query_norm = math.sqrt(sum(value * value for value in query_vector.values()))

    scored: list[tuple[float, dict]] = []
    for doc, tokens in zip(docs, doc_tokens):
        vector = _vector(tokens, idf)
        norm = math.sqrt(sum(value * value for value in vector.values())) or 1
        if not vector:
            continue
        dot = sum(query_vector.get(term, 0.0) * vector.get(term, 0.0) for term in vector)
        score = dot / (query_norm * norm)
        if score > 0:
            scored.append((score, doc))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored[:top_k]
