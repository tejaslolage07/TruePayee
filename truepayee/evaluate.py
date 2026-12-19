"""Evaluation: the ONLY code that reads data/vendors_truth.csv. It runs the engine first (from cache), then compares.

Scoring (PLAN section 8):
  matchable row (must_not_auto_match = no, a real company):
      correct auto-match = good, review = acceptable (counts toward the review rate),
      wrong auto-match = failure, cannot_verify = miss
  must_not_auto_match = yes: any auto-match = failure, review or cannot_verify = handled safely
An auto-match is correct when the expected domain is one of the matched record's domains (primary or alias).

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


def must_not(t: dict) -> bool:
    return t["must_not_auto_match"].strip().lower() == "yes"


def matchable(t: dict) -> bool:
    return not must_not(t) and bool(_dom(t["expected_domain"]))


def _correct(r: dict, t: dict) -> bool:
    return _dom(t["expected_domain"]) in {_dom(d) for d in r["matched_domains"]} | {_dom(r["matched_domain"])}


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
        "matchable_cannot_verify": [r for r in m_rows if r["action"] == "cannot_verify"],
        "groups": group_accuracy(rows),
    }
    return report


def _row_line(r: dict) -> str:
    t = r["t"]
    exp = f'{t["expected_company"]} ({t["expected_domain"] or "-"})'
    return f'{r["row_id"]:>3} {r["vendor_name"][:34]:<34} -> expected {exp} [{t["case_type"]}]'


def _print(rep: dict) -> None:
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
        print(_row_line(r))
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
