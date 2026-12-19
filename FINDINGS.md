# TruePayee: notes from using company identify (ContextCon Build)

Domain lookup worked well for most vendors. Four things I ran into:

Each finding shows the requests and responses behind it. Identify calls are `POST https://api.crustdata.com/company/identify` and web searches are `POST https://api.crustdata.com/web/search/live`, both with `Authorization: Bearer <API key>` and `x-api-version: 2025-11-01`. The responses are real (19 Dec 2026), trimmed to the fields that matter: logos, descriptions, social profiles and lower-ranked matches are left out, and each block says which matches it shows.

## 1. No parent, alias or legal-name link between records

Several records share one primary domain, and nothing marks the main one:

- `zomato.com`: a domain lookup returns only 6162764 "Zomato". Two other records, 19444358 "zomoto" and 14431463 "Zomato Care", came back from a name lookup for "Zomoto" and also have `zomato.com` as their primary domain.
- The misspelt name also ranks the duplicate above the real company: `names: ["Zomoto"]` → "zomoto" (19444358) at 1.0, the real Zomato (6162764) at 0.4.
- `blinkit.com`: a domain lookup returns both 1032602 "Blinkit" and 5713 "grofers" at confidence 1.0.
- A renamed company is split across two domains with no link: Zomato Ltd was renamed Eternal Ltd, but 6162764 "Zomato" (`zomato.com`) and 6775477 "Eternal" (`eternal.com`) are separate records. Blinkit (1032602), owned by Eternal, has no parent link either.

**Request and response**

*Domain lookup for zomato.com*

```http
POST /company/identify

{"domains": ["zomato.com"], "exact_match": true}
```

Response (1 match; `x-credits-used: 0.2`):

```json
[
  {
    "matched_on": "zomato.com",
    "match_type": "domain",
    "matches": [
      {"confidence_score": 1.0, "company_data": {"crustdata_company_id": 6162764, "basic_info": {"name": "Zomato", "primary_domain": "zomato.com", "all_domains": ["urbanspoon.com", "zomato.com"], "website": "https://www.zomato.com/", "employee_count_range": "1001-5000"}}}
    ]
  }
]
```

*Name lookup for "Zomoto"*

```http
POST /company/identify

{"names": ["Zomoto"]}
```

Response (matches 1, 2, 4 and 7 of 25 shown; `x-credits-used: 0.2`):

```json
[
  {
    "matched_on": "Zomoto",
    "match_type": "name",
    "matches": [
      {"confidence_score": 1.0, "company_data": {"crustdata_company_id": 19444358, "basic_info": {"name": "zomoto", "primary_domain": "zomato.com", "all_domains": ["zomato.com"], "website": "https://www.zomato.com/", "employee_count_range": "201-500"}}},
      {"confidence_score": 0.8, "company_data": {"crustdata_company_id": 10368576, "basic_info": {"name": "ZOMOTO HOLDINGS LIMITED", "primary_domain": null, "all_domains": [], "website": null, "employee_count_range": null}}},
      {"confidence_score": 0.4, "company_data": {"crustdata_company_id": 6162764, "basic_info": {"name": "Zomato", "primary_domain": "zomato.com", "all_domains": ["urbanspoon.com", "zomato.com"], "website": "https://www.zomato.com/", "employee_count_range": "1001-5000"}}},
      {"confidence_score": 0.4, "company_data": {"crustdata_company_id": 14431463, "basic_info": {"name": "Zomato Care", "primary_domain": "zomato.com", "all_domains": ["zomato.com"], "website": "https://www.zomato.com/mobile", "employee_count_range": "1001-5000"}}}
    ]
  }
]
```

*Domain lookup for blinkit.com*

```http
POST /company/identify

{"domains": ["blinkit.com"], "exact_match": true}
```

Response (2 matches; `x-credits-used: 0.2`):

```json
[
  {
    "matched_on": "blinkit.com",
    "match_type": "domain",
    "matches": [
      {"confidence_score": 1.0, "company_data": {"crustdata_company_id": 1032602, "basic_info": {"name": "Blinkit", "primary_domain": "blinkit.com", "all_domains": ["blinkit.com"], "website": "https://www.blinkit.com", "employee_count_range": "1001-5000"}}},
      {"confidence_score": 1.0, "company_data": {"crustdata_company_id": 5713, "basic_info": {"name": "grofers", "primary_domain": "blinkit.com", "all_domains": ["blinkit.com"], "website": "https://www.blinkit.com", "employee_count_range": "1001-5000"}}}
    ]
  }
]
```

*Domain lookup for eternal.com*

```http
POST /company/identify

{"domains": ["eternal.com"], "exact_match": true}
```

Response (1 match; `x-credits-used: 0.2`):

```json
[
  {
    "matched_on": "eternal.com",
    "match_type": "domain",
    "matches": [
      {"confidence_score": 1.0, "company_data": {"crustdata_company_id": 6775477, "basic_info": {"name": "Eternal", "primary_domain": "eternal.com", "all_domains": ["eternal.com"], "website": "https://www.eternal.com/", "employee_count_range": "10001+"}}}
    ]
  }
]
```

**Questions**

- Why does a domain lookup for `blinkit.com` return two records, but `zomato.com` only one, when three records have `zomato.com` as their primary domain?
- Is there a field that marks the main record, or links old-brand and duplicate pages to it?
- Is there a parent, alias or former-name field that would link Eternal to Zomato, or Blinkit to Eternal?

**What I did:** group by primary domain instead of company ID. That merges duplicates on one domain, but a renamed company with a new domain stays split: approving "Eternal Limited" as `eternal.com` puts its spend under Eternal, apart from Zomato.

## 2. A near-domain match at confidence 1.0

- `domains: ["zohocorp.com"]` → Zhuohao Beijing Technology Co. Ltd (27772284), domain `zohocorp.com.cn`, at 1.0. It appears to be Zoho's China entity.
- With `exact_match: true`, the same lookup returns no match.

**Request and response**

*Domain lookup for zohocorp.com, without exact_match*

```http
POST /company/identify

{"domains": ["zohocorp.com"]}
```

Response (1 match; `x-credits-used: 0.2`):

```json
[
  {
    "matched_on": "zohocorp.com",
    "match_type": "domain",
    "matches": [
      {"confidence_score": 1.0, "company_data": {"crustdata_company_id": 27772284, "basic_info": {"name": "Zhuohao Beijing Technology Co. Ltd", "primary_domain": "zohocorp.com.cn", "all_domains": ["zohocorp.com.cn"], "website": "http://zohocorp.com.cn", "employee_count_range": null}}}
    ]
  }
]
```

*The same lookup with exact_match*

```http
POST /company/identify

{"domains": ["zohocorp.com"], "exact_match": true}
```

Response (no match; `x-credits-used: 0`):

```json
[
  {
    "matched_on": "zohocorp.com",
    "match_type": "domain",
    "matches": []
  }
]
```

*Zoho's own record, for comparison*

```http
POST /company/identify

{"domains": ["zoho.com"], "exact_match": true}
```

Response (1 match; `x-credits-used: 0.2`):

```json
[
  {
    "matched_on": "zoho.com",
    "match_type": "domain",
    "matches": [
      {"confidence_score": 1.0, "company_data": {"crustdata_company_id": 1032449, "basic_info": {"name": "Zoho", "primary_domain": "zoho.com", "all_domains": ["zoho.com", "zoho.com.cn", "zoho.to"], "website": "https://www.zoho.com/", "employee_count_range": "10001+"}}}
    ]
  }
]
```

**Questions**

- Is `zohocorp.com` missing from Zoho Corporation's domain list? Should a `.com.cn` match score 1.0?
- Is `exact_match` the intended way to rule out near-domain matches? Without it, could a near match be flagged or scored below 1.0?

## 3. Legal entity names can't be looked up

- `names: ["Bundl Technologies"]` (Swiggy's former legal name) → 858599 (`bundl.io`), an unrelated 2–10 person company, at 1.0.
- Swiggy's entity, "Bundl Technologies Private Limited" (6351337), comes second at 0.8. Its website is `swiggy.com`, but it has no primary domain.
- "RAZORPAY SOFTWARE PRIVATE LIMITED" (11225486) is a record with a Jaipur address. Records like it have no primary domain and aren't linked to the brand record.

**Request and response**

*Name lookup for "Bundl Technologies"*

```http
POST /company/identify

{"names": ["Bundl Technologies"]}
```

Response (matches 1 and 2 of 25 shown; `x-credits-used: 0.2`):

```json
[
  {
    "matched_on": "Bundl Technologies",
    "match_type": "name",
    "matches": [
      {"confidence_score": 1.0, "company_data": {"crustdata_company_id": 858599, "basic_info": {"name": "Bundl Technologies", "primary_domain": "bundl.io", "all_domains": ["bundl.io"], "website": "http://www.bundl.io", "employee_count_range": "2-10"}}},
      {"confidence_score": 0.8, "company_data": {"crustdata_company_id": 6351337, "basic_info": {"name": "Bundl Technologies Private Limited", "primary_domain": null, "all_domains": [], "website": "http://swiggy.com", "employee_count_range": null}}}
    ]
  }
]
```

*Name lookup for "Razorpay Software"*

```http
POST /company/identify

{"names": ["Razorpay Software"]}
```

Response (matches 1 and 2 of 25 shown; `x-credits-used: 0.2`):

```json
[
  {
    "matched_on": "Razorpay Software",
    "match_type": "name",
    "matches": [
      {"confidence_score": 0.8, "company_data": {"crustdata_company_id": 11225486, "basic_info": {"name": "RAZORPAY SOFTWARE PRIVATE LIMITED", "primary_domain": null, "all_domains": [], "website": null, "employee_count_range": null, "description": "RAZORPAY SOFTWARE PRIVATE LIMITED is a company based out of 35, VISHNUPURI JAGATPURA ROAD, JAIPUR, Rajasthan, India."}}},
      {"confidence_score": 0.6, "company_data": {"crustdata_company_id": 897127, "basic_info": {"name": "Razorpay", "primary_domain": "razorpay.com", "all_domains": ["bitly.com", "razorpay.com"], "website": "https://bit.ly/razorpay_learnmore", "employee_count_range": "1001-5000"}}}
    ]
  }
]
```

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

**Request and response**

*What came back for the five empty queries* (the fields I logged at the time; empty responses weren't saved whole):

```text
Ola Electric Mobility Ltd    success: true  results: 0  metadata: {"empty_pages": [], "failed_pages": [], "total_results": 0}  x-credits-used: 0
ZOHO                         success: true  results: 0  metadata: {"empty_pages": [], "failed_pages": [], "total_results": 0}  x-credits-used: 0
Hindustan Unilever Limited   success: true  results: 0  metadata: {"empty_pages": [], "failed_pages": [], "total_results": 0}  x-credits-used: 0
Swiggy Ltd.                  success: true  results: 0  metadata: {"empty_pages": [], "failed_pages": [], "total_results": 0}  x-credits-used: 0
Zomoto Pvt Ltd               success: true  results: 0  metadata: {"empty_pages": [], "failed_pages": [], "total_results": 0}  x-credits-used: 0
```

*The retry that worked, for "ZOHO"*

```http
POST /web/search/live

{"query": "ZOHO", "sources": ["web"], "location": "IN"}
```

Response (result 1 of 10 shown; `x-credits-used: 1`):

```json
{
  "metadata": {
    "empty_pages": [],
    "failed_pages": [],
    "total_results": 10
  },
  "query": "ZOHO",
  "results": [
    {
      "position": 1,
      "snippet": "Zoho One App brings together everything you need to plan, manage, and act on your work, all from one place. Designed exclusively for Zoho One users,\u00a0...",
      "source": "web",
      "title": "\u200eZoho One ऐप - App Store",
      "url": "https://apps.apple.com/in/app/zoho-one/id6748079751?l=hi&platform=watch"
    }
  ],
  "success": true,
  "timestamp": 1797663313415
}
```

**Question**

- Is this a transient backend miss? Could it come back as an error (or a flag in metadata) instead of an empty success?

**What I did:** treat an empty result as "try again", retry up to 3 times, and never cache an empty answer.
