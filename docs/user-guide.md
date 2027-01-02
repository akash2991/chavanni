# User guide

Chavanni is an end-of-day portfolio tracker and tax worksheet. It keeps an append-only ledger of every transaction and shows where each figure comes from.

## Navigation, scope and privacy

- **Menu:** ten entries: **To do**, **Summary**, **Investments**, **Bank**, **Loans**, **Insurance**, **Tax**, **Answers**, **Files** and **Settings**. Four of them have several pages, listed under the entry on a wide screen (in a short window, only under the open one) and shown as a strip of tabs at the top of each: **Investments** has Holdings, Look-through and Quality; **Bank** has Payments, Recurring and Reconcile; **Loans** has Loans and Credit cards; **Files** has Import & export, Missing files and Inbox. A count beside an entry adds up what waits on its pages, and each tab shows its own. On a phone the bottom bar has To do, Summary, Investments, Bank and **More**. Old links and bookmarks, such as `#recurring` or `#attention`, still open their page.
- **Controls for every page:** the sidebar has the person picker and **Search** at the top, and the currency, **Privacy**, **Theme**, **Sync feeds** with its last result, keyboard shortcuts and **Sign out** at the bottom. In a window under 1280 px it shrinks to icons; point at one to see its name. On a phone, the person, search and privacy stay at the top, and the rest is under **More**.
- **Parts of a page:** a long page shows one part at a time. Its main figures stay at the top, and a strip of tabs under them chooses the part; the strip stays in reach as you scroll. The address keeps the part, so a reload, a link and Back return to it, and Back also returns to where the page was scrolled. The browser remembers the part you last opened on each page.
- **Scope:** choose **Family** or one PAN in the sidebar, and an asset filter above the page (`All`, `MFs`, `India stocks`, `US stocks`, `RSUs`, `ESOPs`, `PMS`, `NPS`, `EPF`, `PPF`, `Fixed`, `Cash`, `Metals`, `Property`). **India stocks** and **US stocks** each include their ETFs; Indian ETFs go by their exchange symbol, such as GOLDBEES; **Fixed** has deposits, bonds and other assets; **Cash** has [bank balances, cash at US brokers and cash in hand](#summary-and-look-through). **RSUs** has every share you have an RSU vest of, including ones of the same company you bought; they also stay under their stock filter. For **Property**, **ESOPs** and **PMS** (portfolio management services), choose that asset kind in **Add transaction / asset**; choosing it for a custom asset you already added, with the same name, moves it there, and so does **Asset type** in the holding itself. A PMS has no price feed: its value is the last one you entered. Its bank payments are matched with what you put in. Add only ESOP options that have vested, at what they are worth after the exercise price; their tax isn't worked out. **Metals** has gold bonds, gold and silver ETFs and funds, and gold or silver you entered by hand, with a second choice of **All**, **Gold** or **Silver**. They are only there, so **MFs** and **India stocks** leave gold and silver funds and ETFs out, and a type is worth the same on every screen. A fund holding both metals is under **All** only, and has its own **Gold & Silver** row in the asset allocation. Multi-asset funds, mining funds and company shares aren't metals. A US gold ETF is under **Metals**, but stays in the **US Stocks & ETFs** row of the allocation. Give metal you enter by hand a name that says what it is, such as “Gold jewellery” or “Silver coins”. The selection stays visible across pages. **Tax** has no asset filter: it always counts every type.
- **Privacy:** press `P` or use the privacy button to mask every rupee amount with fixed-width `₹ •••••` placeholders. PANs are always masked to `••••••XXXX`; an eye button reveals one PAN, while privacy mode hides all of them. NPS PRANs are masked the same way. Pickers show only labels and masked PANs.
- **Currency:** the switch above **Privacy** shows amounts as **Original** (Indian holdings in rupees, US holdings in dollars), all in **₹**, or all in **$**. In the narrow sidebar it's a button that opens the same choice. Each amount shows in one currency only, and its gain % is for that currency. US holdings use their real dollar or rupee figures; other amounts are converted at the latest saved exchange rate, shown with the switch. Under **Original**, totals that mix both currencies are in rupees. Past amounts converted this way are approximate, and their tooltip says so. Without a rate, **$** is off. Nothing saved or exported changes. Tax, Inbox, Reconcile and forms ignore the switch, and so do sentences the server writes. The choice is remembered on this device.
- **Keyboard:** `Ctrl/Cmd+K` opens the command palette, `/` filters the active table, `?` shows shortcuts, `Esc` closes panels and dialogs, and `g` + `o/h/d/t/i/r/b/l/s` jumps to a screen.
- **Holding detail:** selecting a row opens a detail panel. On wide screens it sits beside the table; on narrow screens it becomes a modal slide-over. It shows tax class, valuation history, open FIFO lots, events, and actions such as **Enter cost & date**, **Edit**, and **Delete**.

## Importing statements

Supported files:

- Password-protected **CAMS / KFintech / MFCentral mutual-fund CAS PDFs** (use a detailed CAS, not a summary CAS; MFCentral supports Detailed CAS from 1 Jan 2023 onwards)
- **NSDL / CDSL demat CAS PDFs**
- **EPFO member passbook PDFs** ([how they add up](#epfo-passbooks))
- **Zerodha Console Tradebook CSV/XLSX**
- **Groww Stocks Order History**, **Kotak Neo Transaction Statement**, **Kuvera Mutual Fund Trades** and **Upstox Equity Tradebook** CSV
- **INDmoney US Stocks Transaction Report** XLSX
- **Charles Schwab** brokerage history and Equity Awards transactions CSV ([what they add](#charles-schwab-files))
- **E\*TRADE** At Work Benefit History, Gains & Losses and Cash Transactions XLSX ([what they add](#etrade-files))
- **CDSL Easi DPC9 and UDiFF CSV**
- Universal **Chavanni CSV** and column-mapped CSV/Excel files

**Import & export** in the sidebar is the one place for files and forms: **Investments & EPF** and **Bank & tax papers** to import, **Add by hand** for a transaction, an asset or NPS, and **Export** for downloads. The other pages only show your data. Anything that needs an answer waits in **Inbox**.

In **Import & export → Investments & EPF**, preview files before anything is written. The preview groups rows as `+ New`, `= Duplicate`, `Already counted`, `≈ Settles existing broker trades`, `? Needs answer`, and `! Conflict`, and shows the account/PAN routing. Commit stays disabled until required answers are chosen.

- **Passwords:** saved CAS passwords are encrypted locally and can unlock later files. PDFs and workbooks are parsed in a bounded child process, so a bad or oversized file returns a plain error without taking the server down.
- **Duplicates and conflicts:** matching rows are detected across statements and files. Conflicts show old and new values; skipped conflict choices are remembered as "skipped before" on later imports. If a statement shows that an earlier one's transaction was reversed, such as a bounced SIP, the preview names it and importing takes it out. In a Zerodha tradebook, a row that repeats a trade ID is skipped only when its quantity and price match too; otherwise both rows are kept and the preview shows examples for you to check.
- **Account ownership:** a row belongs to the chosen PAN, else to the PAN in the file. Folio numbers, demat numbers, and PRANs are normalized. A real number owned by another single holder is refused with masked PANs; joint-holder rows go into the joint account. Made-up names held by another PAN get `<name>-<last4>`.
- **Depository statements and broker trades:** CDSL/NSDL rows are matched to broker trades for the same PAN and instrument within five calendar days. Statement balances add only units not already explained; a balance adding zero units is not a purchase. A sale with no earlier purchase is not treated as a zero-cost gain — it is listed as needing a cost, date, price, or earlier purchase.
- **Column matching:** map unknown CSV/Excel columns yourself. Saved mappings are reused when columns match. The preview counts and skips exact repeats that have a usable trade or transaction ID. It keeps other rows that share an ID and shows examples for you to check. It skips only when the column heading names a trade or transaction, such as Trade ID. Under an order ID or a plain reference number it keeps even identical rows, because equal fills can share one.

**Import & export → [Files](#files)** lists every file you imported, and lets you undo an investment import or read its saved file again after a parser fix. Before undoing, it names the changes you made by hand that would be lost. If you don't keep statement files, preview the same file in **Import** and choose **Read this file again** there. Undo replays the remaining imports and preserves edits, deletions, and manual entries; new unmatched disposal units need confirmation. Imports from older versions or sharing an instrument with another import may not be undoable.

Removing a holding from Holdings does not make a later file re-add it. Tick **Ignore in future CAS / broker imports** to keep skipping it; restore ignored instruments under **Settings → Sync & Backups → Ignored Instruments**. Undo every import holding those rows (or enter the transaction by hand) to bring a removed holding back.

### EPFO passbooks

On EPFO's passbook site, download every financial year of every member ID and upload the files as downloaded, in any order. Each job has its own member ID, but one UAN is one EPF holding here. The first file of a UAN asks whose it is; later ones don't.

- **What's added:** each contribution with its employee and employer parts, interest and withdrawals. The pension (EPS) column isn't provident fund money and is left out.
- **Transfers between your member IDs** are listed but add nothing: they are neither contributions nor withdrawals. If a passbook shows a transfer that was really paid to your bank, edit the row to a withdrawal.
- **A missing year or member ID:** money no imported passbook explains is added as an opening balance, and the preview says how much. The taxable part of later interest then shows as unknown. Import the missing file and the opening balance shrinks or goes by itself.
- **When a passbook doesn't add up,** the preview says so. Extra money in its closing balance is added as a contribution. A balance below zero is not a debt: it means EPFO paid interest it didn't print, and that amount is added as interest.
- **Later in the year,** download the passbook again and import it. Only new rows are added.

### Charles Schwab files

On Schwab's site, open **Accounts → History**. Choose your brokerage account, or **Equity Award Center** for stock awards, then the longest date range and all transaction types, and **Search → Export → CSV**. Upload both files as downloaded, in any order. Files may overlap. Keep the brokerage file's name: its last three account digits are only there, as in `Individual_XXX123_Transactions….csv`.

Trades, dividends and the tax taken from them are added. These are not, so enter them by hand. The preview names each row, and the file's row in **Import & export → Files** keeps the list.

- **RSU vests:** add one **RSU vest** in the account the shares arrived in, with all the shares received after tax withholding. If the share split later, enter the count and price from before the split. A sale of award shares names its vests, and stays out of gains until they are recorded. Schwab's files don't list vests you haven't sold, so check them all against its **Equity Details** report, whose share counts and prices are after any split. To enter many at once, use the Chavanni CSV template with `RSU_VEST` rows in USD, account `EQUITY-AWARDS` and institution `Charles Schwab`. Add your PAN to those rows.
- **ESPP purchases:** add a buy, with the market value on the purchase date.
- **Transfers between your Schwab accounts:** add a **Transfer Out** and a **Transfer In** no more than 3 days apart. The vest date and cost move with the shares.
- **Splits:** record the split for the share, with the ratio from the company's announcement. The file shows only how many shares were added. Don't add those shares. If it has a **Cash In Lieu** row, enter a sale of the fraction it paid for. Check older rows of that share, as a later download may show them in split-adjusted shares.
- **Interest and US tax on it:** the preview and the file's row in **Files** give the totals.
- **Special dividends,** and rows whose numbers don't agree. When one dividend or tax row of a share can't be used, the others it may belong with are left out too.

Brokerage sales and the Cash, Qualified and Non-Qualified dividend rows were built from public samples, not a real file. Check those against Schwab after importing.

Chavanni can't import Schwab's **Equity Details** or **Positions** reports, or its JSON and XML files. Two of one person's brokerage accounts that end in the same three digits are read as one account. If two files each hold only part of the same day, an equal trade in the second can be taken for a repeat, so download whole days.

### Interactive Brokers (IBKR) files

In IBKR Client Portal, open **Performance & Reports → Statements → Activity**. Export **Annual** (one file per past calendar year) or a **Custom Date Range** (up to 365 days) as **CSV**, and upload each file as downloaded. Export one account per CSV.

Stock and ETF trades in **USD** (`Order` summary rows, or `Trade` rows if no `Order` rows exist), dividends paired with withholding tax (including reversal/corrected-rate rows), and long USD `Open Positions` summaries (when the statement `Period` end date is present) are added. Non-USD rows (EUR, GBP, etc.), short positions, positive commission rebates, special trade codes (`Ca`, `A`, `Ex`), corporate actions, non-equity trades (such as options or forex), and unmatched or negative-netting withholding tax rows are listed in the import notices for you to check or enter by hand.

Flex Query XML/CSV files are not supported in this version.

### E\*TRADE files

On E\*TRADE's site, open **At Work → My Account** and download these Excel files:

| File | Where | What it adds |
| --- | --- | --- |
| `BenefitHistory.xlsx` | **Benefit History → Download Expanded** | RSU vests and ESPP purchases |
| `G&L_Expanded.xlsx` | **Gains & Losses → Download Expanded**, one for each year you sold | Sales of those shares |
| `Cash_Transactions_*.xlsx` | **Transactions / Cash** | Dividends and the US tax taken from them |

Upload them together, in any order. The files name no account, so each new upload asks whose they are.

- **Shares for tax:** a vest adds the shares you received. If Benefit History shows tax paid but not the shares kept back for it, the preview says so: if shares were sold for tax, import the Gains & Losses file or enter those sales by hand.
- **Sales:** Benefit History lists your sales but not what you got for them, so import Gains & Losses too. Until then, **Quality** says what's missing, and [later sales of that share are left out of gains](tax-rules.md#foreign-shares-and-dividends).
- **Dividends:** the cash file names the company, not the ticker, so the app may ask which holding it is. For a reinvested dividend, enter the shares it bought by hand. Wires and other cash movements are skipped.
- **Not supported:** stock options. `ByBenefitType.xlsx`, statement PDFs and trade confirmations can't be imported, and the app says what to download instead.

## Holdings, lots and manual entries

**Holdings** shows everything you hold, or one asset type. Choose a type above the page, also from **Summary**, to open that type's own page: its value with the change in a day, invested, gain and XIRR stay at the top, and the tabs under them change only what is below. **Performance** has its value over time, money invested and taken out, profit on sales and the cards under **More**. For **Fixed** it starts with the next deposit to mature, the average interest rate, and what comes back in each month or year. The other tabs are the views below. **Summary** is always about everything, so opening it takes the filter off. The address keeps the type and tab, and Back returns to them. Gold and silver ETFs and funds count only under **Metals**; India stocks and MFs say how much that is. **Closed** lists what you have fully sold, redeemed or let mature. Next to each profit it says how long the money was in and what it made a year, and **No growth for 1 y 7 m** marks a year or more at under 1% a year. A type has one rate over all its payments together, and none when a date or amount in it isn't known.

The views:

- **By type** and **All holdings**, or **Holdings** on a type's page — under **All**, cards with the value, gain, cost and XIRR of everything stay at the top, above the tabs. **By type** has a card for each asset type (press its name to go to its holdings, or **Show as table**). A type's XIRR also counts what you sold from it. **All holdings** has the holdings by asset type, each type with its own columns and subtotal, and a search. With 15 holdings or fewer the two are one tab, **Positions**. **Open lots** draws 100 rows at a time; its filter and sorting still use them all. Fixed deposits show principal, rate, maturity date and the interest you have recorded.
  - A holding several people have is one row for the family. Press **2 people** under its name for each person's units, average price, invested, value, gain and XIRR. If these lines don't add up to the row, Chavanni says by how much.
  - **Fund type**, under **Mutual funds**, shows only one type, such as index, ELSS, liquid or debt funds, with that type's own value, gain, XIRR, share of your funds and subtotal. Only types you hold are listed. The type is AMFI's category for the scheme, which comes with the daily NAVs; a fund without one, or in an old category that doesn't say what it holds, is under **Type not known**. A fund that follows an index is under **Index** whether it holds shares or bonds. Multi-asset, balanced advantage and equity savings funds are **Hybrid**; focused, value, contra and dividend yield funds are **Value & focused**.
  - Under **MFs**, each type has a column. Press a column to see only its funds with their invested amount, value, gain and XIRR, and again, or **Show all funds**, to see them all. **By fund house** has a column for each house instead; a fund whose house isn't recorded is under **Not known**, and a house has no XIRR of its own. With more than eight columns, the smallest share **Others**: press it to choose one of them.
  - Gold and silver funds and ETFs are in **Gold & silver**, not in **Mutual funds** or **Indian stocks & ETFs**.
  - The day of the prices is above each table; a row shows its own only when it is older.
  - **Show original screen** switches to Chavanni's original screens (see [Summary](#summary-and-look-through)).
- **Open lots** — FIFO lots with acquisition date, units, cost, and holding term.
- **Ledger events** — every transaction, edit, and reversal in the append-only ledger.

**Import & export → Add by hand → Add transaction / asset** records buys, sells, opening balances, dividends, interest, splits, bonuses, EPF/PPF deposits and withdrawals, SGB issues, transfers, and stated balances. Forms show only event types valid for the chosen asset kind. Numbers use plain ASCII decimals; dates are `YYYY-MM-DD` and not in the future (IST).

### Bonds and debentures

Choose **Stock** and enter the bond's Indian ISIN. **Event type** then also offers:

- **Interest:** enter what you received.
- **Principal repayment:** for a bond that pays back part of its principal by cutting the face value of each unit, such as from ₹1,000 to ₹500. Enter the first day it traded at the lower face value, the principal you received, and the face value of one unit before and after. Your units and purchase dates stay the same, and the cost of each purchase falls in the same proportion. If two people or two demat accounts hold the bond, add what each one received. For units transferred in after a repayment, enter only the cost left after it.

If the issuer took back some of your units instead, or repaid the bond in full, add a **Sell**. Chavanni lists repayments and sales of bonds under **Tax → Realized gains** with their cost and gain, but you need to work out the tax yourself.

In a **Chavanni CSV**, use `event_type=PRINCIPAL_REPAYMENT` with `amount`, `face_value_before` and `face_value_after`.

### Shares in US dollars

For a US share or ETF, choose **Currency: USD ($)** and give its ticker, so its price can be fetched.

- **Dividend:** enter the amount before foreign tax, then the tax withheld, its date and country.
- **RSU vest** (asset kind **Stock**): enter **Shares vested** and **Market value per share**. Under **Tax at vest**, choose **Shares withheld for tax (never issued)** to add only the shares you received, or **Shares sold to cover tax** to add them all along with that sale.
- **ESPP purchase:** add a **Buy** at the market value on the purchase date, not the discounted price. **Full market value per share used for salary tax (₹)** is optional, but without it Chavanni treats this as an ordinary purchase, and you may need to confirm **Company share** in **Quality**.
- **Prices:** US closing prices are fetched daily unless **Per-holding price lookups** is off. To type one, open the holding and press **Set price** or **Enter price by hand**. This also works for Indian shares, ETFs, mutual funds and SGBs.

To enter the same thing again, open the holding and press **Duplicate** on a transaction. The form opens with the account and amounts filled in, one month later. Prices are left blank, and so are a mutual fund's units, because those differ from day to day. For EPF, PPF and fixed deposits, **Repeat every month until** adds a contribution or interest on several dates in one go; press a date to leave it out. When you start from **Duplicate**, dates on which that account already has the same type of entry are skipped.

**Fixed deposits:** Select **Fixed Deposit**. Enter the optional FD account or receipt reference to distinguish deposits under the same bank account, along with optional annual interest rate and maturity date. Use the same owner and account for later entries. Give each deposit without a reference a distinct name (do not reuse the name of a closed deposit without a reference). Record the principal as `CONTRIBUTION`, interest retained in the deposit as `INTEREST`, and money taken out as `WITHDRAWAL`. At maturity, record any final interest credit separately, then withdraw the recorded balance. If the bank held back tax, record the interest before tax, withdraw the amount before tax, and enter the tax in **Tax held back (TDS)**. Bank matching then expects the amount less the tax, and returns stay before tax.

Open the holding to see recorded principal, credited interest, withdrawals, and the current balance. **Edit FD details** updates the reference, annual rate, or maturity date. Recorded movements determine the balance; if a deposit's maturity date has passed or no interest has been recorded for a year, the holding is marked estimated and excluded from XIRR until updated. FD interest appears in Income only when an `INTEREST` credit is recorded (accrued-only interest is not modeled, and the tax estimate does not subtract TDS).

For **Chavanni CSV** (column-mapped CSV/XLSX is not supported for FDs), add the optional `fd_reference` column and use the same reference and bank account on each row. Keep leading zeros in the reference. Use `kind=fixed_deposit`, an explicit INR `amount`, and blank ISIN and ticker fields. Quantity and price can be blank or set to `1`. On a `WITHDRAWAL`, an optional `tds` column holds the tax the bank held back; `amount` is before it. An updated file can include previous entries. The preview skips exact matches and flags changed same-day amounts for review.

```csv
account,pan,kind,name,event_type,trade_date,amount,fd_reference
Example Bank,ABCDE1234F,fixed_deposit,Example Bank FD 1,CONTRIBUTION,2026-04-10,100000.00,FD-0001
Example Bank,ABCDE1234F,fixed_deposit,Example Bank FD 1,INTEREST,2026-07-10,1750.00,FD-0001
Example Bank,ABCDE1234F,fixed_deposit,Example Bank FD 2,VALUATION,2026-07-10,52000.00,FD-0002
```

To track an FD by bank-reported balances, use `event_type=VALUATION` in the same CSV. Enter the statement date in `trade_date` and the balance in `amount`. The shared template includes optional columns for the reported principal, rate, opening date, maturity date, and projected maturity value. Each snapshot states its own terms. Import a corrected row to revise a snapshot on the same date.

Open a summary FD from **Holdings → Fixed** to see the reported balance, date, and snapshot history. The balance counts toward net worth. Invested capital, gain, and returns use holdings with transaction histories. An open summary FD is flagged when its reported maturity passes or its latest balance is at least 395 days old. Use distinct deposit names or receipt references when tracking separate summary and detailed FDs in the same account.

If an entry, edit, or delete would leave a sale larger than the recorded holdings on that date, the app shows the shortfall and asks for confirmation. You can store it anyway and import the missing purchase later. Each open form uses an idempotency key, so retrying a save after a lost connection is safe.

**Corporate actions** are recorded on a holding: bonus, split/consolidation, demerger, merger (shares only), and ISIN change. **NPS** has a dedicated panel on Holdings; see [NPS](nps.md).

**Same security, shown twice:** a broker file without ISINs saves a bond or share as its own holding, so a statement that has the ISIN adds a second one. Open the holding without an ISIN, choose **Same security → Link to a holding with an ISIN**, pick the other one, and check the units and cost before and after in **Inbox → To review**. Approving shows them as one holding and changes no transaction. You can undo it from the Inbox or from the holding's details. If both already have the same trade in the same account, delete one copy first.

## Loans

**Loans** shows what you owe. Assets, loans and net worth stay at the top; **Loans**, **Seen in the bank** and **Lent to friends** are its parts. Net worth is after loans, for each person by their share, from the day a loan began until it closed. Invested, gain, XIRR, TWR and the asset mix leave loans out. Add, change or delete a loan on the page, or load it from a file with [`chavanni loans load`](cli-and-mcp.md#loans-file).

- **What is owed** starts from the newest balance on a loan statement, or from the amount borrowed.
  - **With an interest rate** each linked payment pays the interest first and then the principal, as far as your bank statements go. Interest that isn't due yet isn't in it, as in the lender's own balance. When the rate changed, add each change with its day; every day then counts at its own rate. Tick **Interest by the month** for a loan with "monthly rest" on its statement.
  - **With a rate of 0** payments are taken straight off. When less than ₹10 is left, the loan moves to **Closed**.
  - **Without a rate** it stays as it was and says **Estimated**, because how much of an EMI was interest isn't known. Chavanni never guesses a rate.
- **Balance** saves what a loan statement says is owed on a day. **Payments** links the bank payments that repaid the loan: one at a time, or everything the borrowers pay that payee. It suggests payments of the EMI amount, or that name the lender or a loan. Link the money you borrowed there too, in as many payments as it came. When only a part of a bank payment was the loan, **Split** it in **Bank** first: the loan then has that part. **By card or in cash** there adds a payment back that no bank row shows, with the day if you know it. It is marked **You said so**.
- **The card of a loan with interest** shows today's rate and the earlier ones, the principal repaid, the interest paid so far, and when the loan ends at today's rate and EMI, with how far that moved since it began. **Paid each year** draws principal and interest: paid years solid, planned ones pale, with a mark where the rate changed. What is planned is an estimate.
- **Others on the loan's papers** can be named without a share. They owe nothing here until you give them one.
- **A loan you know little about:** leave **Amount borrowed** empty. Its card shows the payments so far and `—` for the rest, and net worth doesn't count it until you add the amount or a balance.
- **Finished loans** are under **Closed**, one row each. Tick **Finished** when you add one, and you can leave out the dates, or give a rough one. With **What it was for**, such as TV, the lender can stay empty too. What was paid in all comes from the linked bank payments, or else from EMI × months, and the row says which. Tick **Every payment is linked** to see the interest paid.
- **Seen in the bank** lists payments filed as **Borrowed** or **Loan repayment** that no loan here has, by lender. Link them in the **Payments** of the loan they belong to, and they leave this list. What is still owed shows only when all that was borrowed was paid back.
- **Lent to friends** shows who still owes what. A payee is only suggested until you say it's a loan; a loan that came back in full is folded away.
  - **Payments** lists the bank payments of a loan. Search there for one that names nobody, or that somebody else paid for your friend, and add it. Payments under **Who were these for?** name nobody and are in no balance until you say who; a note can go with the answer. A loan counts as settled when less than ₹10 is left either way, and the difference is still shown.
  - **Cash** adds a part that came back in cash, with the day if you know it. It is shown apart from the bank's payments, as only your word proves it, and no bank balance or net worth counts it.
- **A house:** add it in **Import & export → Add** as a custom asset of the type Property. Each owner adds a purchase with their part as the quantity, such as 0.6, the whole house's price as the price, and their part of stamp duty, registration and other costs as the fees. If it was paid in parts, add each part on its day. [`chavanni loans load`](cli-and-mcp.md#loans-file) does all of this from a file. Open it in **Holdings** to see who paid which part, the buying costs and the loans on it. **Owners** there changes the shares from the first purchase on.
- **What a house is worth:** until you add a valuation, it counts at its purchase price, marked **Property not valued yet**. Invested includes what it cost, but gain, XIRR and TWR leave it out, so stamp duty and other costs don't look like a loss. Enter the whole house's value with **Value** there. It counts for every owner by share.
- **Closed loans** are folded away at the end of the page and count for nothing after their closing date.
- **A loan inside the family** cancels out in the family's net worth: one member owes it, the other is owed it.

## Quality and Reconcile

- **Quality** shows how sure each figure is, in five levels: **5 Proven** (two separate sources agree to the rupee), **4 Documented** (one official document), **3 Inferred** (worked out by a clear rule), **2 Estimated** (a guess, or typed in without a document) and **1 Unknown** (sources disagree, or nothing explains it). Two copies of one source count once, and a difference between sources lowers the level even where they are matched.
- An amount and what it was for are rated apart, and so are a holding's units and its value; the item has the lowest of its levels. **Sure**, at the top, is the share of the money at levels 4 and 5: of what you hold and owe today, and of the money that moved in the dates you choose, with each bank payment counted once.
- Press a part of a bar to see what is in it. **Settle these first** has one line for everything that one answer or document settles, the largest first, and says what would raise it. **Yes, that's right** records a category as your own answer; so does picking one in **Bank**, where payments at levels 1 and 2 are marked **Not sure**. Once you have bank statements, each day's levels are kept, to show how far you have come.
- **Other checks**, at the end of **Quality**, collects what the levels don't cover: unknown purchase dates, missing exchange rates, unverified demat/folio links, damaged or stale statements, tax details, feed problems, and backup issues. Each item states how many items and how much value are affected and links to the fix.
- **How old is my data**, there too, lists each statement or export with the last day it covers, oldest first. The same day is on the cards and holdings as **Updated 27 Dec**; open it to see the files behind it. It isn't the price date or the day you imported the file. A figure made of several files has the day of its oldest one, and says how many have no known day. **Old** follows the limits in **Settings**. If a file doesn't state its period, a day in its name is used and marked; otherwise it shows `—` until you [set the day](cli-and-mcp.md).
- Figures share four quality states: `exact`, `estimated`, `unknown`, and `incomplete`. Unavailable values show `—`, never `₹0`. A statement value or date is never presented as a known cost or purchase date.
- **Reconcile** checks your providers' records against your [bank statements](#bank), described under **Bank and investments** below: what matched, what to look at and what is missing stay at the top, above the parts **To look at**, **By person**, **Statements needed** and **Everything else**. Its last part, **Units**, checks the units on fund and demat statements against your ledger. To check your data against the files it came from, open **Import & export → [Files](#files)**.

### Bank and investments

It compares, both ways, mutual fund purchases and redemptions, fixed deposits and savings schemes such as SCSS and PPF, deposits to a US broker, transfers to and from a share broker, and dividends, and withdrawals from your EPF with the bank payments. EPF contributions come out of the salary before it is paid, so they have no bank payment and aren't listed. It matches exact amounts only, within a few days. One payment can cover several purchases, and several payments one purchase, when they add up exactly. A payment that names its fund house is only for that house's funds. When the bank prints a deposit's number, it must be the reference saved on that deposit. A payment to or from a company that also gives loans counts as a deposit only when a deposit with that company's name is in your records. A payment the bank doesn't explain is matched by amount and date alone only if the amount is unusual: it has paise, or is ₹1,00,000 or more, and nothing else fits. Its line says so. Share trades settle against the broker's balance, so only transfers to and from the broker have a bank payment; import the broker's funds statement in **Bank → Accounts** to check those. **Share broker balance** then shows whether that statement adds up, and compares the trades it settled with the ones in your ledger.

The top says how much is matched, how many things to look at and what no statement covers yet, for everyone and then for each person. **To look at** counts things to fix, not payments: a deposit that isn't in your records is one, however many instalments it had. Open one to see its payments and link them.

| To look at | What it means |
| --- | --- |
| Missing from your records | Money went to or came from a fund, broker or deposit that your records don't have. |
| More than one could fit | More than one pair fits equally well. Link the right one yourself. |
| Perhaps paid by another member | The amount and dates fit, but nothing proves it. |
| No payment in the bank | The owner's statement covers those days and has no such payment. |
| Amounts differ a little | They are within ₹1 of each other, or a match has another amount. |

**Everything else** has the matched items, those without a statement, each provider's line, and the totals by person and year. **Nothing to do** there holds small differences with a known reason: a US deposit whose dollars agree while the rupees differ by the exchange rate (up to 2%), and credits under ₹10 from a clearing corporation. **Statements still needed** lists whose statements would let the rest be checked, and for which months.

A year is **Closed** when it has nothing to look at and no statement missing. Links you make or refuse stay when you import again.

### Units

This view compares statement balances with the replayed ledger at the statement date. Rows that differ come first; open one for its figures. Some can't be compared, for example two demats with different dates or missing purchases. **Show original screen** switches to Chavanni's original screens. Before any statements exist it shows a neutral "Nothing checked yet". A note appears when a broker marked as settling in a demat that isn't in Chavanni holds units that your only demat's statement may already include.

### Files

**Import & export → Files** has every file you imported, once: investment files, bank and broker statements, saved US deposits, and tax and insurance papers. Each row says whose it is, its type and period, when you added it and whether your data still matches it. What needs you comes first. Press a status under the bar to see only those files, or narrow the list by name, person or type. Open a row for its differences and the rows the import didn't add. An investment file can also be undone or read again from its row; an undone one stays in the list, marked **Undone**. Messages that still say **Inbox → History** mean this list.

**Check all files** reads the saved original of every import again and compares it with the database. It changes nothing.

| Status | What it means |
| --- | --- |
| Verified | The file is unchanged, every row in it is in your data with the same figures and text, and your data has no extra row. For a bank statement, the opening balance plus money in less money out is also the closing balance. |
| Differs | Each row that isn't the same is listed, with what the file says and what the database says. |
| Original missing, Original changed | There is no saved copy, or it is no longer the file you imported. |
| Can't be re-read | The file needs its password, or today's reader refuses it. The reason is shown. |
| Not checked yet | It was added after the last check, or nothing was ever checked. |
| Not re-checked | The check can't read the file, as with saved deposits to a US broker, tax papers and insurance papers. |
| Undone | You undid this import, so nothing from the file counts. |

Rows you edited, deleted or skipped are listed with that reason and don't count as differences. Entries you typed by hand are listed apart, as no file backs them. The check can't tell that a statement you never imported is missing; **Bank and investments** lists those.

**View original** opens the file as you imported it, inside Chavanni. It is an icon on each row in **Files** and on each transaction in a holding's panel, where it opens at the transaction's row or page. Excel and CSV files show as plain text with sheet tabs, row numbers and a search; formulas show with the result Excel saved, and macros never run. PDFs show page by page, and a locked PDF asks for its password each time, without saving it. **Download original** gives you the same file, byte for byte. In privacy mode the contents stay hidden until you choose **Show anyway**, because originals show PANs and amounts in full.

Bank and broker statements imported before Chavanni kept their files show **Original missing**. Import the same file again, or run `chavanni source-files repair --from <folder>` and then the same with `--apply` (see [CLI](cli-and-mcp.md)). That command also keeps the files of saved deposits to a US broker, if the folder has a file with the same name and every deposit in it. The automatic backups hold the database only; an [encrypted full backup](operations.md#encrypted-full-backup-and-recovery) also holds the original files.

### Recurring

**Recurring** finds what is paid again and again in your bank statements and adds up the least a year costs, with the same divided by 12 beside it. **Per year** and **Per month** switch the whole page. **Must pay** is rent, loan EMIs, insurance, bills and house help; **Regular** is subscriptions, other people and deliveries. Under the minimum and its chart, the parts are **By month** (what falls due when), **Must pay**, **Regular**, **To confirm** (what may be paid by card, and **Maybe recurring**) and **Stopped and add**.

- An amount that changes each time counts at its average; otherwise the latest amount counts.
- Bills that come at odd times, such as recharges, count what was really paid in the last 12 months, for each provider and person. Payments through an app that doesn't say whose bill it was go under **Other bills**. A clear one-off is left out. With 6 to 11 months of statements the year is worked out from them and marked **Estimated**.
- **May be paid by card** has premiums and other yearly payments that the bank stopped showing, when that person pays card bills. They aren't counted until you say **Still paying**, with the amount and month if you know them, or **Ended**. A life or health premium last seen before 22 September 2025 is taken without the 18% GST it had then, except LIC's, and marked **Estimated**.
- **Maybe recurring** has payments with too little proof, such as an EMI sent to your own account at another bank. They count once you say yes. **Details** on any card changes what it is and how often, or takes it out. **Add one** finds a payment the page missed.
- A late payment says **Expected, not seen** only when the statement covers the day. Otherwise it says a statement is needed.
- What you buy with a credit card isn't seen, only the card bill, so the average bill is shown beside the total and not counted.

Family transfers, investments, tax, cash, refunds and buying property never count.

### Credit cards

**Credit cards** has the card bills paid from your bank accounts: the total for the dates you choose, a bar for each month by card or by person, then **Cards** and **Payments** as two parts. Press a payment to see what the bank wrote, or to change its category.

- **Which card:** the bank's text can name the card's bank and its last four digits. Payments that name both are one card, whoever paid. The others stay together for each person, and the card says what isn't known. A bill paid through CRED never says which card it was for.
- **Not known yet:** what was bought, what is still owed, the limit and the due date. Bank statements don't have them, and Chavanni can't read card statements yet.
- A month without a statement shows —, not ₹0. The total says so when an account has no statement for a month or more.
- Cards not paid in the chosen dates are in one line under the others.

### Insurance

**Insurance** has every payment to and from insurers in your bank statements. **Premiums a year** is the same figure as Insurance in Recurring. Its parts are **Policies**, **Claims**, **Payments** and **Entered by hand**. Filter any of the first three by type (**Health**, **Car**, **Term**, **LIC**), and **Payments** also by **Premiums**, **Claims** or **Maturity**; **Payments** has its own dates, and a row opens the bank payment it came from.

- **Policies** are told apart by insurer, amount and time of year. One that can't be counted yet says why, and a policy with one payment counts once you say how often it is paid. If two were joined, open **Details** and use **Two policies?** to say which premiums belong to the other one. A premium that was due and isn't in the bank says **no payment found**, unless you said it was paid.
- **Needs a type** has insurers that sell more than one kind of cover. Say it once for everything with that insurer, or one at a time.
- **Paid by insurers** is a category of its own in Bank, for claims, maturity money and premiums given back. It is in neither money in nor money out there, and is never taken off premiums or medical spending. Without a word from the bank, money from a general insurer is shown as **Reimbursement received**; open it to say what it was.
- **Claims** keeps what you asked an insurer for: who, what for, the day, the amount and where it stands. Link the bank payments that answered it, one or several, to see what was claimed, received and is still to come. Payments that may belong to a claim are suggested and counted only once you link them. A payment without a claim can record its own when you open it.
- **Entered by hand** is for premiums paid by card or from an account without statements here. They count in Recurring too. Choose **Once, or for several years** for one that isn't a yearly cost. If the same premium turns up in a bank statement within 10 days, only the bank's counts.
- **Policy papers** are read outside Chavanni, by you or an assistant you use, and saved with `chavanni insurance import` ([format](cli-and-mcp.md#policy-file)). The policy then shows the person insured and who pays, its cover, key facts and documents, each with **View page**. **Points to watch** come from that reading, with its date and author; Chavanni judges nothing itself, and it isn't professional advice. For a policy that has matured, **Received less premiums** is shown only when every premium is known, from the papers or the bank; otherwise the missing years are named. Once the last premium is paid, or the policy has matured, it no longer counts here or in Recurring, but stays on the page with its cover; only the policy itself can say so, not a proposal. Policy numbers are never saved beyond their last four characters, but the PDFs themselves are kept unchanged.

## Bank

**Bank** reads bank statements to show where money came from and where it went. [Reconcile](#quality-and-reconcile) uses them to check that every investment has its bank payment. It never changes your ledger, returns or tax. The newest balance of each account counts toward net worth, but not toward invested, gain, XIRR or TWR.

- **Find a transaction**, at the top of every view, answers "why was this payment made?". Paste a reference number (part of it, spaces and leading zeros are fine) or a whole line from a statement, or type a name, an amount (`1,50,000`, `1.5 lakh`), a date (`05/08/25`, `5 Aug 2025`), or a mix such as `sample fund 2000 19 sep`. You get one line for each bank row, newest first, with the total above. Open a line, or move with `↑`/`↓` and press `Enter`, to see what the payment was for, the matched investment or the other side of a transfer, why it has its category, and its file and row, with **View original**. Payments that share their investments are bracketed, with the investments listed once; if they are equal, it says each is for one of them, as nothing tells which. If nothing fits every word, the closest are shown and named so. Investments with no bank payment are found too, with the statement that is missing. If a person is chosen, only their accounts are searched, with a button to show the others. The quick search (`⌘/Ctrl+K`) can start the same search.
- The totals at the top cover the period you choose beside the title: the latest month that every account has a statement for, this or last month, a financial year, everything, or your own dates. **Money in** and **Money out** leave out your own investments, payments you file as **Property** (towards buying a home or land), money you file as **Borrowed** or **Loan repayment**, transfers within the family and payments that came back; **Not counted above** says how much. Beside them is a chart of each month, also as a table. Under them the page has five parts: **Where it went**, **Needs a category**, **Family transfers**, **Transactions** and **Accounts**. In **Where it went**, **Needs attention** lists what to look at in Reconcile, payments without a category and accounts with missing statements, and a ring shows where the money went. Changes compare with the period of the same length before, using only accounts with statements for both. Press a category to see its payments, or a month to choose it. A month marked `*` has a statement missing.
- **Add a note** on any payment, with a category or without: open it in **Transactions** or in what you found, or see it in **Needs a category**. The note stays beside the bank's own text with the day you wrote it, and **Find a transaction** and the quick search find its words. If it reads as another category, that is offered under the note; nothing is filed until you press **Use it**. On a loan to a friend the same form asks whose it was.
- **Split**, beside the category of a payment, tells it apart into two or more parts, each with an amount, a category of its own and a note if you like. The last amount you leave empty takes what is left, and the parts must come to exactly the payment. Every figure by category then counts the parts: totals and months, **Recurring**, **Credit cards**, **Insurance**, **Loans**, **Tax returns** and searches. With a category chosen in **Transactions**, the total above has only that part. The bank's row, its amount and its balance stay as they are, and investments and family transfers are still matched by the whole payment; one that is already matched, or has its other side here, can't be split. **Remove split** brings back the category it had before.
- **Needs a category** gathers payments without a category by payee, largest first, from every month. One choice files the whole group. **Always do this for this payee** also covers their other and later payments; it's off until you tick it. A suggestion says why, and does nothing until you choose it. **Undo** works until Chavanni restarts.
- **Loans:** money you lent to friends, borrowed or repaid is on the [Loans](#loans) page. File a loan you took as **Borrowed**, and its EMIs and what you pay back as **Loan repayment**: the whole payment, as the bank doesn't say how much of it is interest. An EMI that goes on counts in **Recurring**.
- **House help** is for a cook, cleaner or other staff. In **Recurring** each person is one item, with advances and extras in its average.
- **Transactions** lists every bank row by day, with filters for account, category, amount and whether it's matched. Open one to see the same details as in the search.
- **Accounts** shows each account's last balance with the shape of up to a year of balances, a link to its transactions, the dates its statements cover, which dates to download, and whether opening balance plus money in less money out is the closing balance. To add statements, use **Import & export → Bank & tax papers**. It takes Excel (`.xlsx`, `.xls`) or CSV statements from HDFC Bank, SBI, Axis Bank or ICICI Bank, or a Zerodha equity funds statement. Every row's balance must follow from the one before it (ICICI Bank can print one day's rows out of order, so they are put in the order its balances prove), the bank's own totals must match, and the opening balance must carry on from the last saved statement. If one check fails, nothing from that file is saved and the message names the row. Columns you added yourself are ignored. Importing the same or an overlapping file adds only new rows.
- **Categories** are worked out in this order: your split, your choice, your rule for the payee, a payment that came back, a transfer within the family, a matched investment, then well-known merchants and banking terms, and refunds. Anything else under ₹1,000, in or out, is **Miscellaneous**; ₹1,000 or more is **Needs a category**.
- **Family transfers** aren't money in or out. Both sides cancel out for the whole family, and show when you choose one person. Choose the person at the top of the page, as elsewhere; on **Bank** and **Reconcile** that list also has each HUF with a bank account, which is a taxpayer of its own. Until you add its PAN it shows **PAN not added** and is listed only there. Choose it, then **Add PAN**; Chavanni then asks whether that PAN is this HUF's, and moves its bank accounts to it only if you say yes. You can undo that. Tax figures aren't right for a HUF, as the rules are written for individuals. If the other person's statement isn't imported, the row says the other side isn't seen. A transfer whose payment says rent is still a family transfer here, but **Tax returns** counts it as rent received. If the bank spells a relative's name differently, choose **Change category** and say who it is.
- **Rent within the family** stays a family transfer, so it isn't spending or income, but one person pays rent and the other receives it for tax. Chavanni knows it by the word rent on the payment. Otherwise open the payment and choose **Rent for tax**, or **Every payment…** for all from that person to the other from a date on, with an end date and an exact amount if you like. Both sides follow. **Tax → Tax returns** adds it up by person and financial year, names months without a payment, and uses it as the receiver's rent. It counts in the year it was paid, also when it is for other months.
- **Lent to friends:** money that went to someone and came back is suggested as a loan, and counts as one only after you confirm it.

Bank data is in the same database, so its backups include it; the ledger CSV export doesn't. If you rebuild the database from your files, keep your categories, rules, links and loan answers with [`chavanni bank-choices`](cli-and-mcp.md). Account numbers are saved only as a keyed hash and the last four digits. The bank's text for each payment is saved as printed, and long numbers in it are masked on screen, except in **Find a transaction**, which shows them in full, for you to compare, unless privacy mode is on.

## Summary and look-through

- **Summary** starts with net worth, the gain on what you hold and your yearly return (XIRR), beside one chart: **Value** over time, **vs** the indexes, or **By year**. Under them are three parts. **What you own** (see below) is a ring with a card for every part; **Show as table** gives the same figures in rows. **Money in and out** has the realized profit and loss and the money put in, beside a chart of money **In and out** (from your investment records, not your bank statements), **By month** or **By year** and as **In / Out** or **Net**, or of **Realized profit** by year. **More** has the other cards, such as company sizes and sectors. For one person's figures, choose that person in the sidebar.
- **Net worth** is your holdings, dollar cash at US brokers, cash in hand and the money in your bank accounts, less your [loans](#loans).
  - **Bank balances** are the last ones your statements print. **What you own → Asset type → Liquid** lists each with its date. A balance more than 35 days old still counts, and is marked old. An account without a statement shows — and isn't counted.
  - **Transfers after an old balance:** if family transfers left or reached an account after its newest statement, the mark beside the change in a day, under the figure, names whose it is, with what left and what reached it. Other money may have moved too, so the real balance isn't known and net worth isn't changed. It can be too high by at most the old balance, unless the account was overdrawn. Import a newer statement to settle it.
  - **A HUF's** money is in the family's net worth, on a line of its own, and in no person's until you add its PAN.
  - **The chart** counts an account from the first day of its first statement. The line steps up there, with a dot and a note naming the account, because the money was already yours: it isn't a gain. Between statements the last balance stays.
  - Of the asset filters, only **Cash** counts bank money.
- **Growth in this period (TWR)**, under the chart, names what it has from a longer time. Something without a price feed, such as a PMS or physical gold, is worth what you last entered, so its change shows on the day you enter a new value.
- **What you own**, on Summary, adds up the same money by **Investment type** or by **Asset type**; press either to change it. Both come to your assets before loans. Point at a part of a ring for its name, value and share; press it, or a card's name, to open it.
  - **Investment type** is how you hold it: mutual funds (liquid and debt ones too), Indian stocks & ETFs, gold & silver in any form, US stocks & ETFs, PMS, RSUs, ESOPs, EPF, PPF, NPS, fixed and recurring deposits, property, bank accounts, the US wallet, cash in hand and **Other**. It opens to the assets in it, then each person's part, or one person's holdings. When some costs aren't known, a line under the gain says how much value it leaves out.
  - **Asset type** is what it is. Gold in a fund, in an ETF and in a locker is one **Gold**, which opens to how much is held each way, with the holdings under each. **Retirement** is EPF, PPF and every NPS scheme. **Debt** is deposits, debt funds and government bonds. **Liquid** is bank money, the US wallet, cash in hand and overnight, liquid and money market funds. US shares and overseas funds are **International equity**.
  - Funds aren't looked through: each counts whole. Hybrid, multi-asset and retirement or children's funds are **Mixed funds**. **Mix not known** has what can't be told, such as a PMS, ESOPs or a fund without a category, and says why for each.
  - **Liquid** opens to **Cash** (bank accounts, US wallet and cash in hand, each with its amount) and **Liquid mutual funds**, with each account, wallet and fund under them. A bank balance is the closing balance on that account's newest statement, with its date. Old ones are marked and still counted. An account without a statement shows `—`, and so does a US wallet that isn't complete, with what's missing. A HUF's account is under the HUF's name until you add its PAN.
- **Cash**, in the asset filter, shows bank accounts, the US wallet and cash in hand with their total.
  - **Cash in hand** is money you keep outside a bank. Press **Add cash in hand**, choose the person, and enter all the cash there is and the day. When it changes, press **New amount**: that adds an entry, and the earlier ones stay under **Holdings → Ledger events**, where you can delete a wrong one. Enter 0 when it is gone.
  - It counts in net worth only, never as an investment, income, a return or for tax. An asset you had added by hand in rupees with "cash" in its name counts this way too.
  - **Cash in and out** is a jar for notes and coins only: bank accounts and the US wallet are never in it. All that came in goes into one pool and all that went out comes from it, so no source is matched to a use unless you say so. The jar is for the whole family and all years; the person and years you choose change only the streams and the list.
    - Load the entries from a file with [`chavanni cash load`](cli-and-mcp.md#cash-file). Press a stream to see its entries, and an entry to see its proof: a bank statement, a record in the app, or your word.
    - Once you have entered cash in hand, what the entries can't explain up to that day is drawn as a dashed **Unknown source** or **Unknown use**. It is worked out, never saved, so it shrinks as you add entries. At zero the jar is closed.
    - If cash went straight from a source to a use, such as a loan that paid for a house, open either entry and press **Went directly to…** or **Came directly from…**. That amount is drawn past the jar and is in neither its totals nor its running balance. What is unknown and what is in hand stay the same.
    - An entry without a date counts in the total, but in no year and no running balance. An amount that isn't known shows `—` and is in no total.
    - Bank withdrawals of up to ₹10,000 are assumed to be daily spending, in and straight out, and change nothing. For a larger one, or cash paid into a bank, press **Count as cash in** (or out), or **Don't track** with a reason.
    - The jar never changes net worth. Only the cash in hand you enter counts there.
- **Each jeweller** whose invoices you loaded has a card under its own name in **Holdings → Metals** and **Gold**, above the holdings. It has the total you paid, how much of it went to gold, stones, making charge and tax, with the share of each, and the gold in grams of 22 carat.
  - **Gold worth now** is the value of the holding. **Everything paid** compares it with the whole price, so stones, making charge and tax count as lost; its XIRR is the holding's. **Gold only** compares it with what the gold alone cost.
  - The latest five purchases are listed; **Show all** has the others. In each row the weight times the rate printed for that purity is the gold value, and with stones, making charge (after discount) and 3% tax it comes to the total. Tax includes the paisa or two a jeweller rounds off. The last column is the gold as grams of 22 carat, where 18 carat counts as 18/22. An invoice whose printed figures miss this by more than 5 paise is named. Load the invoices with [`chavanni jewellery load`](cli-and-mcp.md#jewellery-file).
  - **Scheme payments** sets the monthly scheme money each purchase used beside the instalments your bank shows since the purchase before. Invoices up to 7 days apart are one purchase. Under each purchase is how the rest was paid, such as in cash or by card. If you said that a part was paid in another way than the invoice prints, that is what counts, and the opened purchase names both. A difference in red wasn't found in the bank; a note marked **Not proven** is only what may explain it.
  - The gold counts in net worth through its own holding, which you add with all you paid as its cost. A warning says when its grams or cost aren't those of the invoices, and then no gain is shown.
- **To do** is the first entry in the menu and the one list of what to act on. It has every step under **Recommendations** in `PLANNING.md` and every question that waits for one of you (`Status: Needs` and a name), see [Answers](#answers).
  - **Order:** pinned rows first, then **Now** (overdue, or due within 7 days), **This month** (within 31 days), **Later** and **No date**. In each, `Must` comes before `Should` before `Could`, then the earliest date. The number beside **To do** in the menu counts **Now**.
  - **A row** is one line: the days left (red when overdue, amber within 7 days), what to do, who, and a link to the page it belongs to. Click it for the why and the date.
  - **Triage:** **Done**, **Later** (a week, a month, or a day you choose; the row comes back on that day), **Not needed** and **Pin**. Each shows **Undo** at once, and **Done and put off** at the bottom lists them with **Bring back**. Rows you marked done, not needed or put off also leave the **To do and answers** card on their own page.
  - **Whose:** when the plan names more than one person, show everyone's rows or one person's. A step for several people shows for each. This browser remembers the choice.
  - What you mark is saved on the server, so it is the same in every browser, and `chavanni bank-choices` keeps it in its file.
  - **From the app**, below, is what Chavanni itself found for the person chosen in the sidebar: missing prices, rates and costs, old prices and statements, units that don't match a statement, an incomplete US wallet, bank payments without a match or a category, bank accounts with missing statements or balances that don't add up, and fixed deposits due within 90 days. Each links to where you fix it. **Worth knowing** opens notes such as a large holding, Regular plans or tax-free gains left this year; dismiss one, or snooze it for 14 days. Items waiting in the **Inbox** are only linked, as the Inbox has its own count.
- **Show original screen**, at the top of Summary and in **Quick jump**, switches the whole app, sidebar included, to Chavanni's original screens, and **Show new screens**, at the top there, switches back. Your browser remembers the choice. The original screens always show rupees, count bank money and dollar cash at US brokers in net worth, and leave trades made there out of the monthly cashflows.
- **Original Summary**, with the same figures as Summary: net worth, invested capital, unrealized P&L, **Portfolio TWR** against **Nifty 50 TRI** (shown as percentage points), **XIRR · your money**, asset/market-cap mix, and freshness notes. Proactive notes flag look-through coverage, Regular-plan funds, tax-harvesting room, and lots approaching long-term treatment; snoozed notes reappear if the issue changes or grows.
- **Realized profit and loss** and **Money put in**, near the top of Summary and of a type's **Performance**, give the totals; **Details** opens the full card under **More**.
  - **Realized profit** is the lifetime figure, with this financial year's under it.
  - **Money put in** adds mutual fund purchases and US bank deposits, split into SIP and lump sum. It includes money since withdrawn or units sold, so it differs from **Invested Capital**, the cost of what you still hold. US purchases aren't added, as the deposits paid for them; anyone with US purchases and no saved deposits is named as not included. Indian shares and ETFs, NPS and other purchases aren't counted.
- **SIP and lump sum**, on Summary under **More**, splits what each person paid into mutual funds, stamp duty included and also for units sold since. A purchase counts as a SIP when the statement says so, or when the same person put the same amount (to the nearest ₹10) into the same fund on at least three dates no more than 38 days apart. The second kind is an estimate, and the card says how much it is. Gold and silver funds are counted, and the card says how much went into them. Switches, reinvested dividends, transfers and opening balances aren't new money and are left out.
- **US deposits**, in the same card, are bank transfers to a US broker, in rupees paid (GST included) and dollars received. They are kept in the database, so its backups include them; the ledger CSV export doesn't. There is no screen for adding them yet. They show under **All** and **US stocks**, count in **Money put in**, and aren't added to net worth themselves: the shares and dollar cash they bought are. A deposit not saved as SIP or lump sum is judged like a fund purchase, by equal amounts to the same broker. Each deposit's bank rate also sets the rupee cost of that person's dollar transactions until their next deposit; tax and current values don't use it.
- **US wallet**, in Holdings under **US stocks → Money sent** and on the wallet's own row, is the dollar cash each person has at a US broker: deposits, sales, interest and dividends after tax withheld, less purchases, fees and withdrawals. Open a person to see these parts and the dated statement. It's worked out from your saved deposits and imported files, so it's only as recent as the last entry shown. Vested RSUs, ESPP purchases, transfers, bonuses, splits and reinvested dividends don't change it. Someone with no saved deposits has no wallet.
  - It counts toward net worth in the **Cash** row and in Holdings, at the latest exchange rate. The **US stocks** filter shows the card, but its totals leave it out.
  - Under **All**, invested, gain, XIRR and TWR count your US shares and dollar cash as one account, in rupees. Money goes in when it leaves your bank (GST and charges included; TCS not, because you claim it back as tax paid) and comes out when it reaches your bank. The cash costs what its dollars cost you on average, so it gains or loses as the rate moves. In dollars, cash has no gain. Its XIRR also has the gain or loss on dollars already spent, which the **Cash** card names. A wallet with something missing stays out of returns.
  - Dollar cash entered by hand at the same broker (a custom USD asset with "cash" in its name) stops counting; you can delete it.
  - If the balance falls below zero, an amount isn't known, or no account matches the broker's name in the saved deposits, the card says what's missing. Net worth then leaves the wallet out and is marked incomplete, and cash entered by hand still counts.
- **US stocks** and **India stocks**, in Holdings, also have **Money sent**, **Dividends** and **Fees**. Each has one main figure, a chart, and a table with the same groups as the chart. Press a row to open it, and the **?** beside the figure for how it is worked out. A view without data isn't listed, and the address keeps your place.
- **Holdings**, on those two pages, draws each stock's share as a **Pie** or **Bars**. Every table of holdings has units, average price, price, what you invested, value, gain, XIRR and share in the row; open one for when it was updated and each person's part. A row shows its own date only when it differs from the one above the table.
- **Money sent** is what you sent to your US broker, by **Year**, **Person** or **Type** (SIP or lump sum). **Withdrawn** is all that left your bank. Less **TCS** and **GST** it is what was **Received** in rupees and turned into **Dollars**. A row opens to its SIPs and lump sums, and each of those to its transfers and their bank payments. The **Rate** is what a dollar cost you: all the rupees divided by all the dollars, with GST in it and TCS left out, as TCS is income tax paid ahead. The rate before GST is in the open row. If your records leave TCS blank, it is ₹0 when the other figures add up to the withdrawal, and otherwise not known. A transfer counts as a SIP when your records say so, or by equal amounts at regular dates. HDFC Bank's amounts don't include GST, so it is added; other banks' do. On a phone, TCS, GST and Received are in the open row. Money sent back is listed apart.
- **Dividends**, in the same place, shows what was paid before tax, the tax withheld and what arrived, by **Month**, **Year**, **Person** or **Stock**. The average a month divides the total by the calendar months in the range, from your first dividend at the earliest, with this month and months that had none. The average a year is 12 times that, and needs 12 months. Where a record doesn't give the tax, tax and received show —.
- **Fees**, in the same place, shows fees on buying and selling by **Year** or **Person**, and as a part of the amount traded. Zerodha's tradebook has no fees, so those trades show —. With Zerodha's funds statement imported in **Bank**, its total charges for all the statement's days show too, but can't be split by year.
- **Realized profit and loss**, on Summary under **More**, is what sales and withdrawals brought in after charges (Zerodha's tradebook has none, so those figures say **before charges**), plus dividends and interest paid out, less what it cost with purchase charges, oldest units first. **Holdings → Closed** takes its profit from the same calculation, so the two agree. It shows a lifetime figure and each financial year with a sale, by asset class, by person, and under **By holding** down to each sale and payment. US holdings show dollars, or rupees when you switch to them; the rupee figures of both the purchase and the sale use the same rates as the rest of that person's dollar transactions.
  - It is profit before tax, not the taxable gain on the **Tax** page. No holding period, 31-Jan-2018 value, bonus-stripping or month-end-rate rule changes it, and it includes foreign ETFs, which Tax leaves for you to work out.
  - Sales, redemptions, matured gold bonds and switches to another fund count; the new fund starts at the switch value. Transfers, gifts, fund mergers and NPS charges don't. After a gift, the receiver's sale needs the cost entered on the units received.
  - Interest added to a fixed deposit, EPF or PPF counts when it is withdrawn: a withdrawal of half the balance takes out half of what you paid in, and the rest of it is profit. Until then it is in the unrealized gain. What a property investment paid out counts on the day its money came back, once it is closed, so a shorter period shows the same result as its whole life. Dividends and interest by year are under **Income**. Securities transaction tax isn't taken off; when some is recorded, the card says how much.
  - A sale whose cost, price or exchange rate isn't known is counted as unknown, with the reason, and is in no sum. If only some of its units are unknown, the others still count.
- **Monthly Cashflows** counts money going in and out. A switch between funds is both, and a note says how much that was. For each person with saved US deposits, it shows the rupees they sent, in the month they sent them, instead of their US purchases, sales, dividends and broker cash. A saved withdrawal shows as money out, in the rupees that reached the bank. With one asset type selected, neither their deposits nor their US trades are counted. If the saved list is damaged, no US trades or deposits are counted and the chart says what's wrong. XIRR and TWR still use the trades.
- **Look-through:** under the coverage figures it has four parts, **Companies**, **Sectors and size**, **Funds** and **Not covered**. It combines direct shares with ETF/mutual-fund disclosures to show company exposure by ISIN (expand any company row for the exact amount held directly and through each fund or ETF), each covered fund or ETF's top holdings and sector mix (expand any row in **Fund & ETF look-through**), effective stock count (`1 / Σw²`), top-10 concentration, pairwise fund and ETF overlap (using SEBI's Feb-2026 mutual-fund formula `Σ min(wA, wB)`, hedged equity excluded; viewable as a matrix or ranked **Top pairs**), and sector/market-cap splits. The original screens also have a Direct vs Regular plan audit: the yearly extra cost of each Regular plan from published expense ratios.
- Coverage includes only what a disclosure actually lists: base is shares, ETFs, and funds at market value; SGB, EPF, PPF, bonds (also ones your broker lists as shares), and other assets are left out. Partial disclosure stays uncovered rather than being called cash or debt. Uncovered holdings are listed with a reason (`no_disclosure`, `disclosure_stale`, `not_equity`, `unknown_class`, `partial_disclosure`, `price_missing`, and so on).

## Tax

The **Tax** screen is per person and financial year, with three tabs, a fourth for foreign shares, and [Tax returns](#tax-returns):

- The tab you choose in **Tax** is kept in the address and remembered.
- **Realized gains:** FIFO gains by section and rate (equity LTCG/STCG, specified funds, other assets) with grandfathering at 31 Jan 2018 and the 23 July 2024 rate split. Incomplete sales are listed separately with what is missing. The Schedule 112A CSV is downloadable from this tab.
- **Tax harvesting:** gain and loss options to discuss, with offsetting and exemption headroom. Restricted or unverified items say why. Mutual fund options show the fund's published exit-load terms, which the estimate doesn't include. Nothing is written to the ledger until you record a sale.
- **Dividends & Interest:** dividend and interest income by the five Form ITR-2 periods, including EPF/PPF interest rules and years not yet covered by a checked form.
  - **Dividends announced on shares you held** lists dividends from NSE's daily files, for shares you held the day before the ex-date. It isn't limited to the chosen year. When the money arrives, enter the date received, change the amount before TDS if needed, and add one or several at once. A final dividend may still need shareholder approval, so don't add it early.
  - Rows already in your ledger are marked **Recorded** and hidden. **Possibly recorded** shows the dividend that may be the same one, and asks you to confirm before adding another. You can dismiss a row and bring it back.
  - `—` means the units or the amount aren't certain, and the row says why. A demat statement dated after the ex-date, for example, doesn't show what you held before it.
  - The list starts from the first daily file read after you update, and shows that date. It leaves out fund IDCW, REITs and InvITs, foreign shares, and shares listed only on BSE.
- **Foreign assets:** shown when the person has foreign activity in the financial year or in the calendar year that Schedule FA covers. It has Schedule FA table A3, by calendar year, and foreign dividends and tax by country for Form 67, or Form 44 from FY 2026-27. What's missing is listed. **Get missing prices** asks Yahoo Finance for them, including for shares you've sold. Everything here is marked **Not verified**; see [the rules](tax-rules.md#schedule-fa-and-foreign-tax-worksheets).

With foreign shares, the screen asks whether the person was resident and ordinarily resident in India that year. Foreign gains, dividends and Schedule FA figures are left out until you answer **Yes**, and each year is answered on its own. [Which of them are worked out](tax-rules.md#foreign-shares-and-dividends) is in the tax rules.

**Tax pack**, in **Import & export → Export**, creates one zip for the selected PAN and FY: a printable `summary.html`, gains and Schedule 112A CSVs, income and dividend CSVs, sales left out, accounts/statements, rules, and tax totals. It downloads even when incomplete, and names missing items and unverified figures on the cover. When the year has them, it also has `foreign_sales.csv`, `foreign_dividends.csv`, `schedule_fa.csv` and `foreign_tax.csv`.

The screen permanently shows the rules-checked date and: *"Estimate, not tax advice. Rules checked against published sources on <date>. Not reviewed by a tax professional."* The estimate leaves out surcharge, cess, slab-dependent gains, loss carry-forward, and some other adjustments unless stated. Chavanni does not file returns, connect to brokers, or execute trades.

See [Tax rules](tax-rules.md) and [Tax examples](tax-examples.md).

### Tax returns

**Tax returns** in **Tax** shows, for each person and year, what was filed and what the tax department has. To add documents, run `chavanni tax-documents import <folder>` to see what it finds, then the same with `--apply` to save it. It reads every PDF in the folder: Form 26AS, AIS, TIS, ITR acknowledgments (ITR-V) and the tax computations CompuTax prints. The person and the year come from the document, not its name, and running it again adds nothing twice. These documents never change your holdings, net worth or tax estimate.

- **Which version was filed:** the computation with the same total income, tax and refund as the acknowledgment. Without an acknowledgment, the computation's figures are taken as filed and the year says **Acknowledgment missing** until you import it. If several computations differ and the next year's doesn't tell which was filed, or it names a return that isn't here, it adds **version not known**. A year with neither paper says **Not known if filed**.
- **Regime:** old or new, as printed on the computation of that version. An acknowledgment doesn't say which, so without a computation it shows "—". A short note says when the computation may not be what was filed, or when another one uses the other regime.
- **Year on year:** a bar chart of total income, taxable income and tax. For the family it stacks one of them by person. A year that isn't known is a gap.
- **By person or by year:** choose what each table is for. **Family (All PANs)** has the choice.
- **Total income** is everything earned, before exemptions and deductions, from the tax computation: salary before HRA and other exempt parts, the year's rent, business income, capital gains, and interest and dividends. The computation's own "Gross Total Income" is smaller, as exempt salary, the standard deduction and 30% of rent are already taken off. Open a year to see each step. **Taxable income** is after them, and is what the return itself calls "Total income".
- **At filing:** the refund, the extra tax paid with the return, or what was still to pay. An acknowledgment is made after that payment, so the extra tax is its taxes paid less the tax deducted (TDS and TCS) and advance tax on the computation. Open the year for the steps, and for the bank payment when one has exactly that amount within a week of filing. "—" says which paper is missing.
- **Side by side:** open a year to see the tax department's figure, the return's, and Chavanni's own from investments and bank statements. **Return is lower** marks income the department lists that the return has less of. Chavanni gives a reason only when another figure explains the amount; ask your CA about the rest.
- **Doesn't add up:** each document is added up again as it is read, and a line that doesn't come to what is printed is named with its page.
- **A HUF, or anyone whose PAN isn't in Chavanni,** is listed under the name on the document until you add the PAN. Its PAN isn't saved anywhere but in the original file.

A PDF that needs a password, or is a scan without text, is listed as not read.

## Settings

- **General:** choose a theme and light, dark or system mode, and restore dismissed or snoozed margin notes.
- **Family & PANs:** add or rename PANs, choose the primary PAN, manage account ownership, and link broker accounts to a demat or (per fund) to a folio, or mark them separate.
- **Sync & Backups:** per-feed schedules and enable/disable controls, staleness thresholds (see [Configuration](operations.md#configuration-configtoml) for `config.toml` precedence), per-holding price lookups, exchange rates, backup and restore, second backup folder (with optional encryption), encrypted full backup download, whether to keep original statements, and ignored instruments.
- **Extensions:** manage the built-in corporate-action proposer, bundled and custom broker recipes, and sandboxed WASM plugins.
- **Security & Secrets:** passkeys, recovery key regeneration, active sessions, and encrypted secrets (saved CAS passwords).
- **Connected apps & AI:** create, pause, and revoke scoped Bearer tokens (default 365-day expiry, optional PAN limits) for REST and MCP clients, configure opt-in CAS auto-apply, and copy local stdio client configuration.

### Answers

**Answers** in the menu shows the questions in your own planning notes and what was answered. The switch at the top counts and shows one part at a time: **Waiting for you** (`Needs` and a name), **For the CA or adviser**, and **Answered**, where a partly answered question is marked **Partly**. It opens on **Waiting for you** when anything waits, otherwise on **Answered**. Each row has its status as a shape, a colour and a word, the question, and the short answer; click it for the next step, the details and the sources. **Topic** keeps one category, and the search box finds words in questions and answers. What to do is on **To do**.

The page only reads the file `PLANNING.md` in the data folder, beside the ledger, so edit it with any text editor and reload. PANs in it are masked, and privacy mode hides amounts written with `₹`, `$`, `Rs` or `INR`, or as lakh and crore.

Each page also shows its own part of the plan, in one slim **To do and answers** row under its main figures: the step that is due first with the days left, a button such as **4 to do** that opens all the steps still to do for that page, the earliest first, and **Questions and answers** to open its questions there. **All to do** opens **To do**. A page with nothing in the plan shows no card. In **Holdings**, an asset type with questions in the plan has a **Review** tab with their answers, those about that type first and the first one open. The days are counted from today's date in India.

```markdown
# Financial planning
Updated: 2027-01-01
One line about the plan.

## Recommendations
| Key | Level | Do | Who | By | Page | Why |
| --- | --- | --- | --- | --- | --- | --- |
| will | Must | [x] Write a will | Asha and Ravi | 2027-01-15 | | Two accounts have no nominee |
| cover | Should | Raise the term cover | Ravi | 2027-02-28 | insurance | Cover is 4 times income |

## Insurance
Page: insurance
### Is the term cover enough?
Status: Needs Asha
Page: insurance, loans
**No. Cover is 4 times income; the usual rule is 10 to 15 times.**

Details: paragraphs, `- ` lists, tables and links such as [the insurer](https://example.com).

Next: Ask two insurers for quotes
```

- **Recommendations** is a table with a `Do` column, or a list of `- [ ]` and `- [x]` lines. `[x]` marks a step as done.
- **`Key`** is a short name of your own for a step, such as `gst`. What you mark on **To do** is saved under it, so you can reword the step and keep its state. It is never shown. Without one the key is made from the step's words, and rewording the step then starts it afresh. A question goes by its title. When a step settles a question, give the question a `Key:` line with the step's key beside `Status:`, and **To do** lists the step only.
- **`Level`** is `Must`, `Should` or `Could`, and `Should` when left out.
- **`Who`** may name several people, with commas, `and` or `&`.
- **`##`** starts a category and **`###`** a question.
- **`Page:`** says which other pages show it too, with one name or several after commas: `tax`, `loans`, `bank`, `recurring`, `insurance`, `cards`, `summary`, and for the asset types of Holdings `mutual funds`, `us stocks`, `india stocks`, `metals` (also shown under Gold and Silver), `pms`, `fixed`, `cash`, `property`, `epf`, `ppf`, `nps`, or `retirement` for the last three. `credit cards`, `mfs`, `mutual fund`, `deposits` and `fixed deposits` work too, and capitals don't matter. Under a `##` category it is for all its questions. In a question, beside `Status:`, it replaces the category's. A step gets it from a `Page` column. The line is optional, and a name that is none of these is shown as written on this page only.
- **`By`** counts days only when it is a date written like `2027-03-15`. Anything else is shown as written.
- **`Status:`** is the first line of a question: `Answered`, `Partly answered`, `Needs` and a name, `For the CA` or `For an adviser`. Any other status is shown as written.
- **The short answer** is the next line, in bold. **`Next:`** is the last line. Everything between them is the details.
- Each line is its own paragraph. Only `https://` links open, in a new tab. Anything else, HTML included, is shown as the text you wrote.

**Exchange rates:** foreign shares use State Bank of India's TT buying rate for US dollars, downloaded once you have a foreign trade. Under **Settings → Sync & Backups → Exchange Rates (USD → INR)** you can check the rate for a date, or type one by hand, which replaces SBI's for that date. A day with no rate uses one from up to 7 days before. For tax, if SBI's published rates don't reach the day, because it is before their first or after their latest, type the rate for the exact date the app asks for, such as a month-end.

**Appearance:** pick one of seven themes (Passbook, Graphite, Quartz, Glaze, Lime, Sodium, High contrast) and light, dark or system from **Settings → General**, the Theme button in the sidebar (on a phone, under **More**), or the command palette. The choice is kept in this browser; see [Design system](design-system.md#themes).
