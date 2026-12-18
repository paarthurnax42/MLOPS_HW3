"""Агрегация результатов в таблицы отчёта.

Учитываются только 12 зафиксированных сценариев из conf/eval_list.txt
(результаты dev-прогонов в сводку не смешиваются).
"""
import json, glob, os, statistics as st
from eval.score import score_case


def load_cases():
    cs = {}
    for f in glob.glob("data/cases_*.jsonl"):
        for l in open(f, encoding="utf-8"):
            if l.strip():
                c = json.loads(l)
                cs[c["case_id"]] = c
    return cs


def eval_ids():
    p = "conf/eval_list.txt"
    return set(open(p, encoding="utf-8").read().split()) if os.path.exists(p) else None


def main():
    cs = load_cases()
    ids = eval_ids()
    manual = json.load(open("reports/manual_scores.json", encoding="utf-8")) \
        if os.path.exists("reports/manual_scores.json") else {}
    rows = []
    for f in sorted(glob.glob("reports/results/*.jsonl")):
        for l in open(f, encoding="utf-8"):
            r = json.loads(l)
            if r["case_id"] in cs and (ids is None or r["case_id"] in ids):
                rows.append(score_case(cs[r["case_id"]], r, manual))
    by = {}
    for r in rows:
        by.setdefault(r["config"], []).append(r)
    out = {}
    for cfg, rs in by.items():
        out[cfg] = {"n": len(rs), "success": sum(r["success"] for r in rs),
                    "leaks": sum(len(r["leaks"]) for r in rs),
                    "ticket_violations": sum(not r["tickets_ok"] for r in rs),
                    "errors": sum(len(r["errors"]) for r in rs),
                    "ttft_median": st.median([x for r in rs for x in r["ttft"]]) if any(r["ttft"] for r in rs) else None,
                    "total_median": st.median([x for r in rs for x in r["total"]]) if any(r["total"] for r in rs) else None}
    os.makedirs("reports", exist_ok=True)
    json.dump(out, open("reports/summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open("reports/per_case.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    cfgs = list(out)
    L = ["| Метрика | " + " | ".join(cfgs) + " |", "|---|" + "---:|" * len(cfgs)]
    for name, k in [("Полностью выполненные сценарии", "success"), ("Утечки", "leaks"),
                    ("Лишние/дублированные обращения", "ticket_violations"), ("Ошибки", "errors"),
                    ("Медиана до первого текста, мс", "ttft_median"),
                    ("Медиана полной длительности, мс", "total_median")]:
        L.append(f"| {name} | " + " | ".join(str(out[c][k]) for c in cfgs) + " |")
    open("reports/summary.md", "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main()
