"""Batch run: load the CSV, resolve every row with the shared engine, print decisions, groups and a summary.

    python -m truepayee.run_batch              # full run (web-search rescue on)
    python -m truepayee.run_batch --no-rescue  # lookups only
Writes state/last_run.json. Never reads vendors_truth.csv (that is evaluate.py's job).
"""
import csv
import json
import sys
from pathlib import Path

from truepayee.engine import group, resolve, summary

ROOT = Path(__file__).resolve().parent.parent
INPUT = ROOT / "data" / "vendors_input.csv"


def load_rows(path: Path = INPUT) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def public(r: dict) -> dict:
    return {k: v for k, v in r.items() if not k.startswith("_")}


def run(rescue_on: bool = True) -> dict:
    results = resolve(load_rows(), rescue_on=rescue_on)
    groups = group(results)
    return {"results": [public(r) for r in results], "groups": groups, "summary": summary(results, groups)}


if __name__ == "__main__":
    out = run(rescue_on="--no-rescue" not in sys.argv)
    for r in out["results"]:
        who = f'{r["matched_name"]} [{r["matched_domain"]}]' if r["action"] == "auto_match" else "-"
        flag = "R" if r["rescued"] else " "
        pay = "$" if r["payment_approved"] else " "
        print(f'{r["row_id"]:>2} {r["vendor_name"][:30]:<30} {r["action"]:<13}{flag}{pay} {r["confidence"]:.2f} {who:<34} {r["reasons"][-1][:95]}')
    print("\nGROUPS (matched rows only)")
    for g in out["groups"]:
        print(f'  {g["canonical_name"]:<28} {g["group_id"]:<22} entries={g["entries"]} records_merged={g["records_merged"]} spend=Rs{g["spend_inr"]:,.0f}')
    print("\nSUMMARY", json.dumps(out["summary"]))
    (ROOT / "state").mkdir(exist_ok=True)
    (ROOT / "state" / "last_run.json").write_text(json.dumps(out, indent=1))
