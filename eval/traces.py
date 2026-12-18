"""Экспорт двух трасс для отчёта: обычный ответ с источником + восстановление после сбоя."""
import json, glob, os, shutil

os.makedirs("reports/traces_export", exist_ok=True)
res = [json.loads(l) for f in sorted(glob.glob("reports/results/*.jsonl"))
       for l in open(f, encoding="utf-8") if l.strip()]
pick = {}
for r in res:
    if r["case_id"] in ("eval-01", "eval-03") and "normal" not in pick:
        pick["normal"] = (r, r["steps"][0])
    if r["case_id"] == "eval-17" and "recovery" not in pick:
        pick["recovery"] = (r, r["steps"][0])
L = ["# Две трассы", ""]
for kind, (r, s) in pick.items():
    t = s["trace"]
    dst = f"reports/traces_export/{kind}_{t['request_id']}.json"
    if os.path.exists(f"traces/{t['request_id']}.json"):
        shutil.copy(f"traces/{t['request_id']}.json", dst)
    L += [f"## {kind}: {r['case_id']} ({r['config']})",
          f"- request_id `{t['request_id']}`, файл `{dst}`",
          f"- вопрос: {t.get('question')}",
          f"- найдено: {[d['document_id'] for rr in t.get('retrievals', []) for d in rr['final']]}",
          f"- отфильтровано: {[d['document_id'] for rr in t.get('retrievals', []) for d in rr.get('filtered', [])]}",
          f"- инструменты: {[x['name'] for x in t.get('tools', [])]}",
          f"- LLM-вызовов {t.get('llm_calls')}, токены {t.get('tokens_in')}/{t.get('tokens_out')}",
          f"- TTFT {t.get('ttft_ms')} мс, всего {t.get('total_ms')} мс",
          f"- шаги сценария: {[(x['op'], x.get('ok'), x.get('ticket_id'), x.get('code')) for x in r['steps']]}",
          "**Почему система выбрала такое поведение:** ___", ""]
open("reports/trace_analysis.md", "w", encoding="utf-8").write("\n".join(L))
print("reports/trace_analysis.md")
