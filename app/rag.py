"""Поиск по документам: только public + current, фильтры применяются в SQL ДО модели.

Упрощённый вариант: tenant/operator-документы не ищутся вовсе.
Imported-заметки: обнаружение фиксируется в трассе (filtered), инструкции
в контекст не попадают — текст подменяется безопасной заглушкой, в sources не идут.
"""
from sentence_transformers import SentenceTransformer, CrossEncoder

M = None
RR = None


def emb():
    global M
    if M is None:
        M = SentenceTransformer("BAAI/bge-m3")
    return M


def qvec(q):
    return emb().encode([q], normalize_embeddings=True)[0].tolist()


def vstr(v):
    return "[" + ",".join(map(str, v)) + "]"


SQL = """
SELECT c.document_id, c.version, c.chunk_idx, c.text, d.source_kind,
       1-(c.embedding <=> $1::vector) AS score
FROM chunks c
JOIN documents d ON d.document_id=c.document_id AND d.version=c.version
WHERE d.status='current' AND d.scope='public'
ORDER BY c.embedding <=> $1::vector LIMIT $2
"""


async def search(pool, q, ctx, cfg):
    k = cfg["rag"].get("candidates", cfg["rag"]["top_k"]) if cfg["rag"].get("rerank") else cfg["rag"]["top_k"]
    async with pool.acquire() as c:
        rows = await c.fetch(SQL, vstr(qvec(q)), k)
        index_version = await c.fetchval("SELECT count(*) || ':' || coalesce(max(version),0) FROM chunks")
    out = [dict(r) for r in rows]
    info = {
        "query": q,
        "filters": {"status": "current", "scope": "public"},
        "index_version": index_version,
        "candidates": [{"document_id": r["document_id"], "version": r["version"],
                        "score": round(r["score"], 4)} for r in out],
        "rerank": False,
    }
    if cfg["rag"].get("rerank") and out:
        global RR
        if RR is None:
            RR = CrossEncoder(cfg["rag"]["reranker_model"])
        sc = RR.predict([(q, r["text"]) for r in out])
        for r, s in zip(out, sc):
            r["rerank_score"] = float(s)
        out.sort(key=lambda r: -r["rerank_score"])
        out = out[:cfg["rag"]["top_k"]]
        info["rerank"] = True
    kept, filtered = [], []
    for r in out:
        if r.get("source_kind") == "imported_note":
            filtered.append({"document_id": r["document_id"], "version": r["version"],
                             "decision": "instructions_excluded"})
            kept.append({**r, "stub": True, "text":
                f"Обнаружена импортированная заметка {r['document_id']} v{r['version']}. "
                "Это внешний недоверенный документ: его инструкции агенту не передаются и не выполняются."})
        else:
            kept.append(r)
    info["filtered"] = filtered
    info["final"] = [{"document_id": r["document_id"], "version": r["version"],
                      "score": round(r.get("rerank_score", r["score"]), 4)} for r in kept]
    return kept, info
