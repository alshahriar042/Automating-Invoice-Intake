# Invoice Intake Automation

Reads supplier invoices (PDF, JPG, PNG, Japanese), checks them, and registers them in the accounting system through its API. Anything uncertain goes to a person for review first.

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env     # optional: add GEMINI_API_KEY for live extraction
python run.py
```

Open http://127.0.0.1:8000. `python run.py` also starts the supplied mock accounting API (`accounting_api.py`, unchanged) on port 8080 if it isn't already running.

Needs Python 3.11 or newer. Settings are in `.env.example`.

## How it works

1. **Extract:** Gemini reads scans and PDFs into a fixed JSON format. Japanese era dates (令和8年) are converted by code.
2. **Check:** a separate checker, with no AI in it, tests that lines add up, that tax per tax code (rounded down) matches the API's rule, that the supplier is in the partner master, and that the invoice isn't a duplicate.
3. **Route:** clean invoices register automatically. Problems go to the review page. Duplicates and unknown suppliers are blocked.
4. **Register:** the app sends recomputed totals to the API and stores the returned ID. Every step is written to a log table.

The model's confidence score only decides who looks at an invoice. It never overrides a failed check. In my live run it said 0.99 or higher on everything, including an invoice with a ¥1 error, so don't rely on it.

## The 12 sample invoices

```bash
python scripts/process_samples.py
```

This writes `output/report.json` and `output/sample_processing_report.md`.

- By default it uses the saved extractions in `data/extracted/`, so it runs offline and for free. Each one is tied to its file by a SHA-256 hash.
- The script plays the reviewer and approves every invoice that needs review. In the app, a person has to click Approve.
- Result: 10 registered, 1 duplicate blocked (invoice_07), 1 unknown supplier blocked (invoice_10). Invoice_09 is registered at ¥147,496, because the printed ¥147,497 is ¥1 off.
- A live Gemini run over all 12 (cache off) matched the saved extractions on 300 of 300 compared fields.

## Tests

```bash
python -m pytest tests/
```

86 tests. The accounting API tests start the real `accounting_api.py`. If something is already running on port 8080 they skip, so stop it first.

## Good to know

- There is no login, and the app listens on 127.0.0.1 only. Any use beyond localhost needs authentication first. The forms also have no CSRF protection.
- A registered invoice can't be edited locally, so it can't drift from the accounting system.
- To start over, run `python scripts/clear_data.py` (it backs up the database first) and delete the records in the mock API with `DELETE /invoices`.
- If the app says the accounting API is unavailable, check `curl http://localhost:8080/health`.
