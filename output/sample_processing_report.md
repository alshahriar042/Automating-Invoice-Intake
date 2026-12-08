# Sample processing report — 12 invoices

| File | Type | Extraction | Supplier (partner) | Invoice no. | Total (JPY) | Validation | Review required | Registration | Issues |
|---|---|---|---|---|---:|---|---|---|---|
| invoice_01.pdf | pdf | COMPLETED | 株式会社山田製作所 (P-1001) | YM-2026-0107 | 334400 | PASSED | no | REGISTERED ACC-0001 |  |
| invoice_02.pdf | pdf | COMPLETED | 大阪機械工業株式会社 (P-1004) | OSK-26-0112 | 1560988 | PASSED | no | REGISTERED ACC-0002 |  |
| invoice_03.pdf | pdf | COMPLETED | 東京フーズ株式会社 (P-1003) | TF-2026-0115 | 125357 | PASSED | no | REGISTERED ACC-0003 |  |
| invoice_04.jpg | jpg | COMPLETED | 有限会社佐藤商店 (P-1002) | SATO-260118 | 240900 | NEEDS_REVIEW | yes | REGISTERED ACC-0004 | Confidence 0.93: human review recommended.; Handwriting flagged (never merged into data): Blue handwriting at the top ('受領 1/20 経理' — received stamp/note) overlaps the addressee line. It is an internal receipt note, not invoice data; the prompt tells the model to ignore handwriting unless it changes a printed field, and this one does not. Approved in review; registered at recomputed totals. |
| invoice_05.jpg | jpg | COMPLETED | みらいITソリューションズ株式会社 (P-1005) | MIT-2026-011 | 436700 | PASSED | no | REGISTERED ACC-0005 |  |
| invoice_06.jpg | jpg | COMPLETED | ヤマダ製作所 (P-1001) | YM-2026-0122 | 102300 | PASSED | no | REGISTERED ACC-0006 |  |
| invoice_07.jpg | jpg | COMPLETED | 株式会社山田製作所 (P-1001) | YM-2026-0107 | 334400 | FAILED | yes | NOT_REGISTERED | Duplicate: invoice YM-2026-0107 for partner P-1001 is already registered. |
| invoice_08.jpg | jpg | COMPLETED | 東京フーズ株式会社 (P-1003) | TF-2026-0125 | 118936 | NEEDS_REVIEW | yes | REGISTERED ACC-0007 | Confidence 0.92: human review recommended.; Handwriting flagged (never merged into data): Mixed tax again (food 8%, refrigerated delivery 10%) via the printed 税率 column. Red handwriting at the bottom appears to change the bank account number ('…に変更') — bank details are not part of the accounting API payload, so it does not block registration, but it IS flagged in the review screen: if this company ever pays from this data, a human must confirm the new account first. Approved in review; registered at recomputed totals. |
| invoice_09.pdf | pdf | COMPLETED | 大阪機械工業株式会社 (P-1004) | OSK-26-0128 | 147496 | NEEDS_REVIEW | yes | REGISTERED ACC-0008 | Printed total_amount is 147,497 but the lines recompute to 147,496 (difference +1 yen).; Confidence 0.90: human review recommended. Approved in review; registered at recomputed totals. |
| invoice_10.jpg | jpg | COMPLETED | 新星ロジスティクス株式会社 (—) | SSL-2026-0203 | 214280 | FAILED | yes | NOT_REGISTERED | Supplier is not in the partner master (no match by registration number, name or alias). Registration would fail with PARTNER_NOT_FOUND. |
| invoice_11.jpg | jpg | COMPLETED | 有限会社佐藤商店 (P-1002) | SATO-260205 | 125070 | NEEDS_REVIEW | yes | REGISTERED ACC-0009 | Confidence 0.94: human review recommended. Approved in review; registered at recomputed totals. |
| invoice_12.jpg | jpg | COMPLETED | みらいITソリューションズ株式会社 (P-1005) | MIT-2026-014 | 594000 | PASSED | no | REGISTERED ACC-0010 |  |

Registered: 10 of 12. Every non-registered invoice is listed above with its reason.
