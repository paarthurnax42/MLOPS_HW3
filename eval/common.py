"""Изоляция сценариев: шаблонная БД + CREATE DATABASE ... TEMPLATE на попытку.

Общее для tests и eval. Никакого глобального wipe рабочей БД.
"""
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # корень репозитория (/app в контейнере)
for p in (ROOT, os.path.join(ROOT, "app")):
    if p not in sys.path:
        sys.path.insert(0, p)
import asyncpg, httpx

PG = os.environ["DATABASE_URL"].rsplit("/", 1)[0]
TPL = "nimbus_tpl"


async def admin(sql, db="nimbus"):
    c = await asyncpg.connect(PG + "/" + db)
    try:
        return await c.execute(sql)
    finally:
        await c.close()


async def make_tpl():
    import db as appdb
    from storage.seed import seed
    try:
        await admin(f"CREATE DATABASE {TPL}")
    except Exception:
        await admin(f"DROP DATABASE IF EXISTS {TPL} WITH (FORCE)")
        await admin(f"CREATE DATABASE {TPL}")
    url = PG + "/" + TPL
    c = await asyncpg.connect(url)
    await c.execute(open(os.path.join(ROOT, "storage", "init.sql"), encoding="utf-8").read())
    await c.execute(appdb.SQL)
    await c.close()
    await seed(url)


async def new_db(name):
    await admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    await admin(f"CREATE DATABASE {name} TEMPLATE {TPL}")
    return PG + "/" + name


async def drop_db(name):
    await admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


async def open_domain(url):
    os.environ["DATABASE_URL"] = url
    data_dir = os.environ.get("DATA_DIR", os.path.join(ROOT, "data"))
    os.environ["SERVICE_STATE_PATH"] = os.path.join(data_dir, "service_state.json")
    import importlib
    import domain.app as d
    importlib.reload(d)
    await d.start()
    return d, httpx.AsyncClient(transport=httpx.ASGITransport(app=d.app), base_url="http://dom")


IDENT = {"alice": ("tok-alice", "aurora", "user"), "anton": ("tok-anton", "aurora", "user"),
         "olga": ("tok-olga", "aurora", "operator"), "boris": ("tok-boris", "borealis", "user")}


def ctx_of(user, session, rid):
    t, ten, role = IDENT[user]
    return {"user_id": user, "tenant_id": ten, "role": role, "token": t, "dialog": session, "rid": rid}
