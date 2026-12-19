# TruePayee — know who you actually pay

Know-your-payee infrastructure. One engine tells an AP team, an app or an AI agent which real company a payee is,
whether it's approved, and why. It's built on Crustdata (company identify and web search). See `PLAN.md` for the design
and `FINDINGS.md` for notes on the Crustdata API.

## Run it

```bash
# .env needs CRUSTDATA_API_KEY and OPENAI_API_KEY (never commit it)
.venv/bin/python -m truepayee.run_batch      # match data/vendors_input.csv: decisions, reasons, spend roll-up
.venv/bin/python -m truepayee.evaluate       # score against data/vendors_truth.csv (the only code that reads it)
```

Every API response is cached in `cache/`, so re-runs cost no credits. Warm the cache with `run_batch` before a demo.

## Use it from Claude (MCP server)

Three tools, all on the same engine: `clean_vendor_list(csv_text)`, `verify_payee(name, email_or_website, city)` and
`resolve_review(batch_id, row_id, choice)`. A review `choice` is `approve` (top suggestion), a `crustdata_company_id`
from the suggestions, `domain:<domain>` when the right company isn't suggested (re-verified in Crustdata before
approval), or `reject`.

**Locally, from Claude Code (stdio):**

```bash
claude mcp add truepayee -- "$PWD/.venv/bin/python" "$PWD/truepayee/mcp_server.py"
```

**In Claude, as a custom connector (streamable HTTP through a tunnel):**

```bash
scripts/tunnel.sh        # server on port 8790 + the "truepayee" ngrok endpoint (fixed URL); Ctrl-C stops both
```

The script needs a `truepayee` endpoint in your ngrok config pointing at port 8790. Or run the two parts by hand:

```bash
ngrok http 8000                                   # note the https hostname it gives you
.venv/bin/python -m truepayee.mcp_server --http --port 8000 --public-host <that-hostname>
```

The script (or the server) prints the connector URL, `https://<hostname>/mcp/<secret token>`. Add that URL in Claude under
Settings → Connectors → Add custom connector. The secret path is the only guard: anyone with the URL can spend the
Crustdata credits. Keep it private and stop ngrok after the demo. The token is in `state/mcp_token`; delete that file
to get a new one.

**Payment rule:** a company is approved when the vendor's own email or website domain proved it, or when a person
approved it with `resolve_review`. `verify_payee` says `safe_to_pay: yes` only for a confident match to an approved company when the email or website it
was given is on one of that company's domains; a name alone is always `hold`.

## Test data corrections

- **Row 10 (Eternal Limited):** `expected_domain` now accepts `eternal.com` as well as `zomato.com`. Zomato Ltd was renamed
  Eternal Ltd, and Eternal Ltd's own website is `eternal.com`. This corrects a fact about the company; it was not changed
  to suit the engine.
