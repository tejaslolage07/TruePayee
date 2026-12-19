# TruePayee: notes from using company identify (ContextCon Build)

Domain lookup worked well for most vendors. Four things I ran into:

## 1. No parent, alias or legal-name link between records

Several records share one primary domain, and nothing marks the main one:

- `zomato.com`: a domain lookup returns only 6162764 "Zomato". Two other records, 19444358 "zomoto" and 14431463 "Zomato Care", came back from a name lookup for "Zomoto" and also have `zomato.com` as their primary domain.
- The misspelt name also ranks the duplicate above the real company: `names: ["Zomoto"]` → "zomoto" (19444358) at 1.0, the real Zomato (6162764) at 0.4.
- `blinkit.com`: a domain lookup returns both 1032602 "Blinkit" and 5713 "grofers" at confidence 1.0.
- A renamed company is split across two domains with no link: Zomato Ltd was renamed Eternal Ltd, but 6162764 "Zomato" (`zomato.com`) and 6775477 "Eternal" (`eternal.com`) are separate records. Blinkit (1032602), owned by Eternal, has no parent link either.

**Questions**

- Why does a domain lookup for `blinkit.com` return two records, but `zomato.com` only one, when three records have `zomato.com` as their primary domain?
- Is there a field that marks the main record, or links old-brand and duplicate pages to it?
- Is there a parent, alias or former-name field that would link Eternal to Zomato, or Blinkit to Eternal?

**What I did:** group by primary domain instead of company ID. That merges duplicates on one domain, but a renamed company with a new domain stays split: approving "Eternal Limited" as `eternal.com` puts its spend under Eternal, apart from Zomato.

## 2. A near-domain match at confidence 1.0

- `domains: ["zohocorp.com"]` → Zhuohao Beijing Technology Co. Ltd (27772284), domain `zohocorp.com.cn`, at 1.0. It appears to be Zoho's China entity.
- With `exact_match: true`, the same lookup returns no match.

**Questions**

- Is `zohocorp.com` missing from Zoho Corporation's domain list? Should a `.com.cn` match score 1.0?
- Is `exact_match` the intended way to rule out near-domain matches? Without it, could a near match be flagged or scored below 1.0?

## 3. Legal entity names can't be looked up

- `names: ["Bundl Technologies"]` (Swiggy's former legal name) → 858599 (`bundl.io`), an unrelated 2–10 person company, at 1.0.
- Swiggy's entity, "Bundl Technologies Private Limited" (6351337), comes second at 0.8. Its website is `swiggy.com`, but it has no primary domain.
- "RAZORPAY SOFTWARE PRIVATE LIMITED" (11225486) is a record with a Jaipur address. Records like it have no primary domain and aren't linked to the brand record.

**Question**

- Is there a registered-name field, or a link from a legal entity to its brand?

**What I did:** web search to resolve legal names. A match that rests on web evidence alone is labelled auto-matched but is not approved for payment until the vendor's own domain proves it or a person approves it.

## 4. Web search sometimes returns `success: true` with zero results, even for well-known names

`POST /web/search/live` with `{"query": ..., "sources": ["web"], "location": "IN"}` returned `success: true`, `results: []`, metadata `{"total_results": 0, "empty_pages": [], "failed_pages": []}`, 0 credits, for these queries in one run:

- "Hindustan Unilever Limited"
- "Swiggy Ltd."
- "ZOHO"
- "Ola Electric Mobility Ltd"
- "Zomoto Pvt Ltd"

All five returned 6–10 results when retried a few minutes later.

**Question**

- Is this a transient backend miss? Could it come back as an error (or a flag in metadata) instead of an empty success?

**What I did:** treat an empty result as "try again", retry up to 3 times, and never cache an empty answer.
