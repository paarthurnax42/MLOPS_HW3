import os
import pytest_asyncio, asyncpg
from eval.common import make_tpl, new_db, drop_db, open_domain  # настраивает sys.path (ROOT и ROOT/app)
import db as appdb


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def tpl():
    await make_tpl()
    return True


@pytest_asyncio.fixture
async def env(tpl):
    name = "t_" + os.urandom(4).hex()
    url = await new_db(name)
    pool = await asyncpg.create_pool(url, min_size=1, max_size=5)
    appdb.POOL = pool
    d, dom = await open_domain(url)
    yield pool, dom, d
    await dom.aclose()
    await d.app.state.db.close()
    await pool.close()
    await drop_db(name)
