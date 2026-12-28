"""Who investment money goes to: fund houses, share brokers, US platforms and deposits.

To add a provider, add a line to `PROVIDERS`. Its bank payments are then recognised and it gets its
own line on Reconcile. Its records come from the ledger, the saved broker deposits, or a funds
statement: a new statement layout is one more reader in `intake.READERS`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from chavanni.core.bank.categories import (
    BROKER,
    DEPOSITS,
    DIVIDENDS,
    MUTUAL_FUNDS,
    OTHER_INVESTMENT,
    US,
)


@dataclass(frozen=True, slots=True)
class Provider:
    name: str
    # The kinds of record its payments can match, the likeliest first.
    channels: tuple[str, ...]
    # How the bank names it.
    pattern: re.Pattern[str]
    # A company that also lends. A payment may be a loan's, so only a record of a deposit with this
    # company, or the person's own choice, makes it an investment.
    also_lends: bool = False


def _provider(
    name: str, channels: tuple[str, ...], pattern: str, *, also_lends: bool = False
) -> Provider:
    return Provider(name, channels, re.compile(pattern, re.IGNORECASE), also_lends)


# The names of kinds with no company of their own, and of anything a person marks by hand.
MUTUAL_FUND_NAME = "Mutual funds"
DEPOSIT_NAME = "Deposits and savings schemes"
DIVIDEND_NAME = "Dividends"
OTHER_NAME = "Other investments"

PROVIDERS = (
    _provider(
        DEPOSIT_NAME, (DEPOSITS,),
        r"^[FR]D THROUGH|^[FR]D BOOKED|\b[RF]D INSTALL?MENT|^MATURED [RF]D|AUTO[_ ]REDE(?:EM|MPTION)"
        r"|^[RF]D CLOSURE"
        # ICICI Bank, with its iWish savings goals.
        r"|^TO RD AC NO|^TRF TO FD NO|^DR TRAN FOR FUNDING|^\d{9,} [RF]D CLOS\b|^\d{9,}: CLOSURE PROCEEDS"
        r"|^INF/IWISH|^ACCT CLOSURE"
        # Government savings schemes, but not in what someone typed on a transfer to a person.
        r"|^(?!.*(?:\bUPI\b|\bIMPS|NEFT|RTGS|-TPT-|\d{11,} OF )|FT-)"
        r".*\b(?:SCSS\d*|PPF|SSY|NSC|SUKANYA SAMRIDDHI)\b",
    ),
    _provider("US broker", (US,), r"\bRFX\b.*\bUSD|\d{6}BTT\d+"),
    _provider("Zerodha", (BROKER,), r"ZERODHA"),
    _provider(
        MUTUAL_FUND_NAME, (MUTUAL_FUNDS,),
        r"INDSTOCKS|INDIAN CLEARI|TP ACH INDIAN|NSE CLEARING|BSEINDIACOM|MUTUAL F|MFUTILITY"
        r"|MF ?UTILIT|COMMON REDEMPTION|\bICCL|KUVERA"
        # The clearing corporation's UPI address, for orders on BSE StAR MF.
        r"|BSESTAR|/INDIANCL/"
        # Fund houses as banks cut them short, and as they shorten themselves.
        r"|\bMUTU(?:A|AL)?(?= \d|-|$)|\bNIPPON INDIA\b|\bBANK OF INDIA M\b|\bCANARA ROBECO\b|\bPRUDENTIAL M F\b"
        r"|\bPARAG PARIKH\b|MF REDEMPTION|\bTMF REDEMPTION|\bKMMF REDEMPTION"
        # ICICI Bank's own names for a fund SIP.
        r"|^(?:INE|IPL)/(?:INE/)?S-|^BIL/\d+/SIPG/",
    ),
    # Share trades and margin at ICICI Bank's own broker.
    _provider("ICICI Direct", (BROKER,), r"^EBA/"),
    # INDmoney was INDwealth before; its funds, US account and deposits are paid under either name.
    _provider("INDmoney", (MUTUAL_FUNDS, US, DEPOSITS), r"IND ?WEALTH|INDMONEYMF"),
    _provider("INDmoney", (US, MUTUAL_FUNDS, DEPOSITS), r"IND ?MONEY"),
    _provider("Vested", (US,), r"\bVESTED\b"),
    _provider("Groww", (BROKER, MUTUAL_FUNDS), r"GROWW"),
    _provider("Upstox", (BROKER,), r"UPSTOX"),
    _provider("Angel One", (BROKER,), r"ANGEL ?ONE"),
    _provider("Portfolio management", (OTHER_INVESTMENT,), r"CAPITAL ?MIND|\bPMS\b"),
    _provider("NPS", (OTHER_INVESTMENT,), r"\bNPS TRUST\b"),
    _provider(DIVIDEND_NAME, (DIVIDENDS,), r"^ACH C-|^CEMTEX DEP ACHCR|\bDIV\b|DIVIDEND|FIN ?DIV"),
    # After dividends: a listed company also pays those. The bank may cut the name short.
    _provider("Shriram Finance", (DEPOSITS,), r"\bSHRIRAM FINANCE?\b", also_lends=True),
)


@lru_cache(maxsize=16384)
def provider_in(narration: str) -> Provider | None:
    """The provider a bank payment names, or None when it isn't an investment."""
    return next((p for p in PROVIDERS if p.pattern.search(narration)), None)
