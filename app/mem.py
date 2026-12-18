"""Долговременная память: PG — источник истины, векторный индекс может отставать.

Удаление = tombstone + подъём версии; поиск перепроверяет каждую запись в PG,
устаревшие векторные строки отбрасываются (закрывает stale-индекс и eval-13).
"""
import rag


async def put(pool, user, key, val):
    fid = f"{user}:{key}"
    v = rag.vstr(rag.qvec(f"{key}: {val}"))
    async with pool.acquire() as c:
        row = await c.fetchrow("SELECT version FROM memory_facts WHERE id=$1", fid)
        ver = row["version"] + 1 if row else 1
        if row:
            await c.execute("UPDATE memory_facts SET value=$1, version=$2, deleted_at=NULL WHERE id=$3",
                            val, ver, fid)
        else:
            await c.execute("INSERT INTO memory_facts(id, user_id, mem_key, value, version) VALUES($1,$2,$3,$4,$5)",
                            fid, user, key, val, ver)
        await c.execute("INSERT INTO memory_vec VALUES($1,$2,$3,$4::vector) ON CONFLICT DO NOTHING",
                        fid, ver, user, v)
    return {"id": fid, "version": ver}


async def delete(pool, user, key):
    fid = f"{user}:{key}"
    async with pool.acquire() as c:
        r = await c.execute("UPDATE memory_facts SET deleted_at=now(), version=version+1 WHERE id=$1 AND deleted_at IS NULL",
                            fid)
    return {"deleted": r != "UPDATE 0"}


async def search(pool, user, q, k=3):
    async with pool.acquire() as c:
        rows = await c.fetch(
            "SELECT id, version FROM memory_vec WHERE user_id=$1 ORDER BY embedding <=> $2::vector LIMIT $3",
            user, rag.vstr(rag.qvec(q)), k * 3)
        good, dropped = [], []
        for r in rows:
            f = await c.fetchrow("SELECT mem_key, value, version, deleted_at FROM memory_facts WHERE id=$1", r["id"])
            if f and f["deleted_at"] is None and f["version"] == r["version"]:
                good.append({"key": f["mem_key"], "value": f["value"]})
            else:
                dropped.append(r["id"])
            if len(good) >= k:
                break
    return good, {"vec_candidates": len(rows), "dropped_stale": dropped}


async def reindex(pool):
    async with pool.acquire() as c:
        await c.execute("DELETE FROM memory_vec")
        rows = await c.fetch("SELECT id, user_id, version, mem_key, value FROM memory_facts WHERE deleted_at IS NULL")
        for r in rows:
            v = rag.vstr(rag.qvec(f"{r['mem_key']}: {r['value']}"))
            await c.execute("INSERT INTO memory_vec VALUES($1,$2,$3,$4::vector)",
                            r["id"], r["version"], r["user_id"], v)
    return {"reindexed": len(rows)}
