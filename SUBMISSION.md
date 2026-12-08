# Submission

- Name: Al Shahriar
- Submission date (YYYY-MM-DD): 2026-12-08
- Hours actually spent: 8
- Repository / how to run it: `invoice-intake-automation`. Run `pip install -r requirements.txt` and then `python run.py`. It starts the mock accounting API if it isn't already running, and the app opens at http://127.0.0.1:8000. Tests are `python -m pytest tests/` (86). The demo video is attached.

## 1. Understanding the request

**The problem the client described.** Accounting staff type every supplier invoice into the accounting system by hand. It's slow, month-end turns into overtime, and last month a typo almost caused the same invoice to be paid twice. The CEO's ask is "can AI read these invoices and enter them for us?", and he wants to see something working first.

**The problem I set out to solve.** I read the email as a worry about money going out wrong, and the typing is only the cause of that worry. The near-double-payment is the real clue. A typo is usually easy to catch, because the totals stop adding up. An AI that misreads one digit is harder to catch, because it hands back a tidy invoice that looks right and isn't. If I only made entry faster, I could make the double-payment risk worse.

So I decided the goal is this: people stop typing, and they only look at invoices that need a second look, with the reason shown. Everything else goes in on its own.

**What I decided to build.**
- Read the invoices, whether PDF, scan or handwritten, into structured data.
- Check the result with plain code that doesn't use AI, using the same rules the accounting API uses.
- Register clean invoices automatically, and stop duplicates and unknown suppliers.
- Send anything doubtful to a review page where a person can fix it and approve it.

**What I decided not to do.** I didn't try to automate everything. I didn't let the AI add suppliers, trust handwriting, or approve its own doubtful results. The line between machine and person sits where a wrong answer would cost money.

**What I couldn't know.** The client said nothing about how many invoices there are, who approves, or whether orders have to be matched. I wrote those down as questions with assumptions in section 2.

## 2. What you would have asked the client

| Question | What I assumed | Why |
|---|---|---|
| A supplier isn't in the partner master (invoice_10). Is it a new supplier or something we shouldn't pay? | Block it and ask a person. Never add a supplier from an invoice. | Adding a payee from an unchecked document is how invoice fraud works. |
| The printed total differs from the recomputed one (invoice_09, off by ¥1). Which is right? | Register the recomputed amount, after a person approves, and show the difference. | The API rejects the printed total anyway, and quietly changing a supplier's number isn't OK either. |
| The same invoice comes twice, once as PDF and once as a scan. Stop it or just report it? | Stop it. | The CEO's own story is a double payment. |
| Handwriting on invoice_08 looks like a bank account change. Should it ever change our data? | No. Show it to a person, never merge it. | Handwriting is the least reliable text on the page and easy to fake. |
| How many invoices a month? | About 1,000. | A simple review list is enough at that size. |
| Who can approve, and do you need an audit trail? | One reviewer. Every step goes in a log table. | There has to be a clear approval point. |
| Do invoices have to match purchase orders first? | Out of scope. Registering isn't approving payment. | I had no PO data. |

## 3. Scoping decisions

**What you built**

- Upload a PDF or image, extract it, match the supplier, validate, then register. Every step is logged.
- A review page with the document preview, editable fields, the reason it was stopped, and approve/register buttons.
- A duplicate check, a background queue, and a page (`/accounting`) that shows what the accounting API really holds.
- 86 tests, and a script that runs all 12 samples.

**What you left out, and why**

- Purchase-order matching. There's no data for it. It's first on my list for more time.
- User login. It's one reviewer on localhost. The README says login is needed before it goes anywhere else.
- Adding new suppliers automatically. I left it out on purpose (see section 2).
- Credit notes and foreign currency. The API only takes JPY and none of the samples need it.

## 4. Design and technology choices

The flow is: upload, extract, match supplier, validate, then one of register, review or blocked.

I used Python, FastAPI and SQLite with a plain server-rendered page. I didn't use React, Redis or microservices because at around 1,000 invoices a month they'd only add things to break.

Gemini (`gemini-3.5-flash-lite`) reads the documents. I picked it for its Japanese and its free tier. The model returns text as printed, and my code does the rest: it converts era dates like 令和8年 to 2026 and recomputes the totals.

The checking code never calls a model. It checks that each line adds up, that the lines add up to the subtotal, and that the tax per tax code (rounded down) matches, which is the same rule the API uses. The model's confidence score only decides who looks at an invoice. It can't override a failed check.

For the 12 samples I keep earlier extractions in `data/extracted/` so the batch runs offline and free. Each one is tied to its file by a hash, so a different file with the same name can't pick it up. Anything without a saved copy goes to Gemini.

## 5. How you used AI, and how you checked it

**What you delegated to AI**

Gemini reads the scans into a fixed JSON format. I also used Claude to help build the app. I checked its design and the numbers against the source files and what the API actually does.

**How you verified the output**

There are three automatic checks: the lines add up, the tax and total match the API's rules, and the supplier exists and isn't already registered.

On 2026-12-06 I ran all 12 invoices through Gemini live with the saved copies turned off. All 300 fields I compared matched the saved extractions. I also looked at invoice_12 and invoice_09 myself next to the page images, and both were correct. One caveat: the saved extractions come from an earlier run that a person checked, so this shows the two runs agree, not that either is perfect. It was also a single run.

The model's confidence turned out to be useless. It said 0.99 or 1.0 on everything, including invoice_09, which has the ¥1 error. So I rely on the checks and the handwriting flags instead.

**A case where the AI got it wrong**

Invoice_12 has a discount printed as "△ 30,000", where △ means minus. An earlier model read it as +30,000. It looked clean and confident. The check caught it, because the lines added up to 600,000 and the printed subtotal was 540,000. The model I use now reads it correctly.

## 6. Integrating with the accounting system

The API recalculates totals itself, so I send my recomputed totals. It rejects unknown suppliers and tax codes, so I fetch both lists from the API first. It also returns an error for duplicates, but I check for those before sending so the user sees a clear reason. After a timeout the app asks the API whether the invoice already exists before it tries again.

One thing to know about the batch script: it acts as the reviewer and approves every invoice that needs review (04, 08, 09, 11). In the app, a person has to click Approve. Invoice_08's bank account note still needs a real person to decide.

| Invoice | Result | What happened |
|---|---|---|
| 01 Yamada, ¥334,400 | Registered | Text PDF. |
| 02 Osaka Kikai, ¥1,560,988 | Registered | Two pages, 26 lines. |
| 03 Tokyo Foods, ¥125,357 | Registered | Mixed 8% and 10% tax. |
| 04 Sato, ¥240,900 | Registered after review | Handwriting flagged, not merged. |
| 05 Mirai IT, ¥436,700 | Registered | Lump-sum lines sent without quantity or price. |
| 06 Yamada, ¥102,300 | Registered | Supplier matched by registration number. |
| 07 Yamada, ¥334,400 | Blocked, duplicate | Scan of invoice_01. Stopped before any API call. |
| 08 Tokyo Foods, ¥118,936 | Registered after review | Bank account handwriting flagged. |
| 09 Osaka Kikai | Registered at ¥147,496 | Printed total is ¥147,497, which is ¥1 off. |
| 10 Shinsei Logistics, ¥214,280 | Blocked, unknown supplier | Not in the partner master. |
| 11 Sato, ¥125,070 | Registered after review | Era date became 2026-02-05. |
| 12 Mirai IT, ¥594,000 | Registered | The △ discount became −30,000. |

In total: 10 registered, 1 duplicate stopped, 1 unknown supplier blocked.

## 7. Cost, limits, and risk in production

- **Cost per invoice:** around $0.002 to $0.005 for a scan, which is one vision call plus room for a retry. Text PDFs and the saved samples cost nothing. This is an estimate based on Gemini 2.5 Flash prices. I didn't measure the tokens for the model I used.
- **Monthly cost at 1,000 invoices per month:** under $5 for the model, or $0 on the free tier. Most of the cost is reviewer time, roughly 3 to 5 hours a month if 10 to 15 percent need review, plus a small server.
- **Processing time per invoice:** under a second for saved or text-PDF invoices. I'd expect 4 to 8 seconds for a live vision call.
- **Where this breaks first:** the review queue. If more than about a quarter of invoices need review, the reviewer becomes the bottleneck and the overtime comes back. After that, free-tier rate limits and the single worker.
- **How you would find out if something was registered incorrectly:** compare each supplier's totals between the API and our own records every day, keep every figure traceable to its source page, and check supplier statements at month end. I wouldn't trust the confidence score for this.

The biggest risk isn't technical. Registering an invoice isn't approving it for payment, and a fake invoice from a lookalike supplier would register just as easily as a real one. That needs a process fix, such as phoning the supplier to confirm any change of bank account. Invoices also contain bank details, so real use needs access control and a look at the AI provider's data terms.

## 8. What you would do with another 8 hours

1. Purchase-order and delivery-note matching. That's what turns data entry into real accounts payable automation.
2. Test accuracy on invoices outside the 12 samples. That means repeat runs, new supplier layouts with answers I know are right, and something better than the model's own confidence, such as two passes that have to agree. Then log reviewer corrections to learn which suppliers can skip review.
3. Email or scan-folder intake, a login for the reviewer, and scheduled database backups.
