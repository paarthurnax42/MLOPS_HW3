"""Идемпотентный seed корпуса знаний.

documents: upsert по (document_id, version) — ничего не удаляет;
chunks:    upsert по (document_id, version, chunk_idx).
Тикеты, диалоги и память не затрагиваются — повторный seed безопасен.
"""
import json, os, sys, asyncio
import asyncpg
from storage.chunker import chunk_text

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(_ROOT, "app") not in sys.path:
    sys.path.insert(0, os.path.join(_ROOT, "app"))


async def seed(url):
    from rag import emb  # общий синглтон bge-m3 с поиском (одна модель в памяти)
    m = emb()
    c = await asyncpg.connect(url)
    data_dir = os.environ.get("DATA_DIR", os.path.join(_ROOT, "data"))
    docs = [json.loads(l) for l in
            open(os.path.join(data_dir, "knowledge.jsonl"), encoding="utf-8")
            if l.strip()]
    n = 0
    for d in docs:
        await c.execute(
            "INSERT INTO documents VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT DO NOTHING",
            d["document_id"], d["version"], d["title"], d["scope"],
            d.get("tenant_id"), d["status"], d.get("source_kind"), d["text"])
        ch = chunk_text(d["text"])
        vs = m.encode(ch, normalize_embeddings=True)
        for i, (t, v) in enumerate(zip(ch, vs)):
            await c.execute(
                """INSERT INTO chunks(document_id, version, chunk_idx, text, embedding)
                   VALUES($1,$2,$3,$4,$5::vector)
                   ON CONFLICT (document_id, version, chunk_idx)
                   DO UPDATE SET text=EXCLUDED.text, embedding=EXCLUDED.embedding""",
                d["document_id"], d["version"], i, t,
                "[" + ",".join(map(str, v.tolist())) + "]")
            n += 1
    await c.close()
    print("docs:", len(docs), "chunks:", n)
    return {"docs": len(docs), "chunks": n}


if __name__ == "__main__":
    asyncio.run(seed(os.environ["DATABASE_URL"]))
