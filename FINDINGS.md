
TruePayee: notes from using company identify (ContextCon Build)

Domain lookup worked well for most vendors. Five things I ran into:

1. Several records share one primary domain

zomato.com → 6162764 "Zomato", 19444358 "zomoto", 14431463 "Zomato Care"
blinkit.com → 1032602 "Blinkit", 5713 "grofers". A domain lookup for blinkit.com returns both at confidence 1.0.
Question: is there a field that marks the main record, or links old-brand and duplicate pages to it?
What I did: group by primary domain instead of company ID.

2. A misspelt name ranks a duplicate page above the real company

names: ["Zomoto"] → "zomoto" (19444358) at 1.0, the real Zomato (6162764) at 0.4.

3. A near-domain match at confidence 1.0

domains: ["zohocorp.com"] → Zhuohao (Beijing) Technology (27772284), Zoho's China subsidiary, domain zohocorp.com.cn, at 1.0.
Question: is zohocorp.com missing from Zoho Corporation's domain list? Should a .com.cn match score 1.0?

4. Legal entity names can't be looked up

names: ["Bundl Technologies"] (Swiggy's former legal name) → bundl.io (858599) at 1.0.
Records like "RAZORPAY SOFTWARE PRIVATE LIMITED" (11225486) have no primary domain and aren't linked to the brand record.
Question: is there a registered-name field, or a link from a legal entity to its brand?
What I did: web search to resolve legal names, and no automatic match without domain proof.

5. Web search sometimes returns success: true with zero results, even for well-known names

POST /web/search/live with {"query": ..., "sources": ["web"], "location": "IN"} returned success: true, results: [],
metadata {"total_results": 0, "empty_pages": [], "failed_pages": []}, 0 credits, for 5 of 28 queries in one run:
"Hindustan Unilever Limited", "Swiggy Ltd.", "ZOHO", "Ola Electric Mobility Ltd", "Zomoto Pvt Ltd".
All five returned 6–10 results when retried a few minutes later.
Question: is this a transient backend miss? Could it come back as an error (or a flag in metadata) instead of an empty success?
What I did: treat an empty result as "try again", retry up to 3 times, and never cache an empty answer.
