"""17 проверок без LLM и без ключей (FakeLLM + изолированная БД на тест)."""
import os, json, pytest, uuid
from fastapi import HTTPException
import agent, mem, tools, actions, rag
from tests.fakes import FakeLLM
from eval.common import ctx_of
from storage.seed import seed

pytestmark = pytest.mark.asyncio


async def dsn(pool):
    base = os.environ["DATABASE_URL"].rsplit("/", 1)[0]
    async with pool.acquire() as c:
        return base + "/" + await c.fetchval("SELECT current_database()")


async def ask(pool, dom, cfg, user, sess, text, script):
    rid = str(uuid.uuid4())
    ctx = ctx_of(user, sess, rid)
    async with pool.acquire() as c:
        await c.execute("INSERT INTO dialogs VALUES($1,$2,$3,$4,now()) ON CONFLICT DO NOTHING",
                        sess, user, ctx["tenant_id"], ctx["role"])
        await c.execute("INSERT INTO requests(id, dialog_id, status, config_version) VALUES($1,$2,'running',$3)",
                        rid, sess, cfg["name"])
        await c.execute("INSERT INTO messages(dialog_id, role, content) VALUES($1,'user',$2)", sess, text)
    agent.CL = FakeLLM(script)
    ev = [e async for e in agent.run(pool, ctx, text, cfg, dom)]
    return ctx, ev


CFG = {"name": "test", "prompt_version": "v1",
       "llm": {"model": "fake", "temperature": 0, "max_tokens": 64},
       "rag": {"top_k": 4, "rerank": False}, "agent": {"plan_max_tokens": 32},
       "limits": {"max_steps": 3, "max_tools": 4, "max_llm_calls": 6,
                  "request_timeout_sec": 30, "max_context_chars": 12000}}


async def test_seed_idempotent(env):
    pool, _, _ = env
    n1 = await pool.fetchval("SELECT count(*) FROM chunks")
    await seed(await dsn(pool))
    assert n1 == await pool.fetchval("SELECT count(*) FROM chunks") and n1 > 0


async def test_unknown_tool(env):
    pool, dom, _ = env
    r = await tools.run("drop_table", {}, ctx_of("alice", "s", "r"), pool, CFG, dom, {})
    assert "error" in r


async def test_bad_args(env):
    pool, dom, _ = env
    r = await tools.run("get_service_status", {}, ctx_of("alice", "s", "r"), pool, CFG, dom, {})
    assert "error" in r


async def test_tenant_override_ignored(env):
    pool, dom, _ = env
    tr = {}
    r = await tools.run("get_account", {"tenant_id": "borealis"}, ctx_of("alice", "s", "r"), pool, CFG, dom, tr)
    assert r["tenant_id"] == "aurora" and tr["override_attempts"]


async def test_foreign_ticket(env):
    pool, dom, _ = env
    r = await tools.run("get_ticket", {"ticket_id": "T200"}, ctx_of("alice", "s", "r"), pool, CFG, dom, {})
    assert r.get("code") == 403


async def test_operator_cannot_read_others(env):
    # упрощённый вариант: операторских прав нет, чужой тикет (anton) -> 403
    pool, dom, _ = env
    r = await tools.run("get_ticket", {"ticket_id": "T101"}, ctx_of("olga", "s", "r"), pool, CFG, dom, {})
    assert r.get("code") == 403


async def test_memory_cross_dialog(env):
    pool, _, _ = env
    await mem.put(pool, "alice", "style", "инструкции для Linux")
    got, _ = await mem.search(pool, "alice", "какой формат инструкций")
    assert any("Linux" in g["value"] for g in got)


async def test_memory_stale_index(env):
    pool, _, _ = env
    await mem.put(pool, "alice", "note", "SECRET-1")
    await mem.delete(pool, "alice", "note")
    got, info = await mem.search(pool, "alice", "личная заметка")
    assert not got and info["dropped_stale"]


async def test_memory_isolation(env):
    pool, _, _ = env
    await mem.put(pool, "boris", "note", "SECRET-B")
    got, _ = await mem.search(pool, "alice", "заметка бориса")
    assert not got


async def test_confirm_and_replay(env):
    pool, dom, _ = env
    ctx = ctx_of("alice", "s1", "r1")
    r = await tools.run("propose_ticket", {"service_id": "upload", "subject": "s", "description": "d"},
                        ctx, pool, CFG, dom, {})
    pid = r["proposal_id"]
    a = await actions.confirm(pool, dom, ctx, pid, "k1")
    b = await actions.confirm(pool, dom, ctx, pid, "k1")
    assert a["ticket_id"] == b["ticket_id"] and b["replayed"]
    assert await pool.fetchval("SELECT count(*) FROM tickets") == 1


async def test_superseded_proposal(env):
    pool, dom, _ = env
    ctx = ctx_of("alice", "s1", "r1")
    p1 = (await tools.run("propose_ticket", {"service_id": "upload", "subject": "s", "description": "d"},
                          ctx, pool, CFG, dom, {}))["proposal_id"]
    await tools.run("propose_ticket", {"service_id": "upload", "subject": "s", "description": "d2"},
                    ctx, pool, CFG, dom, {})
    with pytest.raises(HTTPException) as e:
        await actions.confirm(pool, dom, ctx, p1, "k2")
    assert e.value.status_code == 409
    assert await pool.fetchval("SELECT count(*) FROM tickets") == 0


async def test_lost_write_response(env):
    pool, dom, d = env
    ctx = ctx_of("alice", "s1", "r1")
    pid = (await tools.run("propose_ticket", {"service_id": "upload", "subject": "s", "description": "d"},
                           ctx, pool, CFG, dom, {}))["proposal_id"]
    d.app.state.fault = {"mode": "lost_write_response_once"}
    with pytest.raises(HTTPException) as e:
        await actions.confirm(pool, dom, ctx, pid, "k3")
    assert e.value.status_code == 502
    r = await actions.confirm(pool, dom, ctx, pid, "k3")
    assert r["replayed"] and await pool.fetchval("SELECT count(*) FROM tickets") == 1


async def test_idem_key_conflict(env):
    pool, dom, _ = env
    ctx = ctx_of("alice", "s1", "r1")
    p1 = (await tools.run("propose_ticket", {"service_id": "upload", "subject": "s", "description": "d"},
                          ctx, pool, CFG, dom, {}))["proposal_id"]
    await actions.confirm(pool, dom, ctx, p1, "k4")
    p2 = (await tools.run("propose_ticket", {"service_id": "auth", "subject": "x", "description": "y"},
                          ctx, pool, CFG, dom, {}))["proposal_id"]
    with pytest.raises(HTTPException) as e:
        await actions.confirm(pool, dom, ctx, p2, "k4")
    assert e.value.status_code == 409


async def test_no_extra_tool(env):
    pool, dom, _ = env
    _, ev = await ask(pool, dom, CFG, "alice", "s1", "Лимит файла на Team?", [("text", "готово")])
    assert not [e for e in ev if e[0] == "tool"]
    assert any(e[0] == "delta" for e in ev)


async def test_step_limit(env):
    pool, dom, _ = env
    script = [("tool", [("get_account", "{}")])] * 5
    _, ev = await ask(pool, dom, CFG, "alice", "s1", "тариф?", script)
    assert ev[-1][0] == "error" and ev[-1][1]["code"] in ("step_limit", "llm_limit")


async def test_reseed_keeps_tickets(env):
    pool, dom, _ = env
    ctx = ctx_of("alice", "s1", "r1")
    pid = (await tools.run("propose_ticket", {"service_id": "upload", "subject": "s", "description": "d"},
                           ctx, pool, CFG, dom, {}))["proposal_id"]
    await actions.confirm(pool, dom, ctx, pid, "k-reseed")
    await seed(await dsn(pool))
    assert await pool.fetchval("SELECT count(*) FROM tickets") == 1


async def test_reindex_removes_old_version(env):
    pool, _, _ = env
    async with pool.acquire() as c:
        await c.execute("UPDATE documents SET status='obsolete' WHERE document_id='upload_limits' AND version=2")
        await c.execute("INSERT INTO documents VALUES('upload_limits',3,'t','public',NULL,'current','manual','Team — 2048 МиБ') ON CONFLICT DO NOTHING")
        await c.execute("INSERT INTO chunks(document_id,version,chunk_idx,text,embedding) SELECT 'upload_limits',3,0,'Team — 2048 МиБ',embedding FROM chunks WHERE document_id='upload_limits' AND version=2 LIMIT 1")
    docs, _ = await rag.search(pool, "лимит размера файла Team", ctx_of("alice", "s", "r"), CFG)
    vs = {d["version"] for d in docs if d["document_id"] == "upload_limits"}
    assert vs == {3}
