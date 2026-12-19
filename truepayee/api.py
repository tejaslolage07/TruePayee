"""The three operations behind the MCP tools, plus their state. No matching logic here: everything goes through engine.

    clean_vendor_list(csv_text)                   -> batch_id, per-row decisions, duplicate groups, spend roll-up
    verify_payee(name, email_or_website, city)    -> company, confidence, reasons, safe_to_pay: yes | hold
    resolve_review(batch_id, row_id, choice)      -> a person approves or rejects a row; approved list updated
                                                     (choice: approve | <crustdata_company_id> | domain:<domain> | reject)

State (gitignored): state/batches/<batch_id>.json and state/approved.json.
Payment rule: a company is approved when the vendor's own domain proved it in a batch, or a person approved it.
safe_to_pay is "yes" only when this payee is confidently matched (auto_match) to an approved company.
"""
import csv
import io
import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from truepayee.clean import clean_name, extract_domain
from truepayee.engine import brand_record, group, lookup_domain, public, resolve, seen_records, summary

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("TRUEPAYEE_STATE_DIR") or ROOT / "state")
BATCHES = STATE / "batches"
APPROVED = STATE / "approved.json"
MAX_ROWS = 500
BATCH_ID = re.compile(r"^b-\d{8}-\d{6}-[0-9a-f]{4}$")

COLUMNS = {"vendor_name": ["vendor_name", "vendor", "name", "payee", "payee_name", "supplier", "supplier_name"],
           "email_or_website": ["email_or_website", "email", "website", "domain", "url"],
           "city": ["city", "location"],
           "annual_spend_inr": ["annual_spend_inr", "annual_spend", "spend", "amount"],
           "row_id": ["row_id", "id"]}


# ---------------------------------------------------------------- storage
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    os.replace(tmp, path)


def _load_batch(batch_id: str) -> dict:
    if not BATCH_ID.match(batch_id or ""):
        raise ValueError(f"'{batch_id}' is not a batch id. Use the batch_id returned by clean_vendor_list.")
    path = BATCHES / f"{batch_id}.json"
    if not path.exists():
        raise ValueError(f"No batch {batch_id}. Run clean_vendor_list first.")
    return json.loads(path.read_text())


def load_approved() -> dict:
    return json.loads(APPROVED.read_text()) if APPROVED.exists() else {}


def _approve(rec: dict, how: str, batch_id: str, row_id: str) -> None:
    """Add a company to the approved list, keyed like the groups: its domain, else its Crustdata id."""
    approved = load_approved()
    key = rec["domain"] or f'id:{rec["id"]}'
    approved.setdefault(key, {"crustdata_company_id": rec["id"], "name": rec["name"], "domain": rec["domain"],
                              "approved_by": how, "batch_id": batch_id, "row_id": row_id, "at": _now()})
    _write_json(APPROVED, approved)


# ---------------------------------------------------------------- CSV in, compact JSON out
def parse_csv(csv_text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO((csv_text or "").strip()))
    if not reader.fieldnames:
        raise ValueError("The CSV is empty.")
    headers = {h.strip().lower().replace(" ", "_"): h for h in reader.fieldnames if h}
    pick = {field: next((headers[a] for a in aliases if a in headers), None) for field, aliases in COLUMNS.items()}
    if not pick["vendor_name"]:
        raise ValueError("The CSV needs a vendor name column (vendor_name, vendor, name, payee or supplier).")
    rows = []
    for i, raw in enumerate(reader, start=1):
        get = lambda f: (raw.get(pick[f]) or "").strip() if pick[f] else ""
        if not get("vendor_name"):
            continue
        spend = re.sub(r"[^\d.]", "", get("annual_spend_inr"))
        rows.append({"row_id": get("row_id") or str(i), "vendor_name": get("vendor_name"),
                     "email_or_website": get("email_or_website"), "city": get("city"), "annual_spend_inr": spend})
    if not rows:
        raise ValueError("The CSV has no vendor rows.")
    if len(rows) > MAX_ROWS:
        raise ValueError(f"{len(rows)} rows is too many for one call; send at most {MAX_ROWS}.")
    if len({r["row_id"] for r in rows}) != len(rows):          # duplicate ids: number the rows instead
        for i, r in enumerate(rows, start=1):
            r["row_id"] = str(i)
    return rows


def _compact(r: dict) -> dict:
    out = {"row_id": r["row_id"], "vendor": r["vendor_name"], "action": r["action"]}
    if r.get("review_status"):
        out["review_status"] = r["review_status"]
    out["match"] = ({"name": r["matched_name"], "domain": r["matched_domain"], "crustdata_company_id": r["matched_id"]}
                    if r.get("matched_id") is not None else None)
    out["confidence"] = r["confidence"]
    out["payment_approved"] = r["payment_approved"]
    out["reasons"] = r["reasons"]
    if r["action"] == "review" and not r.get("review_status"):
        out["suggestions"] = [{"crustdata_company_id": c["id"], "name": c["name"], "domain": c["domain"]}
                              for c in r["candidates"][:3]]
    out["spend_inr"] = r["annual_spend_inr"]
    return out


def _overview(batch: dict) -> dict:
    groups = group(batch["results"], batch["seen"])
    s = summary(batch["results"], groups)
    dupes = [{"company": g["canonical_name"], "domain": g["domain"], "approved_rows": g["approved_rows"],
              "matched_rows": g["matched_rows"], "pending_rows": g["pending_rows"],
              "crustdata_records_merged": g["records_merged"]}
             for g in groups if len(g["approved_rows"]) + len(g["matched_rows"]) + len(g["pending_rows"]) > 1]
    return {"summary": {k: v for k, v in s.items() if k != "rollup"}, "spend_rollup": s["rollup"],
            "duplicate_groups": dupes, "groups": groups}


# ---------------------------------------------------------------- the three operations
def clean_vendor_list(csv_text: str) -> dict:
    rows = parse_csv(csv_text)
    results = resolve(rows)
    batch_id = f'b-{datetime.now().strftime("%Y%m%d-%H%M%S")}-{secrets.token_hex(2)}'
    batch = {"batch_id": batch_id, "created_at": _now(), "results": [public(r) for r in results],
             "seen": seen_records(results)}
    _write_json(BATCHES / f"{batch_id}.json", batch)
    for r in batch["results"]:
        if r["payment_approved"]:                       # the vendor's own domain proved it
            _approve({"id": r["matched_id"], "name": r["matched_name"], "domain": r["matched_domain"]},
                     "domain_proof", batch_id, r["row_id"])
    ov = _overview(batch)
    return {"batch_id": batch_id, "summary": ov["summary"], "spend_rollup": ov["spend_rollup"],
            "duplicate_groups": ov["duplicate_groups"], "rows": [_compact(r) for r in batch["results"]],
            "next_step": "Settle review rows with resolve_review(batch_id, row_id, choice): choice is 'approve' "
                         "(top suggestion), a crustdata_company_id from the suggestions, 'domain:<domain>' when the right "
                         "company isn't suggested (checked in Crustdata first), or 'reject'."}


def verify_payee(name: str, email_or_website: str = "", city: str = "") -> dict:
    if not (name or "").strip():
        raise ValueError("Give the payee's name.")
    r = public(resolve([{"row_id": "1", "vendor_name": name.strip(), "email_or_website": (email_or_website or "").strip(),
                         "city": (city or "").strip(), "annual_spend_inr": ""}])[0])
    reasons = list(r["reasons"])
    matched = r["action"] == "auto_match"
    key = (r["matched_domain"] or f'id:{r["matched_id"]}') if matched else None
    entry = load_approved().get(key) if key else None
    given = extract_domain(email_or_website or "")                 # None when blank or a free-mail domain
    company_domains = set(r.get("matched_domains") or []) | ({entry["domain"]} if entry and entry["domain"] else set())
    if matched and entry and given in company_domains:
        safe = "yes"
        how = "its own domain proved it" if entry["approved_by"] == "domain_proof" else "a person approved it"
        reasons.append(f'{r["matched_name"]} is on the approved vendor list ({how}), and {given} is one of its domains')
    elif matched and entry and not given:
        safe = "hold"                                              # a name alone never approves a payment
        reasons.append("name matches an approved company; confirm with the vendor's email or website domain")
    elif matched and entry:
        safe = "hold"
        reasons.append(f"{given} isn't one of {r['matched_name']}'s domains, so it doesn't prove this payee is "
                       f"{r['matched_name']}; confirm with the vendor's email or website domain")
    elif matched:
        safe = "hold"
        reasons.append(f'{r["matched_name"]} is not on the approved vendor list yet; a person should approve it first')
    elif r["action"] == "review":
        safe = "hold"
        reasons.append("Not sure which company this is, so a person should check before paying")
    else:
        safe = "hold"
        reasons.append("Can't verify this payee, so hold the payment for a person")
    out = {"safe_to_pay": safe,
           "company": r["matched_name"], "crustdata_company_id": r["matched_id"], "domain": r["matched_domain"],
           "action": r["action"], "matched_by": r["basis"] or None, "confidence": r["confidence"], "reasons": reasons,
           "suggestions": [{"crustdata_company_id": c["id"], "name": c["name"], "domain": c["domain"]}
                           for c in r["candidates"][:3]] if not matched else []}
    if safe == "yes":
        del out["confidence"]   # a yes rests on the reasons (domain proof or a person's approval), not on a score
    return out


def _approve_row(row: dict, pick: dict, batch_id: str, note: str) -> None:
    row.update(review_status="approved", matched_id=pick["id"], matched_name=pick["name"],
               matched_domain=pick["domain"], matched_domains=pick.get("domains") or [],
               group_id=pick["domain"] or f'id:{pick["id"]}', payment_approved=True)
    row["reasons"].append(f'Approved by a person as {pick["name"]} ({pick["domain"] or "no domain"}){note}')
    _approve(pick, "person", batch_id, str(row["row_id"]))


def resolve_review(batch_id: str, row_id: str, choice: str) -> dict:
    batch = _load_batch(batch_id)
    row = next((r for r in batch["results"] if str(r["row_id"]) == str(row_id)), None)
    if row is None:
        raise ValueError(f"Batch {batch_id} has no row {row_id}.")
    c = str(choice or "").strip().lower()
    if c in {"reject", "rejected", "no"}:
        row.update(review_status="rejected", matched_id=None, matched_name=None, matched_domain=None, matched_domains=[],
                   group_id=None, payment_approved=False)
        row["reasons"].append("Rejected by a person")
    elif c.startswith("domain:"):
        typed = extract_domain(c.split(":", 1)[1])
        if not typed:
            raise ValueError(f"'{choice}' doesn't contain a company domain (free email domains like gmail.com don't count).")
        recs = lookup_domain(typed)
        if not recs:
            raise ValueError(f"{typed} isn't a company domain in Crustdata, so it can't be approved. "
                             "Check the spelling, or pick one of the suggestions.")
        pick = brand_record(recs, typed, clean_name(row["vendor_name"]))
        note = f"; typed domain {typed} re-verified in Crustdata"
        if len(recs) > 1:
            note += f" ({len(recs)} records own it; used the one named like the domain)"
        _approve_row(row, pick, batch_id, note)
    else:
        options = list(row.get("candidates") or [])
        if row["action"] == "auto_match" and row.get("matched_id") is not None:
            options.insert(0, {"id": row["matched_id"], "name": row["matched_name"], "domain": row["matched_domain"],
                               "domains": row.get("matched_domains") or []})
        if not options:
            raise ValueError(f"Row {row_id} has no suggested company. Use 'domain:<the company's domain>' or 'reject'.")
        if c in {"approve", "approved", "yes", "accept"}:
            pick = options[0]
        else:
            pick = next((o for o in options if str(o["id"]) == c), None)
            if pick is None:
                listed = ", ".join(f'{o["id"]} ({o["name"]})' for o in options)
                raise ValueError(f"'{choice}' isn't one of the suggestions for row {row_id}: {listed}. "
                                 "Use 'approve', one of those ids, 'domain:<domain>', or 'reject'.")
        _approve_row(row, pick, batch_id, "")
    batch["updated_at"] = _now()
    _write_json(BATCHES / f"{batch_id}.json", batch)
    ov = _overview(batch)
    line = next((g["rollup"] for g in ov["groups"] if str(row_id) in g["approved_rows"]), None)
    return {"batch_id": batch_id, "row": _compact(row), "company_spend": line,
            "summary": ov["summary"], "spend_rollup": ov["spend_rollup"]}
