"""The one shared engine: resolve(rows) -> a decision per row, plus groups and a summary.

Used unchanged by the batch run, verify_payee and the MCP tools. Never reads vendors_truth.csv and knows no company names.

Rules (from the project decisions):
 * Domain proof = the input domain (lowercase, no www.) is in the candidate's `all_domains`. Fuzzy domain hits are ignored.
 * Score = 0.55 * domain proof + 0.35 * name similarity + 0.10 * city match (city is 0 until enrich is wired in).
   Crustdata's confidence_score is logged, never scored.
 * With domain proof: score >= 0.80 -> auto_match. Name and domain disagreeing -> rescue (web search + LLM).
 * Without domain proof the score tops out at 0.45, so the numeric thresholds cannot apply; name-only matches follow
   explicit rules instead (see _name_only_blockers). Name-only auto-matches are never approved for payment.
 * Legal-entity names ("... Pvt Ltd") never auto-match on name alone: rescue first, then review.
 * Only a rescue verdict of "same_company", backed by a cited result, can auto-match through the web.
 * Group key = matched record's normalised primary_domain, else its crustdata_company_id.
"""
import re
from collections import defaultdict

from rapidfuzz import fuzz

from truepayee import crustdata as cd
from truepayee import llm
from truepayee.clean import LEGAL_SUFFIX, NOISE_PREFIX, clean_name, clean_row

W_DOMAIN, W_NAME, W_CITY = 0.55, 0.35, 0.10
AUTO_MIN, REVIEW_MIN = 0.80, 0.45
NAME_ONLY_SIM = 0.92      # cleaned-name similarity needed for a name-only auto-match
CLOSE_SECOND = 0.10       # a competing candidate this close in similarity forces review
CONFLICT_SIM = (AUTO_MIN - W_DOMAIN) / W_NAME   # ~0.71: below this a proven domain can't reach auto_match, so name and domain "disagree" -> rescue
PLAUSIBLE_SIM = 0.60      # below this, no candidate resembles the name at all

# Words that describe a kind of business, not which one. Dropped before comparing names.
GENERIC_WORDS = {"technologies", "technology", "software", "services", "solutions", "systems", "india",
                 "internet", "communications", "enterprises", "ventures"}
LEGAL_WORDS = LEGAL_SUFFIX | {"pvt", "private", "ltd", "limited"}


# ---------------------------------------------------------------- names and domains
def norm_domain(d: str | None) -> str | None:
    d = (d or "").strip().lower().strip(".")
    return re.sub(r"^www\.", "", d) or None


def brand_tokens(name: str) -> list[str]:
    """Lowercase words with legal and generic words removed ('Razorpay Software Pvt Ltd' -> ['razorpay'])."""
    words = re.sub(r"[^\w&\s]", " ", (name or "").lower().replace("&", " and ")).split()
    words = [w for w in words if w not in LEGAL_WORDS]
    return [w for w in words if w not in GENERIC_WORDS] or words


def name_sim(a: str, b: str) -> float:
    """0-1 similarity of brand names. Also tries the text outside and inside brackets of b ('FirstCry.com (BrainBees ...)')."""
    variants = {b, re.sub(r"\(.*?\)", " ", b), *re.findall(r"\((.*?)\)", b)}
    ta = " ".join(brand_tokens(a))
    def one(v: str) -> float:
        tv = " ".join(brand_tokens(v))
        # token_sort handles word order; the no-space ratio handles "Big Basket" vs "bigbasket"
        return max(fuzz.token_sort_ratio(ta, tv), fuzz.ratio(ta.replace(" ", ""), tv.replace(" ", ""))) / 100
    return max((one(v) for v in variants if v.strip()), default=0.0)


CORPORATE_ENDINGS = {"technologies", "technology", "software", "solutions", "services", "systems", "communications",
                     "enterprises", "ventures"}


def looks_legal(raw_name: str) -> bool:
    """A legal-entity style name: has Pvt/Ltd/LLP etc., or ends in a corporate word (Technologies, Solutions ...),
    which in books is usually the registered name rather than the brand people know."""
    words = re.findall(r"\w+", raw_name.lower())
    return any(w in {"pvt", "private", "ltd", "limited", "llp", "llc", "inc", "plc", "opc"} for w in words) \
        or (len(words) > 1 and words[-1] in CORPORATE_ENDINGS)


def is_short(name: str) -> bool:
    t = brand_tokens(name)
    return len(t) == 0 or (len(t) == 1 and len(t[0]) < 5)


# ---------------------------------------------------------------- candidates
def _cand(match: dict) -> dict:
    cdata, b = match["company_data"], match["company_data"].get("basic_info") or {}
    doms = {norm_domain(d) for d in (b.get("all_domains") or [])} | {norm_domain(b.get("primary_domain"))}
    return {"id": cdata["crustdata_company_id"], "name": b.get("name") or "", "domain": norm_domain(b.get("primary_domain")),
            "all_domains": doms - {None}, "crustdata_confidence": match.get("confidence_score")}


def lookup_domain(domain: str) -> list[dict]:
    """Crustdata records that own this exact domain (re-verifies a domain a person typed). Empty when none do."""
    d = norm_domain(domain)
    if not d:
        return []
    recs = [c for c in map(_cand, cd.identify_domains([d]).get(d, [])) if d in c["all_domains"]]
    return [{**c, "domains": sorted(c["all_domains"])} for c in recs]


def brand_record(recs: list[dict], domain: str, vendor_name: str = "") -> dict:
    """Of several Crustdata records that own a domain, the one most likely to be the brand behind it. In order: the domain
    is its main domain; its name looks like the domain (blinkit.com -> the record named like "blinkit", not an old brand
    name or a duplicate page); its name is closest to the vendor's; the oldest id."""
    d = norm_domain(domain) or ""
    label = d.split(".")[0]
    return max(recs, key=lambda r: (r["domain"] == d, name_sim(label, r["name"]) if label else 0.0,
                                    name_sim(vendor_name, r["name"]) if vendor_name else 0.0, -int(r["id"])))


def _group_key(c: dict) -> str:
    return c["domain"] or f"id:{c['id']}"


def _dedupe(cands: list[dict]) -> list[dict]:
    seen, out = set(), []
    for c in cands:
        if c["id"] not in seen:
            seen.add(c["id"])
            out.append(c)
    return out


def _view(c: dict) -> dict:
    return {"id": c["id"], "name": c["name"], "domain": c["domain"], "domains": sorted(c["all_domains"]),
            "score": round(c.get("score", 0), 2)}


# ---------------------------------------------------------------- rescue (web search + LLM, then re-verified in Crustdata)
def _has_words(text: str, words: list[str]) -> bool:
    return all(re.search(rf"\b{re.escape(w)}\b", text) for w in words)


def _evidence_problem(row: dict, rec: dict, domain: str, ev: dict | None) -> str | None:
    """Why the cited result can't back 'same company' (None = it can). The result must be about the vendor AND the company,
    and if the company's name is already inside the vendor's name it must also show the company's own domain, since a
    page that merely repeats the vendor's name proves nothing about which website is theirs."""
    if not ev:
        return "no result cited"
    text = f'{ev["title"]} {ev["url"]} {ev["snippet"]}'.lower()
    prose = f'{ev["title"]} {ev["snippet"]}'.lower()       # without the URL, which always contains its own host
    vendor, company = brand_tokens(row["name_clean"]), brand_tokens(rec["name"])
    seen_vendor = sum(bool(re.search(rf"\b{re.escape(w)}\b", text)) for w in vendor)
    if vendor and seen_vendor < max(1, round(0.6 * len(vendor))):
        return "cited result does not mention the vendor name"
    if domain.split(".")[0] not in prose and not _has_words(prose, company):
        return "cited result does not mention the company by name (it may just be a site that hosts the page)"
    if set(vendor) & set(company) and domain not in text:
        return "cited result only repeats the vendor name; it does not show the company's own website"
    return None


NO_RESULTS = "no web results"


def _web_line(v: dict) -> str:
    """Plain-English line for a web check that did not confirm the match (the technical detail goes to `web_check`)."""
    if v["reason"] == NO_RESULTS:
        return "Nothing found online to confirm it"
    if v["relationship"] == "brand_or_product":
        return f'Web search shows it is a product or brand of another company, but the vendor\'s own domain doesn\'t prove the payee: {v["reason"]}'
    if v["relationship"] == "parent_or_subsidiary":
        return f'Web search shows a related company (parent, subsidiary or brand), not the same one: {v["reason"]}'
    if v["relationship"] == "unrelated":
        return f'Web search points to a different company: {v["reason"]}'
    return "Found possible matches online, but none were strong enough to confirm."


# The verdict must not contradict its own reason. Parent/subsidiary wording wins (safer); product wording turns
# "same company" into "brand or product".
PARENT_WORDS = re.compile(r"\b(parent|subsidiary|subsidiaries|division|owned by|owns|holding|part of|arm of|group company)\b")
PRODUCT_WORDS = re.compile(r"\b(product of|service of|offered by|brand of|app of|business of|operated by)\b")


def rescue(row: dict, known: dict | None, hints: list[dict]) -> dict:
    """Returns {relationship, record, evidence, reason}. `record` is a Crustdata candidate whose domain was proven, or None."""
    query = NOISE_PREFIX.sub("", row["vendor_name"]).strip()
    results = cd.web_search(query)
    row["rescued"] = True
    fail = lambda why: {"relationship": "unknown", "record": None, "evidence": None, "reason": why}
    if not results:
        return fail(NO_RESULTS)
    v = llm.classify_vendor(row["vendor_name"], row["city_norm"], known["domain"] if known else None,
                            known["name"] if known else None, hints, results)
    idx = v.get("result_index")
    evidence = results[idx - 1] if isinstance(idx, int) and 1 <= idx <= len(results) else None
    out = {"relationship": v["relationship"], "record": None, "evidence": evidence, "reason": v.get("reason", "")}
    why = out["reason"].lower()
    if out["relationship"] in ("same_company", "brand_or_product") and PARENT_WORDS.search(why):
        out["relationship"] = "parent_or_subsidiary"
    elif out["relationship"] == "same_company" and PRODUCT_WORDS.search(why):
        out["relationship"] = "brand_or_product"
    domain = known["domain"] if known else norm_domain(v.get("domain"))
    if not domain:
        out["relationship"] = "unknown"
        return out
    rec = known
    if rec is None:
        recs = [c for c in map(_cand, cd.identify_domains([domain]).get(domain, [])) if domain in c["all_domains"]]
        if not recs:
            return {**out, "relationship": "unknown", "reason": f"{domain} is not a Crustdata company"}
        rec = max(recs, key=lambda c: name_sim(row["name_clean"], c["name"]))
    out["record"] = rec
    if out["relationship"] in ("same_company", "brand_or_product"):
        problem = _evidence_problem(row, rec, domain, evidence)
        if problem:
            out.update(relationship="unknown", reason=problem)
    return out


# ---------------------------------------------------------------- decisions
def _result(row: dict, action: str, reasons: list[str], rec: dict | None = None, sim: float = 0.0, proof: float = 0.0,
            basis: str = "", domain_proven: bool = False, cands: list[dict] | None = None) -> dict:
    score = W_DOMAIN * proof + W_NAME * sim
    return {
        "row_id": row["row_id"], "vendor_name": row["vendor_name"], "email_or_website": row["email_or_website"],
        "city": row["city"], "annual_spend_inr": row["annual_spend_inr"],
        "action": action, "basis": basis, "reasons": reasons,
        "matched_id": rec["id"] if rec and action == "auto_match" else None,
        "matched_name": rec["name"] if rec and action == "auto_match" else None,
        "matched_domain": rec["domain"] if rec and action == "auto_match" else None,
        "matched_domains": sorted(rec["all_domains"]) if rec and action == "auto_match" else [],
        "hq_city": None, "confidence": round(score, 2) if rec else 0.0,
        "crustdata_confidence": rec["crustdata_confidence"] if rec else None,   # logged, not scored
        "payment_approved": action == "auto_match" and domain_proven,           # "pay only when the domain proves it"
        "rescued": row.get("rescued", False),
        "web_check": row.get("web_check"),                                       # technical detail of the rescue, if it ran
        "candidates": [_view(c) for c in (cands or [])[:3]],
        "group_id": _group_key(rec) if rec and action == "auto_match" else None,
        "_rec": rec, "_sim": sim,
    }


def _from_rescue(row: dict, v: dict, known_proven: bool) -> dict | None:
    """Auto-match on 'same_company', or on 'brand_or_product' only when the vendor's own domain proves the payee; always
    with a cited result and a Crustdata-verified domain. Parent/subsidiary verdicts never auto-match."""
    same_payee = v["relationship"] == "same_company" or (v["relationship"] == "brand_or_product" and known_proven)
    if same_payee and v["record"] and v["evidence"]:
        rec = v["record"]
        sim = name_sim(row["name_clean"], rec["name"])
        why = f'Web search: {v["reason"]} (source: {v["evidence"]["title"][:70]})'
        head = (f'{row["name_clean"]} is the same company as {rec["name"]} ({rec["domain"] or "no domain"})'
                if v["relationship"] == "same_company" else
                f'{row["name_clean"]} is a product or brand of {rec["name"]}, and the email domain proves the payee is {rec["name"]}')
        return _result(row, "auto_match", [head, why], rec, sim, 1.0, "domain_and_web" if known_proven else "web_search",
                       domain_proven=known_proven, cands=[rec])
    return None


def _decide_with_proof(row: dict, proof: list[dict], rescue_on: bool) -> dict:
    for c in proof:
        c["score"] = W_DOMAIN + W_NAME * name_sim(row["name_clean"], c["name"])
    best = max(proof, key=lambda c: c["score"])
    sim = name_sim(row["name_clean"], best["name"])
    reasons = [f'Email domain {row["domain"]} belongs to {best["name"]}']
    if sim < CONFLICT_SIM:
        reasons.append(f'But the vendor name "{row["name_clean"]}" does not resemble "{best["name"]}"')
        if rescue_on:
            v = rescue(row, best, proof)
            row["web_check"] = f'{v["relationship"]}: {v["reason"]}'
            auto = _from_rescue(row, v, known_proven=True)
            if auto:
                auto["reasons"].insert(0, reasons[0])
                return auto
            reasons.append(_web_line(v))
        reasons.append("Name and domain disagree, so a person should confirm")
        return _result(row, "review", reasons, best, sim, 1.0, "domain_proof", cands=sorted(proof, key=lambda c: -c["score"]))
    score = W_DOMAIN + W_NAME * sim
    if score >= AUTO_MIN:
        reasons.append("Name matches" if sim >= 0.95 else f"Name close to \"{best['name']}\" ({sim:.0%})")
        return _result(row, "auto_match", reasons, best, sim, 1.0, "domain_proof", True, sorted(proof, key=lambda c: -c["score"]))
    reasons.append(f'Name only loosely matches "{best["name"]}" ({sim:.0%})')
    return _result(row, "review", reasons, best, sim, 1.0, "domain_proof", cands=sorted(proof, key=lambda c: -c["score"]))


def _name_only_blockers(row: dict, best: dict, pool: list[dict]) -> list[str]:
    out = []
    if best["sim"] < NAME_ONLY_SIM:
        out.append(f'Name similarity {best["sim"]:.0%} is below {NAME_ONLY_SIM:.0%}')
    if not best["domain"]:
        out.append("Closest record has no website, so it can't be verified")
    if is_short(row["name_clean"]):
        out.append("Name is short or generic")
    if looks_legal(row["vendor_name"]):
        out.append("Legal-entity name without a matching domain")
    rivals = [c for c in pool if c["domain"] and _group_key(c) != _group_key(best)
              and c["sim"] >= PLAUSIBLE_SIM and c["sim"] >= best["sim"] - CLOSE_SECOND]
    if rivals:
        out.append("Close second candidate: " + ", ".join(c["name"] for c in rivals[:3]))
    if row["domain"]:
        out.append(f'Email domain {row["domain"]} is not on any company record')
    return out


def _decide_by_name(row: dict, pool: list[dict], rescue_on: bool) -> dict:
    for c in pool:
        c["sim"] = name_sim(row["name_clean"], c["name"])
        c["score"] = W_NAME * c["sim"]
    pool.sort(key=lambda c: (-c["sim"], c["domain"] is None))
    best = pool[0] if pool else None
    plausible = bool(best and best["sim"] >= PLAUSIBLE_SIM)
    reasons = []
    if row["free_mail_ignored"]:
        reasons.append("Free email address ignored (not a company domain)")
    if row["domain"]:
        reasons.append(f'Email domain {row["domain"]} is not on any company record')
    verdict = None
    if rescue_on and (looks_legal(row["vendor_name"]) or not plausible or row["domain"]):
        verdict = rescue(row, None, pool)
        row["web_check"] = f'{verdict["relationship"]}: {verdict["reason"]}'
        auto = _from_rescue(row, verdict, known_proven=False)
        if auto:
            return auto
    nothing_online = verdict is not None and verdict["reason"] == NO_RESULTS
    if not plausible:
        if nothing_online:
            reasons.append("No company record or web presence found")
        else:
            if verdict:
                reasons.append(_web_line(verdict))
            reasons.append("No company record closely matches this name")
        return _result(row, "cannot_verify", reasons, None, cands=pool)
    if verdict:
        reasons.append(_web_line(verdict))
    blockers = _name_only_blockers(row, best, pool)
    if not blockers:
        reasons.append(f'Name matches "{best["name"]}" ({best["sim"]:.0%}) but no domain proves it; needs a person\'s approval to pay')
        return _result(row, "auto_match", reasons, best, best["sim"], 0.0, "name_only", False, pool)
    if verdict and not best["domain"]:   # rescue failed and the closest record has no website: a person can still check it
        reasons.append(f'Closest company record ("{best["name"]}") has no website, so a person should confirm it')
        return _result(row, "review", reasons, best, best["sim"], 0.0, "name_only", cands=pool)
    reasons += blockers
    return _result(row, "review", reasons, best, best["sim"], 0.0, "name_only", cands=pool)


# ---------------------------------------------------------------- batch
def resolve(raw_rows: list[dict], rescue_on: bool = True) -> list[dict]:
    rows = [clean_row(r) for r in raw_rows]
    hits = cd.identify_domains([r["domain"] for r in rows if r["domain"]], exact_match=True)
    for r in rows:
        r["_proof"] = [c for c in map(_cand, hits.get(r["domain"], [])) if r["domain"] and norm_domain(r["domain"]) in c["all_domains"]]
    todo = [r for r in rows if not r["_proof"]]
    queries = {}
    for r in todo:
        queries[r["name_clean"]] = None
        brand = " ".join(brand_tokens(r["name_clean"]))     # link legal-entity records to the brand record
        if brand and brand != r["name_clean"].lower():
            queries[brand] = None
    by_name = cd.identify_names(list(queries))
    seen: dict[str, dict] = defaultdict(dict)        # domain -> {record id: record}, every record Crustdata returned
    for matches in [*hits.values(), *by_name.values()]:
        for c in map(_cand, matches):
            if c["domain"]:
                seen[c["domain"]][c["id"]] = c
    results = []
    for r in rows:
        if r["_proof"]:
            results.append(_decide_with_proof(r, r["_proof"], rescue_on))
        else:
            pool = [c for q in (r["name_clean"], " ".join(brand_tokens(r["name_clean"]))) for c in map(_cand, by_name.get(q, []))]
            results.append(_decide_by_name(r, _dedupe(pool), rescue_on))
    for res in results:
        if res["_rec"] and res["_rec"]["domain"]:
            seen[res["_rec"]["domain"]][res["_rec"]["id"]] = res["_rec"]
        res["_seen"] = seen
    return results


# ---------------------------------------------------------------- groups, spend roll-up and summary
def public(r: dict) -> dict:
    """A result without the engine's internal fields (the form that is saved and returned)."""
    return {k: v for k, v in r.items() if not k.startswith("_")}


def seen_records(results: list[dict]) -> dict[str, list[dict]]:
    """Every Crustdata record the run saw, by domain, in a JSON-friendly form (saved with a batch for regrouping)."""
    seen = results[0]["_seen"] if results and "_seen" in results[0] else {}
    return {d: [{"id": c["id"], "name": c["name"], "domain": c["domain"]} for c in recs.values()] for d, recs in seen.items()}


SPEND_BUCKETS = ("approved", "matched", "pending")


def spend_status(r: dict) -> str | None:
    """Where a row's spend counts in the roll-up.
    approved: approved for payment (the vendor's own domain proved it, or a person approved it).
    matched:  auto-matched on the name or web evidence, but not yet approved for payment.
    pending:  in review, counted under its top suggestion.
    None:     rejected, or nothing to count it under."""
    if r.get("review_status") == "rejected":
        return None
    if r.get("matched_id") is not None and r.get("payment_approved"):
        return "approved"
    if r.get("matched_id") is not None and r["action"] == "auto_match":
        return "matched"
    if r["action"] == "review" and not r.get("review_status") and r.get("candidates"):
        return "pending"
    return None


def inr(x: float) -> str:
    if x >= 1e7:
        return f"\u20b9{x / 1e7:.1f}Cr"
    if x >= 1e5:
        return f"\u20b9{x / 1e5:.1f}L"
    return f"\u20b9{x:,.0f}"


def _rollup_line(name: str, spend: dict[str, float], n: int) -> str:
    return (f'{name}: {inr(spend["approved"])} approved for payment, {inr(spend["matched"])} matched but not yet approved, '
            f'{inr(spend["pending"])} pending review ({n} entr{"ies" if n != 1 else "y"})')


def group(results: list[dict], seen: dict[str, list[dict]] | None = None) -> list[dict]:
    """Spend roll-up per real company, keyed by domain (else company id), in three numbers: approved for payment,
    matched but not yet approved, and pending review (see spend_status).
    `records_merged` counts every Crustdata record seen with the group's domain. Works on saved (public) rows too."""
    seen = seen if seen is not None else seen_records(results)
    groups = defaultdict(lambda: {**{b: [] for b in SPEND_BUCKETS}, "records": {}})
    for r in results:
        bucket = spend_status(r)
        if bucket is None:
            continue
        if bucket == "pending":
            c = r["candidates"][0]
            rec = {"id": c["id"], "name": c["name"], "domain": c["domain"]}
        else:
            rec = {"id": r["matched_id"], "name": r["matched_name"], "domain": r["matched_domain"]}
        g = groups[rec["domain"] or f'id:{rec["id"]}']
        g[bucket].append(r)
        g["records"][rec["id"]] = rec
    out = []
    for key, g in groups.items():
        records = dict(g["records"])
        domain = next(iter(records.values()))["domain"]
        for c in seen.get(domain or "", []):
            records.setdefault(c["id"], c)
        label = (domain or "").split(".")[0]
        matched_ids = {r["matched_id"] for r in g["approved"] + g["matched"]}
        # canonical = a record a matched row points at, then one a review row points at, then the one that looks most
        # like the brand behind the domain, then the oldest id
        canon = max(records.values(), key=lambda c: (c["domain"] is not None, c["id"] in matched_ids, c["id"] in g["records"],
                                                     name_sim(label, c["name"]) if label else 0, -int(c["id"])))
        spend = {b: sum(float(r["annual_spend_inr"] or 0) for r in g[b]) for b in SPEND_BUCKETS}
        out.append({"group_id": key, "canonical_id": canon["id"], "canonical_name": canon["name"], "domain": domain,
                    "records_merged": len(records), "records": [{"id": c["id"], "name": c["name"]} for c in records.values()],
                    **{f"{b}_rows": [r["row_id"] for r in g[b]] for b in SPEND_BUCKETS},
                    **{f"{b}_spend_inr": spend[b] for b in SPEND_BUCKETS},
                    "total_spend_inr": sum(spend.values()),
                    "rollup": _rollup_line(canon["name"], spend, sum(len(g[b]) for b in SPEND_BUCKETS))})
    return sorted(out, key=lambda g: (-g["approved_spend_inr"], -g["total_spend_inr"]))


def summary(results: list[dict], groups: list[dict]) -> dict:
    counts = defaultdict(int)
    for r in results:
        counts[r["action"]] += 1
    matched = [g for g in groups if g["approved_rows"] or g["matched_rows"]]
    return {"rows": len(results), **counts,
            "real_companies_matched": len(matched),
            "real_companies_with_spend_approved_for_payment": sum(bool(g["approved_rows"]) for g in groups),
            "pending_only_groups": len(groups) - len(matched),
            "rows_needing_rescue": sum(r["rescued"] for r in results),
            "domains_shared_by_multiple_records": sum(g["records_merged"] > 1 and g["domain"] is not None for g in groups),
            "records_merged_away": sum(g["records_merged"] - 1 for g in groups),
            "approved_for_payment": sum(r["payment_approved"] for r in results),
            "pending_review": sum(r["action"] == "review" and not r.get("review_status") for r in results),
            "approved_by_person": sum(r.get("review_status") == "approved" for r in results),
            "rejected_by_person": sum(r.get("review_status") == "rejected" for r in results),
            "rollup": [g["rollup"] for g in groups]}


def _self_check():
    assert norm_domain("WWW.Swiggy.IN.") == "swiggy.in"
    assert brand_tokens("Razorpay Software Pvt Ltd") == ["razorpay"]
    assert brand_tokens("Limited") == ["limited"] or brand_tokens("Limited") == []   # never crash on all-generic names
    assert name_sim("L&T", "L & T") == 1.0
    assert name_sim("Delhivry", "Delhivery") > 0.9
    assert name_sim("Brainbees Solutions", "FirstCry.com (BrainBees Solutions Ltd.)") == 1.0
    assert name_sim("Swiggy", "Swiggy Instamart") < 0.8
    assert looks_legal("Foo Pvt Ltd") and looks_legal("FOO LIMITED") and not looks_legal("Foo Bar")
    assert looks_legal("Foo Bar Technologies") and not looks_legal("Technologies")
    assert name_sim("Big Basket", "bigbasket") == 1.0
    assert inr(1230000) == "\u20b912.3L" and inr(38000) == "\u20b938,000" and inr(25_000_000) == "\u20b92.5Cr"
    rows = [{"row_id": "1", "action": "auto_match", "matched_id": 1, "matched_name": "Acme", "matched_domain": "acme.com",
             "payment_approved": True, "annual_spend_inr": "100000", "candidates": []},
            {"row_id": "2", "action": "review", "matched_id": None, "annual_spend_inr": "50000",
             "candidates": [{"id": 1, "name": "Acme", "domain": "acme.com"}]},
            {"row_id": "3", "action": "auto_match", "matched_id": 1, "matched_name": "Acme", "matched_domain": "acme.com",
             "payment_approved": False, "annual_spend_inr": "20000", "candidates": []}]
    g = group(rows, {"acme.com": [{"id": 9, "name": "Acme Dummy", "domain": "acme.com"}]})
    assert len(g) == 1 and g[0]["canonical_id"] == 1 and g[0]["records_merged"] == 2, g
    assert g[0]["rollup"] == ("Acme: \u20b91.0L approved for payment, \u20b920,000 matched but not yet approved, "
                              "\u20b950,000 pending review (3 entries)"), g[0]["rollup"]
    rows[1].update(review_status="approved", payment_approved=True, matched_id=1, matched_name="Acme", matched_domain="acme.com")
    rows[2].update(review_status="approved", payment_approved=True)
    assert group(rows, {})[0]["rollup"] == ("Acme: \u20b91.7L approved for payment, \u20b90 matched but not yet approved, "
                                            "\u20b90 pending review (3 entries)")
    rows[2].update(review_status="rejected", payment_approved=False, matched_id=None)
    assert group(rows, {})[0]["approved_rows"] == ["1", "2"] and group(rows, {})[0]["matched_rows"] == []
    same_domain = [{"id": 5, "name": "Oldname", "domain": "acme.com"}, {"id": 9, "name": "Acme", "domain": "acme.com"},
                   {"id": 7, "name": "Acme Care", "domain": "acme.com"}, {"id": 8, "name": "acmee", "domain": "acme.com"},
                   {"id": 3, "name": "Acme", "domain": "acme.co.uk"}]
    assert brand_record(same_domain, "acme.com", "Oldname Pvt Ltd")["id"] == 9      # not the old name the vendor used
    assert brand_record(same_domain, "acme.com", "Acmee Ltd")["id"] == 9            # not the misspelt duplicate
    assert is_short("TCS") and is_short("Cred") and not is_short("Nykaa") and not is_short("Sorting Hat")
    print("engine.py self-check OK")


if __name__ == "__main__":
    _self_check()
