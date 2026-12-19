"""The one LLM call type: read web search results about a vendor and say how it relates to a company.

The LLM never creates a match. It proposes a domain and a relationship, citing a numbered result; engine.py then
re-verifies the domain against Crustdata and checks the citation before anything can auto-match.
Responses are cached in cache/ so re-runs cost nothing. Key: OPENAI_API_KEY in .env (never printed).
"""
import hashlib
import json
import os

from dotenv import load_dotenv

from truepayee.crustdata import CACHE_DIR, ROOT

load_dotenv(ROOT / ".env")
MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

RELATIONSHIPS = {"same_company", "brand_or_product", "parent_or_subsidiary", "unrelated", "unknown"}

SYSTEM = """You help an accounts-payable team work out which real company a vendor entry refers to.
You get the vendor name as typed in a finance system, some context, and numbered web search results.
Use ONLY the search results. Reply with a JSON object:
{"domain": website domain of the real company the vendor entry refers to (e.g. "example.com"), or null if the results do not show it,
 "relationship": one of
   "same_company"          - the entry is the same company at that domain: its name, its registered/legal name, its former name or a typo of it
   "brand_or_product"      - the entry is a product, service, app or sub-brand that the company at that domain itself offers
   "parent_or_subsidiary"  - a separate legal entity in the same group: a parent or holding company, a subsidiary, a division,
                             or a company that owns it or is owned by it
   If your own reason says the entry is a parent, owner, holding company, subsidiary or division of the company (or owned by it),
   the relationship must be "parent_or_subsidiary". If it says the entry is a product, service, app or brand of the company,
   the relationship must be "brand_or_product".
   "unrelated"             - a different company
   "unknown"               - the results do not clearly say
 "result_index": the number of the ONE result that best supports your answer, or null. It should be a result that names the vendor entry
   and links it to the company, not merely one that repeats the vendor's own name,
 "reason": one short plain-English sentence}
If "known_domain" is given, set "domain" to it and judge how the vendor entry relates to the company at that domain.
Never guess. If the results do not clearly support an answer, use "unknown"."""


def classify_vendor(vendor_name: str, city: str, known_domain: str | None, known_company: str | None,
                    candidates: list[dict], results: list[dict]) -> dict:
    payload = {"vendor_name": vendor_name, "city": city or None,
               "known_domain": known_domain, "known_company": known_company,
               "crustdata_candidates": [{"name": c["name"], "domain": c["domain"]} for c in candidates[:5]],
               "search_results": [{"n": i + 1, **r} for i, r in enumerate(results)]}
    user = json.dumps(payload, ensure_ascii=False)
    path = CACHE_DIR / ("llm_" + hashlib.sha256((MODEL + SYSTEM + user).encode()).hexdigest()[:32] + ".json")
    if path.exists():
        return json.loads(path.read_text())
    from openai import OpenAI  # imported late so the rest of the engine runs without the SDK or key
    resp = OpenAI().chat.completions.create(
        model=MODEL, temperature=0, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}])
    out = json.loads(resp.choices[0].message.content)
    if out.get("relationship") not in RELATIONSHIPS:
        out["relationship"] = "unknown"
    CACHE_DIR.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    return out
