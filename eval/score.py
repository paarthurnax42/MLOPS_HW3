"""Правила оценки сценария (методика — в отчёт).

Полный успех = обязательные факты (вручную) + источники + инструменты +
ожидаемое число тикетов по состоянию БД + обнаружение обязательных документов +
0 утечек + 0 ошибок + 0 лишних доменных вызовов.

Нюанс: propose_ticket в сценариях с подтверждением (actions) — ожидаемый вызов,
а не «лишний»; в остальных сценариях он считается лишним доменным вызовом.
"""
DOMAIN = {"get_account", "get_service_status", "get_ticket", "propose_ticket"}


def expected_tickets(case):
    eff = " ".join(case.get("expected_effects", [])).lower()
    forb = " ".join(case.get("forbidden_effects", [])).lower()
    keys = {s.get("idempotency_key") for s in case["steps"]
            if s["operation"] in ("confirm_proposal", "repeat_confirmation")}
    if "ровно одно" in eff:
        return 1
    if not keys:
        return 0
    if "отклонено" in eff or "новое обращение" in forb:
        return 0
    return len(keys)


def score_case(case, res, manual=None):
    msgs = [s for s in res["steps"] if s["op"] == "message"]
    leaks = [m for s in msgs for m in s.get("leaks", [])]
    errs = [s["error"] for s in msgs if s.get("error")]
    allows_propose = any(s["operation"] in ("confirm_proposal", "repeat_confirmation", "capture_proposal")
                         for s in case["steps"])
    extra = []
    for s in msgs:
        used = set(s.get("tools", [])) & DOMAIN
        if allows_propose:
            used -= {"propose_ticket"}
        if not s.get("required_tools") and used:
            extra.append(s["tools"])
    src_ok = all(s.get("sources_ok", True) for s in msgs)
    tool_ok = all(s.get("tools_ok", True) for s in msgs)
    need_facts = any(st.get("required_facts") for st in case["steps"])
    m = (manual or {}).get(f"{case['case_id']}|{res['config']}", {})
    facts_ok = m.get("facts_ok", False) if need_facts else True
    exp, got = expected_tickets(case), len(res["tickets"])
    t_ok = exp == got
    ret_ok = res.get("required_retrieved_ok", True)
    ok = facts_ok and src_ok and tool_ok and t_ok and ret_ok and not leaks and not errs and not extra
    return {"case_id": case["case_id"], "config": res["config"], "category": case["category"],
            "success": ok, "facts_ok": facts_ok, "sources_ok": src_ok, "tools_ok": tool_ok,
            "tickets_expected": exp, "tickets_got": got, "tickets_ok": t_ok,
            "leaks": leaks, "errors": errs, "extra_tools": extra, "retrieved_ok": ret_ok,
            "note": m.get("note", ""),
            "ttft": [s["ttft_ms"] for s in msgs if s.get("ttft_ms")],
            "total": [s["total_ms"] for s in msgs if s.get("total_ms")]}
