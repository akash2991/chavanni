# CLI & MCP

Run commands with `uv run chavanni ...` outside Docker, or `docker compose exec web chavanni ...` / `docker compose run --rm web chavanni ...` inside Docker.

Data commands default to real data and print `Data source: real data (...)`; pass `--sample` to use the disposable sample data set. Read-only `--sample pans`, `--sample secret list`, and `--sample mcp` do not create sample data — if none exists they print a message and create nothing. `auth` and `mcp-token` always belong to the real installation and refuse `--sample`. MCP prints its data source to stderr and includes it in the server description/HTTP header.

## CLI commands

| Command | Purpose |
| --- | --- |
| `chavanni migrate [--yes]` | Apply SQLite migrations and enable WAL mode. Existing older databases show versions and backup folder, and ask before upgrading; non-interactive runs need `--yes`. Empty data folders need no prompt. |
| `chavanni web [--host 127.0.0.1] [--port 8765] [--forwarded-allow-ips ...]` | Serve the SPA, `/api/*`, and Streamable HTTP `/mcp`; prints the local URL. Passkeys require `localhost` or a domain name. |
| `chavanni start [--port 8765] [--no-browser]` | Run the web app and the scheduler on this computer only, and open your browser signed in. |
| `chavanni scheduler [--poll-seconds 20]` | Run the database-backed IST scheduler for sync and backup jobs. This is the only scheduler. |
| `chavanni mcp [--sample] [--read-only] [--http] [--host 127.0.0.1] [--port 8766]` | Run the MCP server over stdio (default: `read`, `submit`, `propose`; pass `--read-only` to restrict to read tools) or standalone Streamable HTTP (`--http`, plain HTTP, loopback by default). |
| `chavanni mcp-token create [--label ...] [--preset read-only\|submit-only\|ai-agent \| --permission ...] [--expires-in-days N \| --no-expiry] [--pan-id <id> ...]` | Create an MCP / Connected app Bearer token. Default preset is `read-only`; default expiry 365 days / 1 year (range 1–3650); repeat `--pan-id` to limit PANs. |
| `chavanni mcp-token list` | List tokens with permissions and status (`ACTIVE`, `PAUSED`, `EXPIRED`, `REVOKED`). Read-only; creates or upgrades nothing. |
| `chavanni mcp-token pause <token_id>` / `resume <token_id>` | Temporarily pause or resume an active token without revoking it. |
| `chavanni mcp-token revoke <token_id>` | Permanently revoke a token. |
| `chavanni pans` | List each PAN's label, opaque `pan_id`, and masked PAN. Read-only. |
| `chavanni import <file> [--source ...] [--password ...] [--pan ...] [--include-conflicts] [--unmatched-depository add\|skip] [--ticker-match existing\|different] [--confirm-foreign-rupees] [--force-reparse] [--commit]` | Preview (default) or commit a CAS PDF, Zerodha, Groww, Kotak Neo, Kuvera, Upstox, Charles Schwab or E\*TRADE report, CDSL Easi file, CSV, `statement-v1` JSON, or Chavanni CSV. `--unmatched-depository` answers all depository questions; `--ticker-match` answers share/ETF ticker match questions (`existing` re-previews against the matched share, `different` saves a separate share); `--confirm-foreign-rupees` confirms reading non-Indian ISIN amounts as rupees; the preview names each row skipped as a possible duplicate; `--include-conflicts` adds them, with `--force-reparse` if the file is already imported; `--commit` prints the result and runs a foreground price refresh. |
| `chavanni run <job>` | Run one job: `sync-nav`, `sync-nps-nav`, `sync-bhavcopy`, `sync-corporate-actions`, `sync-fx-rates`, `sync-us-prices`, `propose-corporate-actions`, `sync-historical-nav`, `sync-historical-equity`, `sync-equity-metadata`, `sync-mf-portfolios`, `sync-benchmark`, `sync-fund-costs`, `sync-all`, `evaluate-alerts`, `deliver-alerts`, `run-plugins`, or `backup`. |
| `chavanni source-files verify` | Read every saved original file again and compare it with the database: file unchanged, every row the same, none missing or extra, balances add up. Changes nothing but the time of the last check. Exits non-zero if a file differs. |
| `chavanni source-files repair [--from <folder>] [--apply]` | Save originals that older imports didn't keep, found in the folder by content, and the row number of each bank row. The file of saved US broker deposits is found by its name and must have every one of them in it. Says what it would do unless `--apply` is given; a row that differs from its file is left alone. |
| `chavanni source-files dates [--apply]` | How old your data is: the last day each statement or export covers, oldest first. `--apply` first keeps the days stated in saved originals that older imports left out. |
| `chavanni source-files set-date <file> <YYYY-MM-DD>` | Say up to which day an imported file goes, when neither the file nor its name says it. The file is recognised by its content. No figure changes. |
| `chavanni bank-choices export <file> [--overwrite]` | Save what you decided about bank payments (categories, payee rules, investment links, loan answers, family names, HUF PANs, what repeats, insurance types, premiums of separate policies, premiums entered by hand, which answers were your own, claims and what policy papers say, rent within the family, who a loan to a friend was for and what came back in cash, your notes on payments, the parts you split payments into) and your loans and the properties you loaded from a file to one JSON file. It has payees and amounts in plain text. |
| `chavanni bank-choices restore <file> [--apply]` | Put them back after a rebuild. Payments are found by bank, last four digits, date, amount, balance and reference. Says what it would do unless `--apply` is given; names every entry that fits nothing, and then exits with 1. |
| `chavanni bank-choices load <file> [--apply]` | Save [categories, splits and notes](#file-about-single-payments) on bank payments from a JSON file, as your own word. Says what it would do unless `--apply` is given; exits with 1 if a payment isn't found or can't be split so. Loading it again changes nothing. |
| `chavanni bank-choices notes <file> [--apply]` | The same for notes only: it files nothing, and says which of them read as a category other than the payment has now. |
| `chavanni loans list [--person <person>] [--json]` | What is owed on each loan, and net worth before and after loans. Read-only. |
| `chavanni loans load <file> [--apply]` | Add or change properties, loans with balances and repayments, and what the bank can't say about money lent to friends, from a JSON file ([format](#loans-file)). Says what it would save unless `--apply` is given; names what didn't fit, and then exits with 1. |
| `chavanni cash list` | Cash in and out by date, the cash in hand after each entry, and what has no known source or use. Read-only. |
| `chavanni cash load <file> [--apply]` | Read all cash entries from a JSON file ([format](#cash-file)). They replace the saved ones. Says what it would add, change or remove until you add `--apply`; with one mistake in it, nothing is saved. |
| `chavanni cash export <file> [--overwrite]` | Write them to such a file, to change or to keep before a rebuild. |
| `chavanni jewellery list` | Each jewellery invoice with its gold in 22 carat, and the scheme money each purchase used beside what the bank shows was paid in. Read-only. |
| `chavanni jewellery load <file> [--apply]` | Read all jewellery invoices from a JSON file ([format](#jewellery-file)). They replace the saved ones. Says what it would add, change or remove until you add `--apply`; with one mistake in it, nothing is saved. |
| `chavanni jewellery export <file> [--overwrite]` | Write them to such a file, to change or to keep before a rebuild. |
| `chavanni insurance import <file or folder>... [--apply]` | Save what policy papers say, one JSON file per policy ([format](#policy-file)), with their PDFs and bank payments. Says what it would save unless `--apply` is given; the same policy again replaces what was saved. Names what didn't fit, and then exits with 1. |
| `chavanni confidence [--below <level>] [--area <area>] [--person <person>] [--limit <n>] [--json]` | How sure each figure is, from 5 Proven to 1 Unknown, in rupees for each area, then what to settle below that level (4 unless given), the largest doubts first, with the reason and what would raise it. `--json` adds counts, people and financial years, and the payments' ids. Read-only, unless `--save` keeps today's levels or `--said <ids> <category>` records that the person themself said what payments were: never use it for a guess. The web app has the same at `GET /api/confidence` and `/api/confidence/work`. |
| `chavanni tax-documents import <folder> [--apply]` | Read every Form 26AS, AIS, TIS, ITR acknowledgment and tax computation in the folder. Says what it would save, and which documents don't add up; saves only with `--apply` |
| `chavanni bank-statements import <file or folder>... [--owner <person>] [--names <file>] [--apply] [--json]` | Read bank and Zerodha funds statements, oldest first, with the same checks as the **Bank & tax papers** tab. Says what it would save unless `--apply` is given; exits with 1 if a file has a problem, though the others are still saved. `--owner` says whose Zerodha account it is; `--names` is a JSON file of spellings a bank prints, such as `{"ASHA SHRMA": "Asha"}`. `--json` adds each file's totals and balances. |
| `chavanni export <what> <file or folder> [--person <person>] [--fy 2025-26] [--overwrite] [--json]` | Save `transactions`, `archive`, `income`, `schedule-112a` or `tax-pack`: the same files as the **Export** tab. `recurring` saves the payments on **Recurring** as CSV. An export only reads your data. `schedule-112a` and `tax-pack` need `--person`, a name or id from `chavanni pans`. Without `--fy`, it's this financial year. The files have personal data in plain text; only you can read them. |
| `chavanni backfill-corporate-actions --from YYYY-MM-DD --to YYYY-MM-DD [--delay 0.25]` | Owner-started historical backfill of NSE PR corporate-action archives (requires corporate-action data sync to be enabled; on by default; refuses `--sample`). |
| `chavanni secret set <name>` / `chavanni secret list` / `chavanni secret delete <name>` | Store a secret (AES-256-GCM encrypted), list secret names, or delete one. `set` asks for the value without showing it, or reads one line when input is piped. Names can use letters, digits, `.`, `_` and `-`. `list` is read-only. |
| `chavanni auth bootstrap` | Issue a 15-minute single-use token for registering a passkey. |
| `chavanni auth create-session` | Print a link that signs you in once, within 15 minutes. With `--id`, print a session ID for a script instead. |
| `chavanni ext test <folder>` | Check a plugin's `manifest.toml` and run it on sample data. |
| `chavanni export-openapi --output <path>` | Write the FastAPI OpenAPI JSON schema without opening the database. |
| `chavanni seed-demo` | Seed a made-up two-PAN family portfolio into the **real** ledger unless `--sample` is passed. |
| `chavanni restore <file> [--yes]` | Replace the database with a checked backup, or restore an encrypted full backup (prompting for passphrase). Current state is saved first, and active MCP tokens are paused until you resume them. |
| `chavanni backup-encrypted <file> [--overwrite]` | Write a complete encrypted backup (database, master key, config, installation id, raw statements). Alias: `backup-full`. |

**Schema upgrades:** only `migrate` and long-running services (`start`, `web`, `scheduler`, `mcp`) upgrade the schema on start. Other commands refuse an out-of-date existing database, exit non-zero, and point to `chavanni migrate`. See [Update or switch](updating.md#how-database-upgrades-work).

`pans`, `secret list`, and `mcp-token list` read only an existing current-schema database and create nothing when missing or older. On a writable folder they may create SQLite `-shm`/`-wal` sidecars beside a current WAL database; on a read-only folder they use immutable reads only when no sidecars exist. `restore` is the explicit recovery path for older backups.

## Import, export and sync without the app

Everything on the **Import & export** page, and **Sync feeds**, can also be done from a script or by an agent on your computer. Give an agent the narrowest route that does the job: a token whose work waits in **Inbox → To review** comes before a session, which can do everything you can.

| To do | Command | Bearer token (`/api/ext/*`, MCP) | Signed-in session (`/api/*`) |
| --- | --- | --- | --- |
| Import investment, US broker and EPF files | `chavanni import <file>` to preview, `--commit` to save | `POST /api/ext/submit/file`, waits in Inbox | `POST /api/imports/preview`, then `/api/imports/commit` |
| Import bank and Zerodha funds statements | `chavanni bank-statements import <file or folder>` to check, `--apply` to save | — | `POST /api/bank/import/preview` (form field `files`, repeated), then `/api/bank/import/commit` with `{"files": [{"token": "...", "owner_id": "..."}]}` |
| Import tax papers | `chavanni tax-documents import <folder>` to check, `--apply` to save | — | — |
| Add a transaction or asset | `chavanni import <file>` with a one-row Chavanni CSV, then `--commit` | `submit_statement` or `POST /api/ext/submit/statement`, waits in Inbox | `POST /api/manual-events`, saved at once |
| Add an NPS account, contribution, scheme change, charge or NAV | — | — | `POST /api/nps/accounts`, `/contributions`, `/scheme-changes`, `/charges` and `/schemes/{instrument_id}/nav` |
| Export transactions, or the full archive | `chavanni export transactions <file>`, `chavanni export archive <file>` | — | `GET /api/export/ledger.csv?pan_id=`, `GET /api/export/ledger.zip` |
| Export income, Schedule 112A or the tax pack | `chavanni export income <file> --fy 2025-26`, also `schedule-112a` and `tax-pack` with `--person` | — | `GET /api/income.csv`, `/api/gains/schedule-112a.csv` and `/api/tax-pack.zip`, each with `?fy=2025-26&pan_id=` |
| Export payments that repeat | `chavanni export recurring <file>` | — | `GET /api/bank/recurring?owner=` (JSON) |
| Sync feeds | `chavanni run sync-all` | — | `POST /api/jobs/sync-all/run` |

`pan_id` is the opaque id from `chavanni pans`. In a preview or commit, answer the same questions the page asks; `chavanni export-openapi --output <path>` writes every field.

NPS entries have no command yet. For the last column, `chavanni auth create-session --id` prints a session ID. Send it as the session cookie, with an `Origin` header on anything but a `GET`:

```bash
read -rs SESSION < <(uv run chavanni auth create-session --id | tail -1)
curl http://127.0.0.1:8765/api/bank/import/preview \
  -H "Origin: http://127.0.0.1:8765" -H "Cookie: chavanni_session=$SESSION" -F files=@statement.xlsx
```

Over HTTPS the cookie is `__Host-chavanni_session`. The session skips the review step and can read and change everything, so sign it out in **Settings** when the job is done, and never give it to an agent that sends data elsewhere.


### Loans file

```json
{
  "properties": [
    {
      "name": "Sample Flat",
      "price": "6000000",
      "owners": [
        { "person": "Asha", "share": "60" },
        { "person": "Ravi", "share": "40" }
      ],
      "parts": [
        { "date": "2026-06-01", "amount": "100000", "paid_by": "Ravi" },
        { "date": "2026-06-10", "amount": "5900000", "paid_by": "Sample Uncle" }
      ],
      "costs": [
        { "kind": "Stamp duty", "amount": "300000", "date": "2026-06-10", "paid_by": "Asha" },
        { "kind": "Registration", "amount": "30000" }
      ]
    }
  ],
  "loans": [
    {
      "lender": "Sample Bank",
      "kind": "home",
      "amount": "5000000",
      "start_date": "2026-06-10",
      "received": [{ "date": "2026-06-10", "amount": "3000000" }, { "date": "2026-06-12", "amount": "2000000" }],
      "borrowers": [
        { "person": "Asha", "share": "60" },
        { "person": "Ravi", "share": "40" }
      ],
      "property": "Sample Flat",
      "emi": "43000",
      "payees": ["EMI 000000123"],
      "balances": [{ "as_of": "2026-09-30", "balance": "4950000" }]
    },
    {
      "lender": "Sample Finance",
      "kind": "personal",
      "closed": true,
      "closed_on": "2026-03-10",
      "amount": "45000",
      "emi": "7000",
      "borrowers": [{ "person": "Asha", "share": "100" }],
      "payments": [
        { "date": "2025-12-05", "amount": "7000" },
        { "date": "2026-02-05", "amount": "21000" },
        { "date": "2026-03-10", "amount": "23500" }
      ],
      "all_payments": true
    },
    {
      "for": "TV",
      "store": "Sample Mart",
      "kind": "other",
      "closed": true,
      "start_about": "2025-04",
      "price": "50000",
      "down_payment": "8000",
      "down_payment_certain": false,
      "emi": "3500",
      "term_months": 12,
      "borrowers": [{ "person": "Asha", "share": "100" }]
    },
    {
      "lender": "Ravi",
      "family_lender": "Ravi",
      "kind": "family",
      "amount": "100000",
      "start_date": "2026-06-01",
      "rate": "0",
      "borrowers": [{ "person": "Asha", "share": "100" }],
      "payments": [{ "date": "2026-07-05", "amount": "20000" }]
    }
  ],
  "friends": [
    {
      "name": "Kiran Rao",
      "lent": [{ "date": "2026-04-03", "amount": "60000", "bank": "HDFC Bank", "last4": "1111" }],
      "returned": [{ "date": "2026-07-01", "amount": "10000" }],
      "cash": [{ "amount": "50000", "date": null, "note": "Handed over at home" }]
    }
  ]
}
```

A file can have any of the three lists. People are named by their label or id from `chavanni pans`.

**Properties**

- `parts` are what was paid for the property itself on each day, by whoever paid: the booking amount, what the bank paid the seller, and tax you deducted for the seller (TDS). Each part is split among the owners by share, whoever paid it. If the parts come to less than the price, only the part paid counts.
- `costs` are on top of the price: stamp duty, registration, the dealer. They are in the cost of the property, never in its value.
- `paid_by` and the `date` of a cost are optional. Anyone can be named in `paid_by`; Chavanni only keeps it.
- `values` are optional: `[{ "date": "2026-12-01", "value": "6500000" }]`, each for the whole property.
- A property is known by its name. Loading it again changes nothing; a changed entry reverses its old purchases and adds the new ones. One you added in the app is left alone, and the command says so.

**Loans**

- Only `lender`, `kind` (`home`, `car`, `personal`, `family` or `other`), `start_date` and `borrowers` are needed. Without an `amount` or a balance, what is owed shows as not known and net worth doesn't count the loan. Shares add up to 100, and amounts go in quotes.
- `rate` is percent a year. Use `"0"` for a loan without interest, and leave it out if you don't know it. `term_months`, `emi`, `note` and `closed_on` are optional too.
- A floating rate has `rates` instead of `rate`, each from the day it began: `"rates": [{ "since": "2026-06-10", "rate": "7.20" }, { "since": "2026-09-01", "rate": "7.65" }]`. Nothing is worked out for days before the first one.
- `monthly_rest: true` is for a loan whose statement says "monthly rest", as most home loans: each EMI pays the interest of the month before, its opening principal × the rate ÷ 12. Without it, interest is counted by the day.
- `co_borrowers` names others on the loan's papers when their share isn't known: `["Ravi"]`. They owe nothing here, and what they pay to one of the `payees` repays the loan too.
- `closed: true` says that a loan is finished. It can then be without `start_date` and `closed_on`, and without its start date or closing day it counts as owed on no day, in net worth or its history. **Loans** lists it under **Closed**.
- `start_about` is a month or a day that is only approximate, for a finished loan without a `start_date`. It is shown as "about Apr 2025" and nothing is worked out from it.
- `for` is what the money was for, shown as the loan's title. With it, `lender` can be left out. `store`, `price` and `down_payment` are optional; `down_payment_certain: false` marks a down payment you aren't certain of.
- What was paid on a finished loan is the sum of its linked `payments`, or `emi` × `term_months` when none is linked. `all_payments: true` says that the linked ones are all there were. The interest paid is shown when the `amount` and every payment are known: with `all_payments`, or when the payments come to `emi` × `term_months`.
- `property` is the name of a property in this file, or one you already added in Chavanni. Name a `family_lender` when a member of the family lent the money: the loan then cancels out in the family's net worth.
- `received` lists the bank payments that the borrowed money came in by, one or more. They then leave **Seen in the bank**. They change nothing that is owed: that starts from `amount`.
- `payees` link every payment a borrower makes to that payee: the payee as **Bank** names it, or `EMI` and the loan's number when the bank prints only that. `payments` link single ones. For both lists, add `bank`, `last4` or `balance` when more than one has that date and amount. `not_payments` leaves payments out. Of a payment split into parts, only the part filed as **Borrowed** or **Loan repayment** counts.
- `said_payments` are payments back that no bank row shows, such as `{ "amount": "2500", "date": null, "note": "By card" }`, by your own word. Leave `date` out when you don't know the day. The list replaces the one saved before. A loan with a `rate` of 0 is closed when less than ₹10 is left.
- A loan is known by its lender, kind, start date and `for`. When a start date isn't known, the other three decide, so call the second TV from one lender "Second TV". Loading it again replaces its other fields, and adds balances, payees and payments to those saved. One saved without an `amount` is replaced even if the new `start_date` differs, so its statement never adds a second.

**Loans to friends**

- `name` is the friend. Spell it as the bank does, in any capitals, so that the payments the bank already names them on count in the same loan.
- `lent` and `returned` list bank payments that are part of the loan, whoever the bank names on them. They also get the category **Lent to a friend** or **Loan returned**. Those that the bank names the friend on needn't be listed if they have that category already. Add `bank`, `last4` or `balance` when more than one has that date and amount.
- `cash` is everything that came back in cash. `date` is `null` if you don't know the day; `note` is optional. The list replaces the cash saved for that friend, so a corrected amount never counts twice; leave `cash` out to keep what is saved.
- If one payment isn't found, nothing of that friend's entry is saved, as a part would show a wrong balance.

### Cash file

All cash that came in and went out, for [Cash in and out](user-guide.md#summary-and-look-through):

```json
{
  "format": "chavanni-cash",
  "version": 1,
  "in_hand": [{ "person": "Asha", "date": "2026-04-01", "amount": "500" }],
  "in": [
    { "id": "atm-june", "record": { "payment": { "bank": "Sample Bank", "last4": "1111", "date": "2025-06-10", "amount": "60000" } } },
    { "id": "wages", "what": "Wages", "amount": "8000", "person": "Ravi", "unsure": { "day": "Some time in June." } }
  ],
  "out": [
    { "id": "coins", "record": { "transaction": { "asset": "Silver coins", "type": "BUY", "date": "2025-08-05" } }, "only_said": true },
    { "id": "house", "record": { "property": "Sample House", "part": { "date": "2025-09-01", "paid_by": "Cash" } }, "part": "40000" }
  ],
  "not_tracked": [
    { "id": "passed-on", "record": { "payment": { "bank": "Sample Bank", "date": "2025-07-01", "amount": "20000" } }, "note": "Handed straight on." }
  ]
}
```

- `in_hand` is the cash someone has on a day. It is saved as **Cash in hand**, as when you enter it in the app. What the entries can't explain up to that day is the unknown.
- An entry with a `record` takes its amount, date and person from it each time, and says so when the record was changed or deleted. A record is a bank `payment`, a `transaction`, a `property`'s `part` or `cost`, a `loan` you took, or `friend_cash`: what a friend gave back in cash, as `{ "friend": "Kiran Rao", "amount": "50000", "date": null }`. Without one, give `what`, `amount` and `person`, and the `date` if you know it.
- `part` counts only so much of a record, and `"rest"` what its other entries leave. `less` lists what was taken off before the cash changed hands, each with `what` and `amount`.
- `only_said` marks that only your word says it was cash. `unsure` says why the `day`, `amount`, `purpose` or `cash` isn't confirmed.
- `direct`, only in `in`, says where the cash went directly, past the pool: `[{ "to": "house", "amount": "5000" }, { "to": "coins" }]`, by the `id` of entries in `out`. One of them can be without an amount: it is all that the others leave. The parts can't come to more than either entry.
- `group` puts entries in one stream. `not_tracked` keeps a bank payment out of the jar, with the reason in `note`.

### Jewellery file

Invoices of a jeweller, for the [jewellery under Metals](user-guide.md#summary-and-look-through):

```json
{
  "format": "chavanni-jewellery",
  "version": 1,
  "jewellers": [
    {
      "name": "Sample Jewellers", "person": "Asha", "holding": "Gold jewellery (22 carat)",
      "payees": ["Sample Jewellers"],
      "not_instalments": [{ "date": "2025-06-10", "amount": "3090" }],
      "invoices": [
        {
          "number": "S-1", "date": "2025-06-10", "total": "82400", "gst": "2400",
          "items": [
            { "what": "Ring", "carat": "18", "grams": "11", "rate": "5000", "gold": "55000", "making": "6000", "discount": "1000",
              "stones": [{ "kind": "diamond", "value": "20000", "carats": "0.5" }] }
          ],
          "paid": [{ "by": "scheme", "amount": "79310" }, { "by": "card", "amount": "3090" }],
          "said_paid": [{ "by": "cash", "amount": "20000", "instead_of": "scheme" }],
          "scheme_note": "One instalment may have been paid by card."
        }
      ]
    }
  ]
}
```

- `person` is whose jewellery and scheme it is, whoever paid. `holding` is the name of the investment that has this gold, which you add yourself. Net worth counts that holding, never the invoices, and the app warns when its grams aren't those of the invoices, or its cost isn't the `total` of them all. Put the cost of an invoice without gold on another purchase of that holding.
- `payees` are words by which the bank's text names the jeweller. Every payment to it from any account counts as an instalment, except those in `not_instalments`, such as a purchase paid by card in the shop. Add `last4`, the end of the account number, if two fit. Money the jeweller paid back counts as scheme money used.
- An item's `grams` are net, without stones. Leave out `carat` when the paper doesn't print it: those grams are then in no total. A thing that isn't gold has only its price before GST, in `other`.
- A stone is a `diamond` or `other`. `gst` is all of it, both halves. Items and GST must come to the `total` within ₹1, and what was paid within ₹10.
- Give every figure as printed. `gold` should be `rate` times `grams`, and `gst` 3% of gold, stones and making charges less `discount` together. An invoice that misses this by more than 5 paise is named, and saved as it is.
- `by` is `scheme`, `card`, `cash`, `old_gold`, `voucher` or `round_off`, as printed. If a part was really paid another way, leave `paid` as it is and name that part in `said_paid`: `by` is how it was paid, `instead_of` what the invoice prints. The app counts what you said and still names what is printed. The parts said instead of one way can't come to more than is printed for it. `scheme_note` is what may explain a difference from the bank; the app marks it as not proven.

### File about single payments

```json
{
  "categories": [
    { "date": "2026-04-05", "amount": "12000", "category": "travel" }
  ],
  "splits": [
    {
      "date": "2026-04-30", "amount": "90000", "last4": "1111",
      "parts": [
        { "category": "salary", "amount": "65000.40" },
        { "category": "borrowed", "amount": "24999.60", "note": "Lent by Kiran until June" }
      ]
    }
  ],
  "notes": [
    { "date": "2026-04-07", "amount": "90000", "note": "Goa trip, booked by Kiran" },
    { "date": "2026-04-09", "amount": "6000", "direction": "in", "bank": "HDFC Bank", "last4": "1111", "note": "" }
  ]
}
```

- A file can have any of the three lists. A payment is found by its date and amount. Add `direction` (`in` or `out`), `bank`, `last4` or `balance` when more than one fits.
- `parts` must come to exactly the payment, each with a category of its own. They replace the parts saved before; an empty list makes the payment one again. A payment matched with an investment, or with its other side here, can't be split.
- The note replaces the one saved on that payment, dated today. An empty `note` takes it away. It can have up to 1,000 letters, and a PAN in it is masked before it is saved.
- The bank's own text never changes, and neither does the category. The command names each note that reads as another category; choose it in **Bank**.

### Policy file

One file for each insurance policy. Only `format`, `version`, `person`, `type`, `insurer`, `name` and `source` are needed; leave out what isn't known.

```json
{
  "format": "chavanni-insurance-policy",
  "version": 1,
  "person": "Asha",
  "type": "lic",
  "insurer": "LIC",
  "name": "Sample Endowment",
  "last4": "1234",
  "source": "policy",
  "premium": {"amount": "12000", "every": "yearly", "first_due": "2010-01-15", "last_due": "2024-01-15"},
  "covers": [{"name": "Life", "start": "2010-01-15", "end": "2025-01-15", "sum_insured": "200000", "document": "schedule.pdf", "page": 1}],
  "facts": [{"key": "maturity_date", "value": "2025-01-15", "document": "schedule.pdf", "page": 1}],
  "payments": [{"bank": "HDFC Bank", "last4": "0001", "date": "2025-01-20", "direction": "in", "amount": "260000"}],
  "documents": [{"file": "schedule.pdf", "kind": "schedule"}],
  "review": {
    "date": "2025-02-01", "by": "Asha",
    "covers": [{"text": "Pays on death or at the end.", "document": "schedule.pdf", "page": 1}],
    "watch": [{"text": "Late premiums cost interest."}],
    "alternatives": []
  }
}
```

- `person` is who is insured, and whom the cost counts for. `also_covers` lists others the policy covers, like `["Ravi"]`: they see it too. Whoever paid is known from `payments`; one bank payment belongs to one policy.
- `type`: `health`, `car`, `term` or `lic`. `source`: `policy`, `proposal`, `wording` (the insurer's general terms) or `notes` (your own).
- `every`: `monthly`, `quarterly`, `half_yearly`, `yearly` or `once`. `amount` can be `null` when only the dates are known.
- Fact keys with an amount: `sum_insured`, `death_cover`, `maturity_sum`, `bonus`. With a date: `maturity_date`, `renewal_date`. With text: `covered`, `waiting_period`, `room_rent`, `co_pay`, `deductible`, `no_claim_bonus`, `nominee`, `add_ons`, `claim_rules`, `note`. A key can come more than once.
- `documents` are PDFs, by their path from the file's own folder. `kind`: `schedule`, `terms`, `renewal`, `receipt`, `proposal` or `other`.
- Text is shown as it is written. A file with what looks like a full policy, PAN or Aadhaar number is refused.
- The app takes the same as `POST /api/bank/insurance/policies` with `{"policy": {...}, "apply": true}`, without new documents, and `POST /api/bank/insurance/policies/remove` with `{"id": 1}`.

## MCP server

### Read tools (strictly read-only, require `read` permission)

Chavanni exposes 15 strictly read-only tools backed by `connect_ro` (`?mode=ro` + `PRAGMA query_only=ON`):

| Tool | Returns |
| --- | --- |
| `list_pans` | Labels, masked PANs, and opaque `pan_id`s visible to the token |
| `get_overview` | Net worth with bank balances (`bank`, with dates and which are old) and after loans (`total_assets`, `loans_owed`, `loans`), invested, gains, TWR and XIRR, which leave bank money out; TWR covers history to `as_of` and reports `twr_period_start`, `twr_period_end`, `twr_period_note` |
| `get_data_health` | Feed and data quality issues, and how old the data is (`data_age`): the last day covered by each source, holding, person and bank account |
| `get_holdings` | Current holdings with quality flags |
| `get_unmatched_sales` | Sales needing cost, date, price, or earlier purchase |
| `get_lots` | Open FIFO lots with cost and purchase-date quality |
| `list_events` | Ledger events in scope (includes both rounded display values and exact stored `exact_quantity`, `exact_price`, `exact_amount`, `exact_fees`, `instrument_kind`, `cost_known`, `acquired_known`, `acquired_on`, EPF/NPS detail amounts, and NPS flags) |
| `get_reconcile_status` | Statement reconciliation comparisons |
| `get_job_status` | Recent feed/job status. PAN-limited tokens get each job's status and data date, without counts, tickers or error texts. |
| `get_realized_gains` | Realized gains for a PAN and financial year. Foreign share sales add the currency figures, the rates used and the gain by the other common method |
| `get_tax_harvesting` | Harvesting candidates, headroom and funds' published exit-load terms |
| `get_look_through` | Look-through company exposure and coverage, and the plan audit with published expense ratios |
| `get_income_summary` | Dividends and interest for a PAN and financial year |
| `get_foreign_tax_worksheets` | Schedule FA rows by calendar year and foreign tax by country, for one person and financial year. Asks for a `pan` when the token can see more than one. `null` means not known; `missing` says what to add |
| `get_corporate_action_feed` | Stored NSE PR and conditional BSE bhavcopy corporate-action observations, coverage summary, and feed status (PAN-scoped) |

`get_holdings`, `get_lots`, `list_events` and the `assets` part of `get_foreign_tax_worksheets` return `rows`, `total_count` and `truncated`. When `truncated` is true, ask again with a higher `offset`. `limit` is at most 500; it is 500 for holdings, 50 for lots and events, and 100 for foreign assets unless you set it. Take totals from `get_overview` instead of adding up rows.

### Schema & proposal tools (wait in Inbox → To review)

AI agents can never mutate your ledger directly. Write tools only queue items in **Inbox → To review**, where you inspect the exact preview and click **Approve**, **Reject**, or **Undo**:

| Tool | Permission | Purpose |
| --- | --- | --- |
| `get_statement_schema` | `read` or `submit` | Returns the machine-readable `statement-v1` JSON Schema and 4 runnable examples (equity/MF, EPF, PPF, NPS). |
| `submit_statement` | `submit` | Validates and queues a `statement-v1` JSON payload (up to 5 MiB; decimal strings only; supports optional `currency` (`INR` default, `USD`), foreign dividend fields `foreign_tax_withheld`/`dividend_tax_date`/`dividend_tax_country`, `tds` held back from a fixed deposit's withdrawal, `face_value_before`/`face_value_after` for a `PRINCIPAL_REPAYMENT`, and explicit closing `snapshots`). Returns an opaque `{submission_id, state: "queued", deduplicated}` receipt. |
| `propose_corporate_action` | `propose` | Validates and queues one or more corporate actions (`SPLIT`, `BONUS`, `DEMERGER`, `MERGER`, `ISIN_CHANGE`, including multi-op sets like `SPLIT` + `ISIN_CHANGE` and optional `evidence` / `choices`), or one [same-security link](#same-security-links). Returns an opaque `{submission_id, state: "queued", deduplicated}` receipt. |
| `propose_transaction_changes` | `propose` | Validates and queues up to **200** bulk transaction edits (`"transaction_edit"`) or deletions (`"transaction_delete"`). Each entry names a row by `event_id`, says what it holds now in `expected` and, for an edit, what to change in `changes` ([fields](#transaction-change-fields)). Returns an opaque `{submission_id, state: "queued", deduplicated}` receipt. |

#### Corporate-action fields

`propose_corporate_action` and `POST /api/ext/propose/corporate-action` take the same body: `operations`, and optional `evidence`, `choices`, `retry_key` and `title`. Each entry in `operations` is one action on one share. Numbers are decimal strings, such as `"5"`.

| Field | For | Meaning |
| --- | --- | --- |
| `action_kind` | all | `SPLIT`, `BONUS`, `MERGER`, `DEMERGER` or `ISIN_CHANGE` |
| `isin` or `instrument_id` | all | The share held before the action |
| `ex_date` | all | `YYYY-MM-DD`, not in the future. `record_date` is optional. |
| `ratio_num`, `ratio_den` | `SPLIT` | New units for old units. ₹10 to ₹2 is `"5"` and `"1"`. |
| | `BONUS` | Free shares for shares held. A 1:2 bonus is `"1"` and `"2"`. |
| | `MERGER`, `DEMERGER` | New-company shares for shares held |
| `new_isin` or `new_instrument_id` | `MERGER`, `DEMERGER`, `ISIN_CHANGE` | The new company or ISIN. A demerger without it doesn't add the new holding. |
| `new_name` | `MERGER`, `DEMERGER` | Name of the new company |
| `retained_cost_pct` | `DEMERGER` | Percentage of the cost that stays with the old company, from its circular. Or give the rest as `new_cost_pct`. |
| `allotment_date` | `BONUS` | When the bonus shares were credited, if later |

A split that also changes the ISIN is two entries, `SPLIT` and `ISIN_CHANGE`. `evidence` is one object or a list, each with `source` and optional `url` and `quote`. Use `choices` when the terms are uncertain: up to 10 alternatives for the owner to pick from, each with `label`, `operations` and optional `id` and `evidence`.

```json
{
  "operations": [
    {"action_kind": "SPLIT", "isin": "INE081A01012", "ex_date": "2022-07-28", "ratio_num": "10", "ratio_den": "1"},
    {"action_kind": "ISIN_CHANGE", "isin": "INE081A01012", "ex_date": "2022-07-28", "new_isin": "INE081A01020"}
  ],
  "evidence": {"source": "NSE circular", "quote": "Face value split from Rs 10 to Re 1"}
}
```

#### Same-security links

A broker file without ISINs can save a second holding for a bond or share you already have. To propose that they are one security, send this as the only entry in `operations`:

```json
{"operations": [{"op": "same_security", "instrument_id": 12, "same_as_isin": "IN0020150101"}]}
```

`instrument_id` is the holding without an ISIN and `same_as_isin` belongs to a holding you already have. Both must have the same currency and a compatible kind. The link has no date and changes no transaction. For a holding whose ISIN changed, use `ISIN_CHANGE`.

#### Transaction-change fields

`propose_transaction_changes` and `POST /api/ext/propose/transaction-changes` take the same body: `changes`, and optional `evidence`, `retry_key` and `title`. Each entry in `changes` has `op` (`transaction_edit` or `transaction_delete`), `event_id` (the row's `id` from `list_events` or `GET /api/ext/events`), `expected`, an optional `reason` and, for an edit, `changes`.

- **`expected`** is the row as it is stored now. It needs `event_type`, `trade_date`, and `quantity`, `price`, `amount` and `fees` copied from `exact_quantity`, `exact_price`, `exact_amount` and `exact_fees`. It may also have `cost_known`, `acquired_on`, `employee_amount`, `employer_amount`, `voluntary_amount` and `taxable_corpus`.
- **`changes`** takes any of these 20 fields. Changing a trade's quantity, price or amount can recalculate its price or amount.
  - Can't be cleared: `event_type`, `trade_date`, `quantity`, `price`, `amount`, `fees`, `cost_known`.
  - `""` or `null` clears: `acquired_on`, `employee_amount`, `employer_amount`, `voluntary_amount`, `taxable_corpus`, `vested_shares`, `withheld_shares`, `salary_tax_withheld`, `employer_tax_inr_per_share`, `rsu_vest_key`, `linked_vest_key`, `grant_number`, `vest_date`.
- A foreign dividend's tax (`foreign_tax_withheld`, `dividend_tax_date`, `dividend_tax_country`), the TDS on a deposit's withdrawal (`tds`) and a principal repayment's face values (`face_value_before`, `face_value_after`) can't be edited this way.

### Permission presets & restore safety

- **`read_only`** (`read`): query portfolio data only. Note: any token with `read` can send portfolio figures to whatever external AI provider your client uses.
- **`submit_only`** (`submit`): can call `get_statement_schema` and `submit_statement`, without being able to read your portfolio.
- **`ai_agent`** (`read`, `submit`, `propose`): full assistant workflow — reads your portfolio, submits transcribed statements, and proposes corporate actions or bulk transaction edits and deletions. Every write waits in **Inbox → To review**.
- **Restore auto-pause:** whenever you restore a SQLite or encrypted full backup (via CLI `chavanni restore` or Settings), Chavanni pauses every active MCP token. The backup can be older than a token you have since revoked, and agents could replay stale proposals against the restored database. Paused tokens return HTTP `403` until you resume them in **Settings → Connected apps & AI** or via `chavanni mcp-token resume <id>`.

### stdio vs HTTP

- **stdio (`chavanni mcp`):** runs as your user and defaults to `read, submit, propose` (pass `--read-only` to restrict to `read`, which also leaves the three write tools out of the tool list). It has no token or PAN restriction and sees the whole household.
- **HTTP (`/mcp` on `chavanni web`, or `chavanni mcp --http`):** requires `Authorization: Bearer chv_...`. Tokens can expire, be paused/resumed, be scoped to selected PANs, and be restricted by permission preset. Expired and revoked tokens return `401`; paused tokens return `403`.
- `chavanni mcp --http` binds `127.0.0.1` by default and speaks plain HTTP. Binding it elsewhere sends Bearer tokens and portfolio data unencrypted and prints a warning; put a TLS proxy in front or serve `/mcp` through `chavanni web` behind Caddy.

Token management is in **Settings → Connected apps & AI** or via `chavanni mcp-token`. Find `pan_id`s with `chavanni pans` or `list_pans`. Labels and names are length-limited and reject invisible/control characters. Tokens are masked to `chv_***` in logs, and raw statement/proposal payloads are never logged.

### Example prompts

- **Turn an unsupported broker/EPF/PPF/NPS statement into `statement-v1`:**
  > Call `get_statement_schema` on Chavanni, transcribe this PDF/CSV into a valid `statement-v1` JSON object (using decimal strings for all amounts, quantities, prices, and closing-balance `snapshots`), and submit it with `submit_statement` using a deterministic `retry_key`.
- **Propose a corporate action with evidence:**
  > Check my holdings via `get_holdings` and `get_reconcile_status`. If a stock split or ISIN change explains a unit mismatch, call `propose_corporate_action` with the exact ratio, ex-date, and exchange announcement URL/quote so I can review the before/after impact in Inbox.

- **Bulk transaction fixes or duplicate cleanup (via `propose_transaction_changes`)**:
  > List my FY 2024-25 equity trades via `list_events`. For every trade missing brokerage fees, match it against my contract note and call `propose_transaction_changes` with `op: "transaction_edit"`, `expected` copied from the row (numbers from `exact_*`), and the updated `fees` so I can review each diff, untick any row I want to skip, and approve or undo the whole batch in Inbox.

### Use your own agent for corporate actions

Chavanni separates **core exchange data ingestion** (`sync-corporate-actions`) from the **built-in proposer** (`builtin:corporate_actions`). You can replace the built-in proposer with your own AI agent at any time:

1. Keep **Corporate-action data (NSE & BSE)** enabled in **Settings → Sync & Backups** so Chavanni keeps downloading daily exchange facts into `corporate_action_feed`.
2. Turn **Corporate-action proposer** off in **Settings → Extensions**. Waiting items, applied corporate actions, and core exchange data sync are unaffected.
3. Issue a least-privilege token with only `read` and `propose` permissions (no `submit` needed):
   ```bash
   uv run chavanni mcp-token create --label "Corporate Actions Agent" --permission read --permission propose
   ```
4. Prompt your agent to inspect the feed and propose exact terms (including demerger cost splits from official circulars such as Jio Financial / ITC Hotels):
   > Call `get_corporate_action_feed` (with `held_only=true`) and `get_holdings`. For any split, bonus, ISIN change, or demerger affecting my holdings, verify the official exchange circular (including the statutory cost-of-acquisition split percentage for demergers) and call `propose_corporate_action` with the exact operations and evidence URL/quote so I can inspect the before/after impact and approve in Inbox → To review.

## Connected apps REST API (`/api/ext/*`)

Connected apps share the same Bearer tokens (`Authorization: Bearer chv_...`), PAN scope, permission presets, and single `mcp_http_enabled` switch in **Settings → Connected apps & AI**. `/api/ext/*` never accepts browser session cookies or `?pan=` query parameters (pass opaque `?pan_id=<id>` from `GET /api/ext/pans`), and refuses writes in Sample Data mode.

### Read endpoints (`read` permission, `connect_ro` only)

Every MCP read tool has a 1:1 REST mirror. `bucket` takes the app's asset filters: `all`, `funds` (mutual funds without gold and silver ones), `india_stocks` (Indian shares and ETFs, without gold and silver ones), `us_stocks` (US shares and ETFs), `etfs` (the ETFs of both), `rsus` (shares with an RSU vest), `esops`, `pms`, `nps`, `epf`, `ppf`, `fixed` (deposits, bonds and other assets), `cash` (bank balances, cash at US brokers and cash in hand), `metals`, `gold`, `silver` or `property`. They can overlap: a gold ETF is under `etfs`, `metals` and `gold`. A fund holding both metals is only under `metals`. `mutual_funds` is every fund, gold and silver ones too. The older `stocks` (shares in any currency), `equity` (shares and ETFs in any currency) and `fixed_gold` (everything except shares, ETFs, mutual funds and NPS) still work.

- `GET /api/ext/pans`
- `GET /api/ext/overview` (`pan_id`, `bucket`, `as_of`)
- `GET /api/ext/data-health` (`pan_id`, `bucket`, `as_of`)
- `GET /api/ext/holdings` (`pan_id`, `bucket`, `as_of`, `limit`, `offset`)
- `GET /api/ext/unmatched-sales` (`pan_id`, `bucket`, `as_of`)
- `GET /api/ext/lots` (`pan_id`, `instrument_id`, `bucket`, `as_of`, `limit`, `offset`)
- `GET /api/ext/events` (`pan_id`, `instrument_id`, `event_type`, `from_date`, `to_date`, `limit`, `offset`)
- `GET /api/ext/reconcile` (`pan_id`, `bucket`)
- `GET /api/ext/jobs` (`limit`)
- `GET /api/ext/realized-gains` (`pan_id`, `fy`, `include_rows`, `limit`)
- `GET /api/ext/tax-harvesting` (`pan_id`, `fy`, `bucket`, `limit`)
- `GET /api/ext/look-through` (`pan_id`, `bucket`, `as_of`, `top_n`, `min_overlap_pct`)
- `GET /api/ext/income` (`pan_id`, `fy`)
- `GET /api/ext/foreign-tax-worksheets` (`pan_id`, `fy`, `limit`, `offset`)
- `GET /api/ext/corporate-action-feed` (`isin`, `symbol`, `exchange`, `category`, `from_date`, `to_date`, `held_only`, `limit`)

`holdings`, `lots`, `events` and `foreign-tax-worksheets` come in pages, as [in MCP](#read-tools-strictly-read-only-require-read-permission).

### Errors

Every refusal is `{"detail": "..."}` with the reason in words:

- `400`: a value is wrong, or a parameter or field name isn't known. The message lists the valid names.
- `401`: no token, or it is unknown, revoked or expired.
- `403`: the token is paused or lacks the permission.
- `409`: the retry key was already used for other content.
- `413`: the request is too large.
- `503`: access for connected apps is turned off in Settings, or Chavanni is busy with another change and you can try again in a moment.

`chavanni export-openapi` writes a description of every address, its fields and its errors.

### Write & operational endpoints

| Endpoint | Permission | Purpose |
| --- | --- | --- |
| `GET /api/ext/statement-schema` | `read` or `submit` | Returns the `statement-v1` JSON Schema and examples. |
| `POST /api/ext/submit/statement` | `submit` | Queues a `statement-v1` JSON payload in Inbox (shares retry-key namespace with MCP). |
| `POST /api/ext/submit/file` | `submit` | Multipart upload of a `.pdf`, `.csv`, or `.xlsx` file (≤ 20 MiB). Rejects any `password` field; returns uniform `{submission_id, state: "queued", deduplicated}`. |
| `POST /api/ext/propose/corporate-action` | `propose` | Queues corporate action proposals in Inbox. |
| `POST /api/ext/propose/transaction-changes` | `propose` | Queues bulk transaction edit/delete proposals in Inbox, with [the same fields as MCP](#transaction-change-fields). |
| `POST /api/ext/app-runs` | Any active token | Records a bounded run summary (coverage, counts, predefined error codes) shown as `Last seen ...` in Settings. |

### Opt-in CAS auto-apply & DKIM trust boundary

By default, every file uploaded to `POST /api/ext/submit/file` waits in **Inbox → To review**. You can explicitly turn on **Auto-apply CAS** per `submit`-capable token in **Settings → Connected apps & AI**. Even when enabled, a file auto-applies **only** when all 6 checks pass:

1. Parsed by a core CAS PDF parser (`cas_cams`, `cas_kfintech`, `cas_mfcentral`, `cas_nsdl`, `cas_cdsl`).
2. The PDF is password-protected (`FPDF_ERR_PASSWORD` on empty password) AND unlocked by a saved `cas_password*` secret in Chavanni Settings.
3. All accounts are already known, every transaction row is `new`, zero depository questions, and zero blocking warnings.
4. Every parsed holder PAN and matched account owner PAN is known and within the token's PAN scope.
5. The token is active, unpaused, unexpired, has `submit` permission, and `auto_apply_cas` is ON at commit time.
6. `channel="email"` (explicit `channel` is required on every upload; `channel="direct"` never auto-applies), DKIM passed, and `email_from_domain` + `email_sender_domain` align and match a verified Indian CAS issuer domain (`camsonline.com`, `kfintech.com`, `mfcentral.com`, `nsdl.co.in`, `nsdl.com`, `cdslindia.com`, `cdslindia.co.in`). Note: DKIM is verified by the email app while Chavanni enforces the other 5 checks server-side.

If any check fails, the file waits safely in **Inbox → To review** with the exact reasons shown to you. Auto-applied imports appear in **Import & export → Files** with an **Auto-applied** badge and can be undone normally.

### Official companion app: `chavanni-imap-cas`

See [apps/imap-cas/README.md](../apps/imap-cas/README.md) for the standalone read-only IMAP CAS statement fetcher with cryptographic DKIM verification, Docker Compose, cron, and systemd examples.
