# TruePayee — project brief

Hackathon build (ContextCon Build, Crustdata). All code is written on the day. Read PLAN.md for the full design.

## What it is

TruePayee: know who you actually pay.

**Know-your-payee infrastructure.** One engine that tells any app, person or AI agent which real company a payee is, whether it is approved, and why. Bank name lookups only show the account holder's name; TruePayee answers "which real company is this, and is it one we mean to pay?"

Two ways in, one shared engine:

1. **Batch cleanup** (main build): an AP team uploads a messy vendor list (CSV). Each row is matched to one real Crustdata company, every decision is explained, duplicates are grouped, and uncertain rows go to a person.
2. **Single payee check** (added ~15:30): `verify_payee(name, email_or_website, city)` returns the company, `crustdata_company_id`, reasons and `safe_to_pay: yes | hold`; a `yes` carries no confidence score, only the reasons (a `hold` still includes it). `yes` needs domain proof: the match is confident, the company is on the approved list (approved because the vendor's own domain proved it in a batch, or a person approved it with resolve_review), AND the email or website domain the caller gave is one of that company's domains. A name alone, or a free email address, is `hold`. Anything else is `hold` for a person. This is what an AI agent calls before it pays anyone.

## Stack

* Python 3.11, pandas, rapidfuzz, requests, python-dotenv
* **Interface: an MCP server (official Python MCP SDK) used from Claude. No Streamlit, no web UI.**
* Crustdata REST API (company identify, company enrich, web search)
* One LLM call type only: choose between Crustdata candidates or read web search results, and write short reasons

## MCP tools (thin wrappers over the engine; no matching logic inside them)

1. `clean_vendor_list(csv_text)` → per-row action, matched company, confidence, reasons; duplicate groups; spend roll-up per company; summary counts
2. `verify_payee(name, email_or_website, city)` → company, crustdata_company_id, reasons, `safe_to_pay: yes | hold` (confidence only on a `hold`; `yes` needs the caller's email or website domain to be one of the approved company's domains)
3. `resolve_review(row_id, choice)` → approve a candidate or reject; updates the approved list (saved to a JSON file)

Transport: stdio first (local testing from Claude Code), then streamable HTTP so it can be exposed through a tunnel and added as a custom connector in Claude. Outputs are compact JSON with short reasons. Never return API keys or raw API responses.

## Folder layout

* `data/vendors_input.csv` — the messy input (the only file the matcher reads)
* `data/vendors_truth.csv` — ground truth, read ONLY by the evaluation step
* `cache/` — every API response as JSON, keyed by a hash of the request
* `.env` — API keys (never commit, never print)
* `state/approved.json` — the approved vendor list used by verify_payee

## Rules

1. Every match must point to a `crustdata_company_id` returned by Crustdata. The LLM never creates a match on its own.
2. Every row gets an action (`auto_match`, `review`, `cannot_verify`) and a list of short, plain-English reasons.
3. Cache every API call. Check the cache before calling. Re-runs must cost zero credits.
4. Batch identify and enrich calls: up to 25 values per call, one identifier type per call.
5. Free email domains (gmail, yahoo, outlook, hotmail, rediffmail) never count as a company domain.
6. When unsure, send the row to review. A wrong auto-match is the worst failure.
7. The matcher must never read `vendors_truth.csv`.
8. Never hard-code company names, domains or answers from the test set into the matching logic. The engine must work on vendor lists it has never seen.
9. Keep functions small and commit after each working step.

## Before writing API code

Check Crustdata's docs for the base URL, auth header and API version header. Do not guess them.
