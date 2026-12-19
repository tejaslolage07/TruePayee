TruePayee — build plan

ContextCon Build: Bengaluru · Saturday 19 December · Problem statement 09 (Messy data) Build 11:00–17:00 (code freeze) · Demos from 17:15

1. What we're building

A finance team uploads its vendor list (a CSV export of every supplier it pays). The tool matches each row to one real company in Crustdata, explains why, and groups rows that are the same company. When it isn't sure, it sends the row to a person instead of guessing.

Tagline: Know who you actually pay.

One-line pitch: Finance teams can't see who they actually pay. This turns a messy vendor list into real companies, explains every match, and only asks a person when it's unsure.

Positioning: know-your-payee infrastructure. UPI made paying anyone instant, and AI agents are now getting UPI access through NPCI's pilots. Bank name lookups show only the account holder's name. TruePayee is one call before any payment, by a person or an agent: which real company this is, whether it's approved, and why. Batch cleanup for AP teams and a single-payee check for agents share one engine.

User: the accounts payable (AP) team.
Buyer: the finance controller or CFO.
First buyers: companies moving to a new finance system (Tally → SAP/Zoho/NetSuite), audit firms and implementation partners who do this cleanup by hand, and AP/procurement software that could embed it through an API.

Why it matters: the same supplier appears under its brand name, legal name, a typo and an old name. That hides true spend per supplier, causes duplicate payments and lets unverified vendors slip in.

2. Scope

Must have (the demo fails without these)

Look up every row in Crustdata (by domain, then by name)
A decision for each row: auto_match, review or cannot_verify
Reasons for every decision, in plain words
Rows grouped by Crustdata company ID (duplicates found)
An accuracy check against vendors_truth.csv

Should have

Web search to resolve legal names (e.g. Bundl Technologies → Swiggy) when identify finds nothing
Head-office city check using company enrich
A review queue screen with approve/reject and both candidates shown
A spend roll-up per real company ("Swiggy: ₹12.3L across 5 entries")
MCP server with 3 tools (from ~14:30), local first, then as a custom connector in Claude
Single payee check: verify_payee(name, email_or_website, city) → company, reasons, safe_to_pay: yes | hold (confidence only on a hold). yes only for a confident match that's on the approved list AND whose domains include the email or website domain the caller gave; a name alone is hold

Stretch (only if done by 3:30)

Export the cleaned vendor list as CSV
Same engine on a contact list (people instead of companies)
Mention as next step only: GST registration check for local vendors
3. How it works
vendors_input.csv
      │
      ▼

1. Clean      strip "Pvt Ltd/Private Limited/Ltd/LLP", punctuation, case;
   take the domain from the email or website;
   ignore free email domains (gmail, yahoo, outlook, hotmail, rediffmail);
   normalise cities (Bangalore→Bengaluru, Gurgaon→Gurugram, Bombay→Mumbai)
   │
   ▼
2. Identify   Crustdata company identify by DOMAIN (batches of up to 25)
   │       rows still unmatched → identify by NAME (fuzzy, batches of 25)
   ▼
3. Rescue     still nothing, or name looks like a legal entity ("... Pvt Ltd")?
   → Crustdata web search; LLM reads the results and proposes a brand/domain,
   citing the result it used → identify again
   │
   ▼
4. Check      company enrich (fields: locations, headcount) for the top candidates
   → head-office city, size
   │
   ▼
5. Score      combine signals → confidence; detect close second candidates
   │
   ▼
6. Decide     auto_match / review / cannot_verify, with reasons
   │
   ▼
7. Group      same crustdata_company_id = same vendor → spend roll-up
   │
   ▼
8. Evaluate   compare with vendors_truth.csv → metrics panel

Golden rule: every match points to a Crustdata record. The LLM may clean names, choose between Crustdata candidates and write reasons, but it can never create a match by itself.

Cache every API response to cache/ as JSON, keyed by the request. Re-runs then cost no credits, and the demo can't be broken by a slow API.

4. Crustdata calls
   Purpose	Endpoint (from Crustdata's docs/MCP)	Notes
   Match by domain	POST /company/identify with domains	Strongest signal. Up to 25 values per call, one identifier type per call
   Match by name	POST /company/identify with names	Fuzzy by default (typo-tolerant); exact_match option exists. Returns candidates with confidence_score
   Check candidates	POST /company/enrich with crustdata_company_ids, fields: ["locations","headcount"]	HQ city and size. Up to 25 IDs per call
   Legal names	POST /web/search/live	Returns titles, URLs and snippets

Check on the day before writing code:

Base URL, auth header and API version header (from the docs; don't guess)
What basic_info actually contains: if it includes legal or former names, skip step 3 for many rows
Credit cost per call (Crustdata's credit cost table)
Note from my account: identify didn't return HQ location or headcount on my plan; enrich did. The hackathon account may differ
5. Scoring (starting point; tune on the test set at ~2:30)
Signal	Weight
Domain matches the candidate's domain	0.45
Name similarity (rapidfuzz token_set_ratio on cleaned names)	0.25
Crustdata confidence_score	0.15
City matches head-office city	0.15

Rules on top of the score

Close second: if the second-best candidate is within 0.10 → review, and show both
Name and domain disagree (e.g. "Hindustan Unilever" with an @unilever.com email) → review
Short or generic names (one word, under 5 letters, or a common word like "Cred", "Eternal", "Tata") → review unless the domain matches
Free email domain → domain signal ignored, never counts as a match
City mismatch never blocks a match on its own (head offices move), it only lowers the score

Thresholds (as built): with domain proof, auto_match at score ≥ 0.80. Below that, the name and domain disagree, so a web check runs, and only a "same company" verdict (or "product or brand of it") citing a result auto-matches. Without domain proof the score can't reach 0.80, so explicit rules decide:
- A name-only auto-match needs name similarity ≥ 92%, a candidate with a website, a name that isn't short or legal-entity style, and no close second.
- A web-only auto-match needs a "same company" verdict citing a result, with the domain re-verified in Crustdata.
Both are labelled auto_match but aren't approved for payment until the vendor's own domain proves it or a person approves it. cannot_verify only when no record resembles the name; anything else uncertain goes to review.

Reasons format (one short line each, shown in the UI):

"Email domain swiggy.in belongs to Swiggy"
"Bundl Technologies is Swiggy's former legal name (web search: <result title></result>)"
"Name close to 'Delhivery' (typo)"
"Two close candidates: Ola Cabs, Ola Electric"
"No company record and no web presence found"
6. Output per row
row_id, vendor_name, email_or_website, city, annual_spend_inr,
action            auto_match | review | cannot_verify
matched_id        crustdata_company_id (blank unless auto_match or approved)
matched_name, matched_domain, hq_city
confidence        0–1
reasons           list of short strings
candidates        top 3: id, name, domain, hq_city, score
group_id          = matched_id
7. Interface: an MCP server used from Claude (no Streamlit)

Claude is the interface. A finance user uploads the CSV in Claude and asks; an AI agent calls the same tool before paying.

Tool	Does	Returns
clean_vendor_list(csv_text)	Runs the whole pipeline on a vendor list	Per-row action, match, confidence, reasons; duplicate groups; spend roll-up; summary counts
verify_payee(name, email_or_website, city)	Checks one payee	Company, reasons, safe_to_pay: yes / hold (confidence only on a hold; yes needs the caller's email or website domain to be one of the approved company's domains)
resolve_review(batch_id, row_id, choice)	A person settles a review row	Updated row; approved list saved
Local first: stdio, tested from Claude Code (claude mcp add). This is also the demo fallback.
Then remote: streamable HTTP on the laptop, exposed through a tunnel (cloudflared or ngrok) as a public https address on port 443, added in Claude as a custom connector. Keep the address private and stop the tunnel after the demo, because anyone with it can spend the Crustdata credits.
Metrics stay in the evaluation script (terminal), shown during the demo.
8. How we measure it

The matching code never reads vendors_truth.csv. Only the evaluation step does.

Metric	Target	Why it matters
Wrong auto-matches	0	The worst failure: paying the wrong company
Correct auto-matches / matchable rows	as high as possible	How much work it saves
must_not_auto_match rows handled safely	100%	Ambiguous names and local vendors must go to a person
Review rate	report it	Honest about how much a person still does
Duplicate groups merged correctly	report it	The spend roll-up depends on it

How to score a row:

Truth is a real company and must_not_auto_match = no: correct auto-match ✅ · review = acceptable (counts toward review rate) · wrong auto-match ❌ · cannot_verify = miss
must_not_auto_match = yes (ambiguous or local vendor): any auto-match ❌ · review or cannot_verify ✅
9. Timeline
Time	Do	Done when
10:00–11:00	No code. Laptop setup, get API key and credits, read the docs, ask the engineers the questions in section 11, confirm with Yash that pre-made test data and the brief are fine	First identify call works from the terminal
11:00–11:45	Load CSV, clean names and domains, identify by domain, cache	Domain rows matched
11:45–12:45	Identify by name, scoring, decisions, reasons	Full run in the terminal for all 50 rows
12:45–13:15	Evaluation script against truth; lunch	First accuracy numbers
13:15–14:30	Web search rescue, enrich city check, ambiguity rules, tune thresholds	0 wrong auto-matches
14:30–15:15	MCP server with 3 tools over the engine; test locally from Claude Code	Claude Code can clean the CSV and verify a payee
15:15–16:00	Streamable HTTP + tunnel; add as a custom connector in Claude; test CSV upload flow. Not working by 16:00 → demo through Claude Code	Works from Claude
16:00–16:30	Full demo twice; record a backup screen video	Demo under 2 minutes
16:30–16:45	Stop adding features; commit	Clean repo
16:45–17:00	Buffer. Commit everything	Code freeze 17:00

If you fall behind: drop the web search rescue first, then the city check. The review queue and the metrics are the heart of the demo.

10. Demo script (2 minutes)
    (15s) The problem: Open with the name: "This is TruePayee." Then: "Finance teams can't see who they actually pay. The same supplier shows up under its brand, its legal name, a typo and an old name."
    (15s) In Claude, upload vendors_input.csv (50 entries from a finance system) and ask: "Clean this vendor list with TruePayee."
    (30s) Results: open "Bundl Technologies Pvt Ltd" → Swiggy, with its reasons. Show a typo row and the renamed Zomato → Eternal row.
    (20s) Review queue: "Ola" → Ola Cabs or Ola Electric? Then "Hindustan Unilever" with an @unilever.com email: name and domain disagree, so it asks.
    (20s) Summary: "50 entries are really N companies. Swiggy spend is ₹12.3L across five entries. Zero wrong automatic matches on the labelled set."
    (15s) The infrastructure moment: "Now an AI agent wants to pay 'Bundl Technologies', invoice from accounts@swiggy.in." One call → "That's Swiggy, approved, safe to pay." The same name with no email → "hold": a name alone never approves a payment. Then "Shree Ganesh Traders" → "Can't verify, held for a person."
    (15s) Who pays and what's next: AP team uses it, CFO pays, first buyers are companies switching finance systems. Next: GST registration check for small vendors that have no web presence.

Say clearly: "I planned the design and built the test set on Friday. All code was written today, with Claude Code. Libraries: MCP Python SDK, pandas, rapidfuzz."

11. Questions for the Crustdata engineers (10:00–11:00)
    Does identify return legal or former company names anywhere in basic_info?
    What's the best way to match Indian legal entity names ("... Private Limited")?
    Is there a parent/subsidiary field (e.g. Blinkit → Eternal)?
    Rate limits and credit cost for identify, enrich and web search?

These double as product feedback. If something's missing, say so in the demo.

12. Honest answers for Q&A
    "Doesn't this exist?" Enterprise tools like TealBook and GEP already clean vendor data for large companies. TruePayee aims at Indian mid-size companies and at the new agent-payment flows, as one API call.
    "Doesn't the bank already show the name?" UPI, IMPS and now NEFT/RTGS show the account holder's name. That says "Bundl Technologies Pvt Ltd", not "this is Swiggy, an approved vendor, and not a lookalike".
    "What about small vendors with no website?" They go to review, never to an automatic match. Next step: GST registration check.
13. Risks and fallbacks
    Risk	Fallback
    API slow or down during demo	Demo runs from cache/
    Identify can't resolve legal names	Web search rescue; if that's too slow, those rows go to review (still correct behaviour)
    LLM key or rate-limit problems	Rules-only scoring; LLM only writes reasons, so the demo still works
    Tunnel or custom connector fails	Demo through Claude Code with the local server; backup video ready
    A ground-truth row is wrong	Fix the truth file and say so; don't tune the code to a wrong answer
14. Tonight / morning checklist (no code)
    [ ] Copy this folder to your laptop (PLAN.md, CLAUDE.md, data/)
    [ ] Python 3.11+, a virtual environment, and install: mcp pandas rapidfuzz requests python-dotenv plus your LLM SDK; install cloudflared or ngrok
    [ ] Claude Code installed and signed in
    [ ] LLM API key in a .env file (never commit it)
    [ ] 15 minutes checking the truth rows marked "verify" against company websites, not Crustdata (the answers must come from an independent source)
    [ ] Laptop, charger, government ID, phone hotspot
    [ ] Sleep
