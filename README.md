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

## Test data corrections

- **Row 10 (Eternal Limited):** `expected_domain` now accepts `eternal.com` as well as `zomato.com`. Zomato Ltd was renamed
  Eternal Ltd, and Eternal Ltd's own website is `eternal.com`. This corrects a fact about the company; it was not changed
  to suit the engine.
