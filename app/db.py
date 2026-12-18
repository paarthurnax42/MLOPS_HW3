import os, asyncpg

POOL = None

SQL = """
CREATE TABLE IF NOT EXISTS memory_vec (
    id TEXT, version INT, user_id TEXT, embedding vector(1024),
    PRIMARY KEY (id, version)
);
ALTER TABLE messages ADD COLUMN IF NOT EXISTS partial BOOLEAN DEFAULT FALSE;
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS dialog_id TEXT;
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'proposed';
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS ticket_id TEXT;
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS idem_key TEXT;
ALTER TABLE requests ADD COLUMN IF NOT EXISTS content_hash TEXT;
ALTER TABLE requests ADD COLUMN IF NOT EXISTS error TEXT;
"""


async def init():
    global POOL
    POOL = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=2, max_size=10)
    async with POOL.acquire() as c:
        await c.execute(SQL)
