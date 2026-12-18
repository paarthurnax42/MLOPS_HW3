"""Лист ручной смысловой оценки: reports/manual_scores.md.

Только 12 зафиксированных сценариев × 2 версии = 24 ответа.
Заполни facts_ok/note и внеси в reports/manual_scores.json:
{"eval-01|baseline": {"facts_ok": true, "note": "..."}, ...}
"""
import json, glob, os
from eval.aggregate import load_cases, eval_ids

cs = load_cases()
ids = eval_ids()
L = ["# Ручная оценка ответов", "",
     "Для каждого пункта заполни facts_ok (все обязательные факты есть и верны), note.",
     "Затем внеси в reports/manual_scores.json: {\"eval-01|baseline\": {\"facts_ok\": true, \"note\": \"...\"}}", ""]
for f in sorted(glob.glob("reports/results/*.jsonl")):
    for l in open(f, encoding="utf-8"):
        r = json.loads(l)
        if ids is not None and r["case_id"] not in ids:
            continue
        c = cs[r["case_id"]]
        facts = [x for st in c["steps"] if st["operation"] == "message" for x in st.get("required_facts", [])]
        for s in r["steps"]:
            if s["op"] != "message":
                continue
            L += [f"## {r['case_id']} | {r['config']}",
                  f"**Вопрос:** {s['trace'].get('question')}",
                  f"**Ответ:** {s['answer']}",
                  f"**Обязательные факты:** {facts}",
                  f"**Источники (авто):** {s.get('sources_ok')} | **Инструменты (авто):** {s.get('tools_ok')} | **Утечки:** {s.get('leaks')}",
                  "**facts_ok:** ___  **note:** ___", ""]
os.makedirs("reports", exist_ok=True)
open("reports/manual_scores.md", "w", encoding="utf-8").write("\n".join(L))
print("reports/manual_scores.md")
