"""Crustdata client with an on-disk cache.

Base URL, auth and version header are from docs.crustdata.com (company identify reference):
  POST https://api.crustdata.com/company/identify
  Authorization: Bearer <key>, x-api-version: 2025-11-01
Identify: one identifier type per request, up to 25 values, returns a top-level array
(one entry per input identifier; `matches` is empty when nothing matches).

Every response is cached under cache/ keyed by a hash of endpoint + body, so re-runs cost no credits.
The API key comes from CRUSTDATA_API_KEY in .env and is never printed or logged.
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
BASE_URL = "https://api.crustdata.com"
API_VERSION = "2025-11-01"
BATCH = 25

load_dotenv(ROOT / ".env")


def _key() -> str:
    key = os.environ.get("CRUSTDATA_API_KEY", "").strip()
    if not key:
        sys.exit("CRUSTDATA_API_KEY is missing. Add it to .env (one line: CRUSTDATA_API_KEY=...).")
    return key


def _cache_path(endpoint: str, body: dict) -> Path:
    blob = json.dumps({"e": endpoint, "b": body}, sort_keys=True)
    return CACHE_DIR / (hashlib.sha256(blob.encode()).hexdigest()[:32] + ".json")


def cached_post(endpoint: str, body: dict, retries: int = 4):
    """POST once per distinct request. Only successful (200) responses are cached."""
    path = _cache_path(endpoint, body)
    if path.exists():
        return json.loads(path.read_text())["response"]
    headers = {
        "Authorization": f"Bearer {_key()}",
        "x-api-version": API_VERSION,
        "Content-Type": "application/json",
    }
    for attempt in range(retries):
        resp = requests.post(BASE_URL + endpoint, headers=headers, json=body, timeout=60)
        if resp.status_code == 200:
            CACHE_DIR.mkdir(exist_ok=True)
            path.write_text(json.dumps({
                "endpoint": endpoint, "body": body, "response": resp.json(),
                "credits_used": resp.headers.get("x-credits-used"),
            }, indent=1))
            return resp.json()
        if resp.status_code in (429, 500, 502, 503) and attempt < retries - 1:
            time.sleep(2 ** attempt * 2)  # rate limit is 5-30 requests/min
            continue
        raise RuntimeError(f"Crustdata {endpoint} -> HTTP {resp.status_code}: {resp.text[:300]}")


def _identify(kind: str, values: list[str], exact_match: bool = False) -> dict:
    """Identify in chunks of 25. Returns {input value: list of matches} (empty list = no match)."""
    values = list(dict.fromkeys(v for v in values if v))  # de-duplicate, keep order
    out: dict[str, list] = {}
    for i in range(0, len(values), BATCH):
        chunk = values[i:i + BATCH]
        body = {kind: chunk}
        if exact_match:
            body["exact_match"] = True
        for entry in cached_post("/company/identify", body):
            out[entry["matched_on"]] = entry.get("matches") or []
    return out


def identify_domains(domains: list[str], exact_match: bool = True) -> dict:
    """Exact by default: fuzzy domain hits are unreliable (a 'zohocorp.com' lookup returned a Chinese company)."""
    return _identify("domains", domains, exact_match)


def identify_names(names: list[str], exact_match: bool = False) -> dict:
    return _identify("names", names, exact_match)


def web_search(query: str, location: str = "IN", limit: int = 8, tries: int = 3) -> list[dict]:
    """Web results as [{title, url, snippet}]. 1 credit per started 10 results; no results is free.
    An empty answer is often a transient miss (success=true, 0 results for well-known names), so it is retried
    and never cached."""
    body = {"query": query, "sources": ["web"], "location": location}
    for attempt in range(tries):
        resp = cached_post("/web/search/live", body)
        rows = (resp.get("results") or []) if isinstance(resp, dict) else []
        if rows:
            return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("snippet", "")} for r in rows[:limit]]
        _cache_path("/web/search/live", body).unlink(missing_ok=True)
        time.sleep(2 * (attempt + 1))
    return []


if __name__ == "__main__":
    # Smoke test: python -m truepayee.crustdata swiggy.com  -> raw response, as returned
    domain = sys.argv[1] if len(sys.argv) > 1 else "swiggy.com"
    print(json.dumps(cached_post("/company/identify", {"domains": [domain]}), indent=2))
