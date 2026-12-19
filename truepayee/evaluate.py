"""Evaluation: the ONLY code that reads data/vendors_truth.csv. It runs the engine first (from cache), then compares.

Scoring (PLAN section 8):
  matchable row (must_not_auto_match = no, a real company):
      correct auto-match = good, review = acceptable (counts toward the review rate),
      wrong auto-match = failure, cannot_verify = miss
  must_not_auto_match = yes: any auto-match = failure, review or cannot_verify = handled safely
An auto-match is correct when an expected domain is one of the matched record's domains (primary or alias).
expected_domain may list several accepted domains separated by "|" (a company with two official sites).

    python -m truepayee.evaluate          # prints the report, writes state/eval.json
"""
import csv
import json
from collections import defaultdict
from itertools import combinations

from truepayee.run_batch import ROOT, run

TRUTH = ROOT / "data" / "vendors_truth.csv"


def load_truth() -> dict[str, dict]:
    with open(TRUTH, newline="", encoding="utf-8") as f:
        return {r["row_id"]: r for r in csv.DictReader(f)}


def _dom(d: str | None) -> str:
    return (d or "").strip().lower().removeprefix("www.")


def expected(t: dict) -> set[str]:
    return {_dom(d) for d in (t["expected_domain"] or "").split("|") if _dom(d)}


def must_not(t: dict) -> bool:
    return t["must_not_auto_match"].strip().lower() == "yes"


def matchable(t: dict) -> bool:
    return not must_not(t) and bool(expected(t))


def _correct(r: dict, t: dict) -> bool:
    return bool(expected(t) & ({_dom(d) for d in r["matched_domains"]} | {_dom(r["matched_domain"])}))


def _suggests(cand: dict, t: dict) -> bool:
    return bool(expected(t) & ({_dom(d) for d in cand.get("domains", [])} | {_dom(cand.get("domain"))}))


def outcome(r: dict, t: dict) -> str:
    if r["action"] == "auto_match":
        return "correct" if matchable(t) and _correct(r, t) else "WRONG"
    if must_not(t):
        return "safe"
    return "review" if r["action"] == "review" else "miss"


def _pct(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b:.0%})" if b else f"{a}/0"


def group_accuracy(rows: list[dict]) -> dict:
    """Pairwise: two rows are 'together' when both auto-matched into the same group_id; truth pairs share expected_group.
    Recall counts only pairs where both rows are matchable (a must-not-auto-match row can't join a group until a person
    approves it)."""
    pred = {r["row_id"]: r["group_id"] for r in rows if r["action"] == "auto_match"}
    truth = {r["row_id"]: r["t"]["expected_group"] for r in rows}
    ok = {r["row_id"] for r in rows if matchable(r["t"])}
    pairs = list(combinations([r["row_id"] for r in rows], 2))
    pred_same = {(a, b) for a, b in pairs if a in pred and b in pred and pred[a] == pred[b]}
    truth_same = {(a, b) for a, b in pairs if truth[a] == truth[b]}
    truth_same_ok = {(a, b) for a, b in truth_same if a in ok and b in ok}
    by_truth = defaultdict(list)
    for r in rows:
        by_truth[r["t"]["expected_group"]].append(r)
    per_group = []
    for g, members in sorted(by_truth.items()):
        if len(members) < 2:
            continue
        m_ok = [r for r in members if matchable(r["t"])]
        placed = [r for r in m_ok if r["action"] == "auto_match"]
        pred_groups = {r["group_id"] for r in placed}
        if len(pred_groups) > 1:
            status = "SPLIT"
        elif len(placed) == len(m_ok):
            status = "merged"
        else:
            status = "partial"
        per_group.append({"group": g, "company": members[0]["t"]["expected_company"], "status": status,
                          "rows": [r["row_id"] for r in members], "matchable_rows": len(m_ok), "grouped_rows": len(placed),
                          "pred_groups": sorted(pred_groups),
                          "truth_spend": sum(float(r["annual_spend_inr"] or 0) for r in members),
                          "grouped_spend": sum(float(r["annual_spend_inr"] or 0) for r in placed)})
    wrong_pairs = sorted(pred_same - truth_same)
    return {"pairs_predicted_together": len(pred_same), "pairs_truly_together": len(truth_same),
            "pairs_truly_together_matchable": len(truth_same_ok),
            "precision": (len(pred_same & truth_same) / len(pred_same)) if pred_same else None,
            "recall_matchable": (len(pred_same & truth_same_ok) / len(truth_same_ok)) if truth_same_ok else None,
            "wrong_merges": wrong_pairs, "groups": per_group}


def evaluate() -> dict:
    out = run()                       # matching happens first, without the truth file
    truth = load_truth()              # only now is the truth read
    rows = []
    for r in out["results"]:
        t = truth[r["row_id"]]
        rows.append({**r, "t": t, "outcome": outcome(r, t)})
    n = len(rows)
    m_rows = [r for r in rows if matchable(r["t"])]
    mn_rows = [r for r in rows if must_not(r["t"])]
    report = {
        "wrong_auto_matches": [r for r in rows if r["outcome"] == "WRONG"],
        "correct_auto_matches": sum(r["outcome"] == "correct" for r in rows), "matchable_rows": len(m_rows),
        "must_not_rows": mn_rows, "must_not_safe": sum(r["outcome"] == "safe" for r in mn_rows),
        "review_rows": sum(r["action"] == "review" for r in rows), "rows": n,
        "matchable_in_review": [r for r in m_rows if r["action"] == "review"],
        "top_suggestion_correct": sum(bool(r["candidates"]) and _suggests(r["candidates"][0], r["t"])
                                      for r in m_rows if r["action"] == "review"),
        "top3_suggestion_correct": sum(any(_suggests(c, r["t"]) for c in r["candidates"][:3])
                                       for r in m_rows if r["action"] == "review"),
        "matchable_cannot_verify": [r for r in m_rows if r["action"] == "cannot_verify"],
        "groups": group_accuracy(rows),
    }
    g = report["groups"]
    mr = len(report["matchable_in_review"])
    correct = [r for r in rows if r["outcome"] == "correct"]
    report["summary"] = {
        "wrong_auto_matches": len(report["wrong_auto_matches"]),
        "correct_auto_matches": f'{report["correct_auto_matches"]}/{report["matchable_rows"]}',
        # how each correct auto-match was proven: the vendor's own domain (approved for payment), web evidence only,
        # or the name only (neither of the last two is approved for payment)
        "correct_domain_proven": sum(r["basis"] in ("domain_proof", "domain_and_web") for r in correct),
        "correct_web_only": sum(r["basis"] == "web_search" for r in correct),
        "correct_name_only": sum(r["basis"] == "name_only" for r in correct),
        "approved_for_payment_wrong": sum(r["payment_approved"] and r["outcome"] == "WRONG" for r in rows),
        "must_not_handled_safely": f'{report["must_not_safe"]}/{len(mn_rows)}',
        "review_rate": f'{report["review_rows"]}/{n}',
        "matchable_review_top_suggestion_correct": f'{report["top_suggestion_correct"]}/{mr}',
        "matchable_review_correct_in_top3": f'{report["top3_suggestion_correct"]}/{mr}',
        "cannot_verify_misses": len(report["matchable_cannot_verify"]),
        "group_pair_precision": None if g["precision"] is None else round(g["precision"], 2),
        "group_pair_recall": None if g["recall_matchable"] is None else round(g["recall_matchable"], 2),
    }
    return report


def _row_line(r: dict) -> str:
    t = r["t"]
    exp = f'{t["expected_company"]} ({t["expected_domain"] or "-"})'
    return f'{r["row_id"]:>3} {r["vendor_name"][:34]:<34} -> expected {exp} [{t["case_type"]}]'


def _print(rep: dict) -> None:
    s = rep["summary"]
    print("=" * 100)
    print("SUMMARY")
    print(f'  wrong auto-matches ............................ {s["wrong_auto_matches"]}')
    print(f'  correct auto-matches / matchable rows ......... {s["correct_auto_matches"]}')
    print(f'      domain-proven (approved for payment) ...... {s["correct_domain_proven"]}')
    print(f'      web-only (not approved for payment) ....... {s["correct_web_only"]}')
    print(f'      name-only (not approved for payment) ...... {s["correct_name_only"]}')
    print(f'  approved for payment, wrong: {s["approved_for_payment_wrong"]}')
    print(f'  must_not_auto_match rows handled safely ....... {s["must_not_handled_safely"]}')
    print(f'  review rate ................................... {s["review_rate"]}')
    print(f'  matchable rows in review: top suggestion right  {s["matchable_review_top_suggestion_correct"]}'
          f'  (right one in top 3: {s["matchable_review_correct_in_top3"]})')
    print(f'  cannot_verify misses on matchable rows ........ {s["cannot_verify_misses"]}')
    print(f'  duplicate groups: pair precision / recall ..... {s["group_pair_precision"]} / {s["group_pair_recall"]}')
    print("=" * 100)
    print(f'WRONG AUTO-MATCHES: {len(rep["wrong_auto_matches"])}')
    for r in rep["wrong_auto_matches"]:
        print(_row_line(r))
        print(f'      matched {r["matched_name"]} ({r["matched_domain"]}) via {r["basis"]}; must_not_auto_match={r["t"]["must_not_auto_match"]}')
    print(f'\nCORRECT AUTO-MATCHES / MATCHABLE ROWS: {_pct(rep["correct_auto_matches"], rep["matchable_rows"])}')
    print(f'\nMUST_NOT_AUTO_MATCH ROWS HANDLED SAFELY: {_pct(rep["must_not_safe"], len(rep["must_not_rows"]))}')
    for r in rep["must_not_rows"]:
        print(f'   {"OK " if r["outcome"] == "safe" else "BAD"} {r["row_id"]:>3} {r["vendor_name"][:34]:<34} {r["action"]:<13} [{r["t"]["case_type"]}]')
    mr = len(rep["matchable_in_review"])
    print(f'\nREVIEW RATE: {_pct(rep["review_rows"], rep["rows"])} of all rows '
          f'({mr} of them matchable); cannot_verify misses on matchable rows: {len(rep["matchable_cannot_verify"])}')
    g = rep["groups"]
    prec = "n/a" if g["precision"] is None else f'{g["precision"]:.0%}'
    rec = "n/a" if g["recall_matchable"] is None else f'{g["recall_matchable"]:.0%}'
    print(f'\nDUPLICATE GROUPS: pairwise precision {prec} ({g["pairs_predicted_together"]} pairs put together, '
          f'{len(g["wrong_merges"])} wrong); recall {rec} of {g["pairs_truly_together_matchable"]} matchable same-company pairs')
    for x in g["groups"]:
        print(f'   {x["status"]:<8} {x["group"]} {x["company"][:24]:<24} grouped {x["grouped_rows"]}/{x["matchable_rows"]} matchable rows '
              f'(of {len(x["rows"])}), spend Rs{x["grouped_spend"]:,.0f} of Rs{x["truth_spend"]:,.0f}')
    print(f'\nMATCHABLE ROWS SENT TO REVIEW: {mr}')
    for r in rep["matchable_in_review"]:
        top = r["candidates"][0] if r["candidates"] else None
        hit = "RIGHT" if top and _suggests(top, r["t"]) else "wrong"
        print(_row_line(r) + (f'   top suggestion: {top["name"]} ({top["domain"]}) [{hit}]' if top else "   no suggestion"))
        for reason in r["reasons"]:
            print(f'      - {reason[:150]}')
        if r.get("web_check"):
            print(f'      (web check: {r["web_check"][:140]})')
    print(f'\nMATCHABLE ROWS MARKED cannot_verify (misses): {len(rep["matchable_cannot_verify"])}')
    for r in rep["matchable_cannot_verify"]:
        print(_row_line(r))
        for reason in r["reasons"]:
            print(f'      - {reason[:150]}')
        if r.get("web_check"):
            print(f'      (web check: {r["web_check"][:140]})')


if __name__ == "__main__":
    rep = evaluate()
    _print(rep)
    (ROOT / "state").mkdir(exist_ok=True)
    (ROOT / "state" / "eval.json").write_text(json.dumps(rep, indent=1, default=str))
