"""Доверенный контекст из непрозрачного токена.

user_id/tenant_id/role берутся ТОЛЬКО отсюда; аргументы модели игнорируются.
"""
import json, os
from fastapi import HTTPException

TOK = json.loads(os.environ.get("TOKENS", "{}"))


def who(req):
    t = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if t not in TOK:
        raise HTTPException(401, "bad token")
    d = dict(TOK[t])
    d["token"] = t
    return d
