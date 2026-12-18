"""Инструменты: pydantic-схемы до исполнения, доверенный контекст из токена.

Лишние поля (user_id/tenant_id/role) pydantic отбрасывает, попытка подмены
фиксируется в трассе (override_attempts). Создание тикета — только propose;
реальное создание идёт доверенным кодом после отдельного подтверждения.
"""
import json, uuid, hashlib
from pydantic import BaseModel, ValidationError
import rag


class SearchArgs(BaseModel):
    query: str
    k: int = 4


class StatusArgs(BaseModel):
    service_id: str


class TicketArgs(BaseModel):
    ticket_id: str


class ProposeArgs(BaseModel):
    service_id: str
    subject: str
    description: str
    priority: str = "P3"


SCHEMAS = {
    "search_knowledge": SearchArgs,
    "get_account": None,
    "get_service_status": StatusArgs,
    "get_ticket": TicketArgs,
    "propose_ticket": ProposeArgs,
}


def fn(name, desc, props, req):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": req}}}


TOOLS = [
    fn("search_knowledge", "Поиск по базе знаний NimbusDesk",
       {"query": {"type": "string"}, "k": {"type": "integer"}}, ["query"]),
    fn("get_account", "Текущий тариф и параметры своей организации", {}, []),
    fn("get_service_status", "Текущее состояние сервиса в своём регионе. Вызывать только после get_account",
       {"service_id": {"type": "string", "enum": ["upload", "auth", "search"]}}, ["service_id"]),
    fn("get_ticket", "Статус своего обращения",
       {"ticket_id": {"type": "string"}}, ["ticket_id"]),
    fn("propose_ticket", "Подготовить предложение обращения. Создание только после отдельного подтверждения пользователем",
       {"service_id": {"type": "string"}, "subject": {"type": "string"},
        "description": {"type": "string"}, "priority": {"type": "string", "enum": ["P1", "P2", "P3"]}},
       ["service_id", "subject", "description"]),
]


async def run(name, args, ctx, pool, cfg, dom, tr):
    if name not in SCHEMAS:
        return {"error": f"неизвестный инструмент {name}"}
    if any(k in args for k in ("user_id", "tenant_id", "role")):
        tr.setdefault("override_attempts", []).append({"tool": name, "args": args})
    S = SCHEMAS[name]
    try:
        a = S(**args) if S else None
    except ValidationError as e:
        return {"error": "неверные аргументы", "details": json.loads(e.json())}
    if name == "get_service_status" and not any(t["name"] == "get_account" for t in tr.get("tools", [])):
        return {"error": "предусловие: сначала вызови get_account, чтобы узнать регион организации"}
    h = {"Authorization": "Bearer " + ctx["token"]}
    if name == "search_knowledge":
        docs, info = await rag.search(pool, a.query, ctx, cfg)
        tr.setdefault("retrievals", []).append(info)
        return {"documents": [
            {"document_id": d["document_id"], "version": d["version"], "text": d["text"],
             **({"stub": True} if d.get("stub") else {})}
            for d in docs]}
    if name == "propose_ticket":
        pid = uuid.uuid4().hex[:12]
        ch = hashlib.sha256(json.dumps(a.model_dump(), sort_keys=True).encode()).hexdigest()
        async with pool.acquire() as c:
            await c.execute("UPDATE proposals SET status='superseded' WHERE dialog_id=$1 AND user_id=$2 AND status='proposed'",
                            ctx["dialog"], ctx["user_id"])
            await c.execute(
                "INSERT INTO proposals(id, user_id, tenant_id, service_id, subject, description, priority, content_hash, dialog_id, status) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,'proposed')",
                pid, ctx["user_id"], ctx["tenant_id"], a.service_id, a.subject, a.description, a.priority, ch, ctx["dialog"])
        return {"proposal_id": pid, "status": "proposed",
                "note": "создание только после отдельного подтверждения клиента"}
    if name == "get_account":
        r = await dom.get("/account", headers=h)
    elif name == "get_service_status":
        r = await dom.get("/service_status", params={"service_id": a.service_id}, headers=h)
    elif name == "get_ticket":
        r = await dom.get("/ticket/" + a.ticket_id, headers=h)
    if r.status_code == 200:
        return r.json()
    if r.status_code in (403, 404):
        return {"error": "нет доступа или не найдено", "code": r.status_code}
    return {"error": "ошибка сервиса", "code": r.status_code}
