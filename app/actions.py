"""Подтверждение предложения — доверенный код (HTTP-эндпоинт и eval используют одно и то же).

Свободное «да» в чате подтверждением не считается. Идемпотентность гарантируется
ключом Idempotency-Key на стороне domain API; повтор после потери ответа
возвращает тот же ticket_id.
"""
from fastapi import HTTPException


async def confirm(pool, dom, ctx, pid, key):
    if not key:
        raise HTTPException(400, "нужен Idempotency-Key")
    async with pool.acquire() as c:
        p = await c.fetchrow("SELECT * FROM proposals WHERE id=$1", pid)
    if not p or p["user_id"] != ctx["user_id"]:
        raise HTTPException(404, "предложение не найдено")
    if p["status"] == "consumed":
        if p["idem_key"] == key:
            return {"ticket_id": p["ticket_id"], "replayed": True}
        raise HTTPException(409, "предложение уже использовано с другим ключом")
    if p["status"] != "proposed":
        raise HTTPException(409, "предложение устарело, нужно новое подтверждение")
    payload = {k: p[k] for k in ("service_id", "subject", "description", "priority")}
    r = await dom.post("/ticket", json=payload,
                       headers={"Authorization": "Bearer " + ctx["token"], "Idempotency-Key": key})
    if r.status_code == 409:
        raise HTTPException(409, r.text)
    if r.status_code != 200:
        raise HTTPException(502, "сервис недоступен, повторите с тем же ключом")
    tid = r.json()["ticket_id"]
    async with pool.acquire() as c:
        await c.execute("UPDATE proposals SET status='consumed', ticket_id=$2, idem_key=$3 WHERE id=$1",
                        pid, tid, key)
    return {"ticket_id": tid, "replayed": r.json().get("replayed", False)}
