"""Who a payment that may repeat was made to, and what kind of payment it is.

One payee has several spellings: banks cut names after 8, 10 or 20 letters, an insurer is paid through
several apps, and a payment that failed is sent again another way. Only public companies are named here.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import Txn, rule_payee
from chavanni.core.bank.narration import payee_key
from chavanni.core.ledger.models import ZERO

RENT = "rent"
LOAN = "loan"
INSURANCE = "insurance"
BILLS = "bills"
SUBSCRIPTIONS = "subscriptions"
HOUSE_HELP = "house_help"
HELP = "help"
OTHER = "other"
GROUPS = (RENT, LOAN, INSURANCE, BILLS, HOUSE_HELP, SUBSCRIPTIONS, HELP, OTHER)
# What has to be paid whatever happens; the rest could stop.
COMMITTED = frozenset({RENT, LOAN, INSURANCE, BILLS, HOUSE_HELP})
# Paid to a person, who can get other money too.
PEOPLE = (HOUSE_HELP, HELP)

NEVER = frozenset({
    cat.FAMILY, cat.REVERSED, cat.INVESTMENTS, cat.PROPERTY, cat.LENT, "tax", "cash", "card_payment", "bank_charges",
})
# Paid now and then to the same shops. They repeat only when the amount does too.
CASUAL = frozenset({"food", "shopping", "transport", "car", "travel", "medical", "gifts"})

# A payment that failed is made again within this many days, sometimes with a small charge on top.
RETRY_DAYS = 10
RETRY_MAX_SHARE = Decimal("0.02")
# How far apart a premium paid through an app and one paid to the insurer may be: a year and a late one.
INSURER_DAYS = 400


def _re(words: str) -> re.Pattern[str]:
    return re.compile(words, re.IGNORECASE)


_BRANDS = (
    (_re(r"TATA ?AIA|\bTALIC_"), "Tata AIA Life"),
    (_re(r"TATA ?AIG"), "Tata AIG"),
    (_re(r"\bMAX LIFE\b"), "Max Life"),
    (_re(r"HDFC ?LIFE"), "HDFC Life"),
    (_re(r"HDFC ?ERGO"), "HDFC ERGO"),
    (_re(r"SBI ?LIFE"), "SBI Life"),
    (_re(r"ICICI ?PRU"), "ICICI Prudential Life"),
    (_re(r"STAR ?HEALT"), "Star Health"),
    (_re(r"NIVA ?BUPA"), "Niva Bupa"),
    (_re(r"CARE ?HEALTH"), "Care Health"),
    (_re(r"\bABHICL\b|ADITYA ?BIRLA ?HEALTH"), "Aditya Birla Health"),
    (_re(r"\bPMSBY\b"), "PMSBY"),
    (_re(r"\bPMJJBY\b"), "PMJJBY"),
    (_re(r"\bLIC\b|LICPGI|LIC[ ._]?BILL|\bLIC_|LIFEINCORP|\bLIFE INS\w* CORP|(?:^|[-/*])LIFE INS"), "LIC"),
)
_SERVICES = (
    (_re(r"AIRTEL|\bBHARTI AIR"), "Airtel"),
    (_re(r"^JIO|RELIANCE JIO"), "Jio"),
    (_re(r"COUNTRY ?DE(?:L|\b)|\bBEEJAPURI\b"), "Country Delight"),
    (_re(r"^ZEPTO"), "Zepto"),
    (_re(r"^(?:BLINKIT|GROFERS|PAYTM GROFERS)"), "Blinkit"),
    (_re(r"BIG ?BASKET"), "BigBasket"),
    (_re(r"MILK ?BASKET"), "Milkbasket"),
)
# Whose bill it is, from any words on the payment, as an app may have collected it.
_PROVIDERS = (
    (_re(r"AIRTEL|\bBHARTI AIR"), "Airtel"),
    (_re(r"\bJIO(?! ?MART)|\bJIO(?:MOBILITY|FIBER)"), "Jio"),
    (_re(r"VODAFONE|\bVIL\b|^VI$|\bVI (?:POSTPAID|PREPAID|MOBILE|LIMITED)"), "Vi"),
    (_re(r"\bBSNL\b"), "BSNL"),
    (_re(r"\bMTNL\b"), "MTNL"),
    (_re(r"EXCITEL"), "Excitel"),
    (_re(r"ACT ?FIBERNET|ATRIA CONV"), "ACT Fibernet"),
    (_re(r"HATHWAY"), "Hathway"),
    (_re(r"TATA ?PLAY|TATA ?SKY"), "Tata Play"),
    (_re(r"BESCOM"), "BESCOM"),
    (_re(r"\bBSES\b|BSES ?(?:RAJDHANI|YAMUNA)"), "BSES"),
    (_re(r"TATA ?POWER"), "Tata Power"),
    (_re(r"ADANI ?ELEC"), "Adani Electricity"),
    (_re(r"MAHADISCOM|\bMSEDCL\b"), "Mahavitaran"),
    (_re(r"INDRAPRASTHA ?GAS|\bIGL\b"), "Indraprastha Gas"),
    (_re(r"MAHANAGAR ?GAS|\bMGL\b"), "Mahanagar Gas"),
    (_re(r"INDANE|INDIAN ?OIL"), "Indane"),
)
# Apps that collect for everyone and don't say for whom.
_BILL_APP_RE = _re(
    r"^GOOGLE|G ?PAY|^PAYTM|^PHONE ?PE|BILL ?DESK|^AMAZON|AMZN|^CRED\b|DREAMPLUG|BHARAT ?BILL|\bBBPS\b|RAZORPAY|CCAVENUE"
    r"|MOBIKWIK|FREECHARGE|\bPAYU\b|CASHFREE|BILL ?PAY"
)
OTHER_BILLS = "Other bills"
_PUBLIC = frozenset(name for _, name in (*_BRANDS, *_SERVICES, *_PROVIDERS)) | {OTHER_BILLS}
_GROCERIES = {"Country Delight", "Zepto", "Blinkit", "BigBasket", "Milkbasket"}
_GROCERY_RE = _re(r"\bMILK\b|DAIRY|GROCER|KIRANA|VEGETABLE")
_UPKEEP_RE = _re(r"SOCIETY|MAINTENANCE|\bRWA\b|NOBROKER|MYGATE|APARTMENT|RESIDENT")
_SUBSCRIPTION_RE = _re(
    r"NETFLIX|HOTSTAR|SONYLIV|\bZEE5?\b|SPOTIFY|YOUTUBE|GOOGLE PLAY|GOOGLE ?ONE|APPLE MEDIA|\bPRIME\b"
    r"|OPENAI|CHATGPT|ANTHROPIC|CLAUDE|GODADDY|\bGYM\b|FITNESS|CULT\.?FIT"
)
_LENDER_RE = _re(r"\bBANK\b|\bBAN$|FINANC|FINSERV|HOUSING|\bHDFC LTD\b|CAPITAL|ZESTMONEY")
_LOAN_RE = _re(r"^EMI \d|\bEMI\b|\bLOAN\b")
_MANDATE_RE = _re(r"\bAUTOPAY\b|\bMANDATE\b|\bNACH\b|ACHDR|^ACH")
_KIN = {"PAPA", "MUMMY", "MOM", "MUM", "DAD", "DADDY", "MAA", "BHAI", "DIDI", "BHAIYA"}
_PERSON_RE = re.compile(r"[A-Z]{2,}(?: [A-Z]+)+")
_NOT_PERSON_RE = _re(
    r"\b(?:INDIA|DIGITAL|SERVICES?|TECH\w*|STORES?|\w*MART|SHOP|TRADERS?|ENTERPRISES?|SOLUTIONS?|PAY\w*|BY|AND|THE|FOR|INC"
    r"|CRED|MONEY|COST|FOODS?|HOTEL|MEDIA|NETWORKS?|UTILITY|POSTPAID|PREPAID|GPAY|BILLDESK|AMZN\w*)\b"
)
_HEALTH_RE = _re(r"HEALTH|MEDICLAIM|STAR HEALT|NIVA ?BUPA")
_MOTOR_RE = _re(r"\bMOTOR INS|\bCAR INS|\bVEHICLE INS")
# A name cut before "Corporation".
_BARE_LIFE_RE = _re(r"LIFE INSURANCE(?: CO?R?)?")
_TERM_RE = _re(r"\bTERM\b")
_LIFE_RE = _re(r"\bLIFE\b|AIA|\bTALIC_|PMJJBY")


@dataclass(slots=True, eq=False)
class Paid:
    """One payment, with the payee and group worked out for it."""

    txn: Txn
    payee: str
    group: str
    # A standing instruction, which repeats by itself.
    mandate: bool = False
    # The policy a person put this premium in; "" when they said nothing.
    part: str = ""

    @property
    def amount(self) -> Decimal:
        return self.txn.debit


def _brand(t: Txn) -> str | None:
    if t.category == "insurance":
        return _insurer_brand(t.narration)
    if t.category == "bills":
        # The narration has the bank's own words too, such as the branch, so the payee's part is asked first.
        for text in (t.party.name.strip(), f"{t.party.note} {t.party.upi_id}"):
            if found := next((name for words, name in _PROVIDERS if words.search(text)), None):
                return found
    text = f"{t.party.name} {t.party.upi_id}".strip()
    return next((name for words, name in _SERVICES if words.search(text)), None)


def _insurer_brand(text: str) -> str | None:
    return next((name for words, name in _BRANDS if words.search(text)), None)


def insurer_of(t: Txn) -> str:
    """The insurer a payment names, or whoever else it names."""
    payee = rule_payee(t)
    if t.credit and _BARE_LIFE_RE.fullmatch(payee):
        # Most likely LIC, but the bank cut the name, so it isn't proven.
        return payee
    return _insurer_brand(t.narration) or payee


def shown_name(t: Txn, payee: str) -> str:
    return payee if payee in _PUBLIC or not t.party.name else t.party.name.strip().title()


def is_life_insurer(t: Txn) -> bool:
    return insurer_of(t) == "LIC" or bool(_LIFE_RE.search(t.narration))


def insurance_type(payee: str, words: str) -> str:
    """What the payee or the bank's words prove it insures; "" when they don't.

    An insurer that sells several kinds of cover proves nothing, nor does "life": it can be a savings plan.
    """
    if payee == "LIC":
        return "lic"
    if payee in ("PMSBY", "PMJJBY"):
        return "other"
    if _HEALTH_RE.search(f"{payee} {words}"):
        return "health"
    if _MOTOR_RE.search(words):
        return "car"
    return "term" if _TERM_RE.search(words) else ""


def insurer_known(paid: list[Paid]) -> list[Paid]:
    """An app that collects premiums is not the insurer: the same amount paid to one insurer says which."""
    for p in paid:
        if p.payee in _PUBLIC:
            continue
        found = {
            o.payee for o in paid
            if o.payee in _PUBLIC and o.amount == p.amount and abs((o.txn.posted - p.txn.posted).days) <= INSURER_DAYS
        }
        if len(found) == 1:
            p.payee = found.pop()
    return paid


def is_public(payee: str) -> bool:
    """Whether the name is one of ours for a well-known company, to show as it is."""
    return payee in _PUBLIC


def is_kin(payee: str) -> bool:
    """A name such as Papa: most likely family, though the app can't say who."""
    return bool(set(payee.split()) & _KIN)


def insurance_kind(name: str, narrations: Iterable[str]) -> str:
    """What the words on the payments say it insures; "" when they don't."""
    text = " ".join([name, *narrations])
    if name == "LIC":
        return "LIC"
    if _HEALTH_RE.search(text):
        return "Medical"
    if _TERM_RE.search(text):
        return "Term"
    return "Life" if _LIFE_RE.search(text) else ""


def is_grocer(p: Paid) -> bool:
    return p.payee in _GROCERIES or bool(_GROCERY_RE.search(p.payee))


def _group(payee: str, category: str, text: str, mandate: bool) -> str:
    if category == "rent":
        return RENT
    if category == "insurance":
        return INSURANCE
    if category == cat.HOUSE_HELP:
        return HOUSE_HELP
    if category == cat.LOAN_REPAYMENT or _LOAN_RE.search(text) or _LENDER_RE.search(payee):
        return LOAN
    if _SUBSCRIPTION_RE.search(payee):
        return SUBSCRIPTIONS
    if category == "bills" or _UPKEEP_RE.search(payee):
        return BILLS
    if category in ("entertainment", "personal_care") or (mandate and category not in CASUAL):
        return SUBSCRIPTIONS
    if (
        category in (cat.NEEDS_REVIEW, cat.MISC) and _PERSON_RE.fullmatch(payee)
        and not cat.is_company(payee) and not _NOT_PERSON_RE.search(payee)
    ):
        return HELP
    return OTHER


def _cut_short(t: Txn) -> bool:
    """Whether the bank may have cut the name: SBI prints 8 letters of it, ICICI 10 and HDFC 20."""
    length = len(t.party.name.strip())
    return 6 <= length <= 10 or 19 <= length <= 20


class _Names:
    """Joins the spellings of one payee."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, name: str) -> str:
        while (up := self.parent.setdefault(name, name)) != name:
            name = up
        return name

    def join(self, a: str, b: str) -> None:
        a, b = self.find(a), self.find(b)
        # The longest spelling says most.
        if a != b:
            self.parent[min(a, b, key=lambda n: (len(n), n))] = max(a, b, key=lambda n: (len(n), n))


def _spellings(names: dict[str, list[Txn]]) -> _Names:
    joined = _Names()
    by_address: dict[str, str] = {}
    ordered = sorted(n for n in names if n not in _PUBLIC)
    for at, name in enumerate(ordered):
        for t in names[name]:
            address = t.party.upi_id
            # A bank can hide part of an address, which is then shared by strangers.
            if len(address) < 6 or "*" in address or address.startswith("xx"):
                continue
            other = by_address.setdefault(address, name)
            # An app that collects for many shops has one address for all of them.
            if not t.party.payee or other[:4] == name[:4] or payee_key(address) == other:
                joined.join(name, other)
        if any(_cut_short(t) for t in names[name]):
            longer = []
            for other in ordered[at + 1:]:
                if not other.startswith(name):
                    break
                longer.append(other)
            # Two people can share the first letters; then it isn't known which one this is.
            if all(b.startswith(a) for a, b in zip(longer, longer[1:], strict=False)):
                for other in longer:
                    joined.join(name, other)
    rents = [n for n in ordered if n and any(t.category == "rent" for t in names[n])]
    for a in rents:
        for b in rents:
            if set(a.split()) < set(b.split()) or (a != b and set(a.split()) == set(b.split())):
                joined.join(a, b)
    return joined


def _retried(txns: list[Txn]) -> dict[int, Txn]:
    """Payments that made up for one that failed, by id, each with the one that failed."""
    found: dict[int, Txn] = {}
    for failed in (t for t in txns if t.debit and t.category == cat.REVERSED and rule_payee(t)):
        for t in txns:
            days = t.posted - failed.posted
            if (
                t.debit and t.category in (cat.NEEDS_REVIEW, cat.MISC, cat.LOAN_REPAYMENT) and not rule_payee(t) and t.id not in found
                and t.account.id == failed.account.id and timedelta(0) <= days <= timedelta(RETRY_DAYS)
                and ZERO <= t.debit / failed.debit - 1 <= RETRY_MAX_SHARE
            ):
                found[t.id] = failed
                break
    return found


def repeatable(txns: list[Txn]) -> list[Paid]:
    """Every payment that could be one of a series, oldest first, under one name for each payee."""
    retried = _retried(txns)
    named: list[tuple[Txn, Txn]] = []
    names: dict[str, list[Txn]] = defaultdict(list)
    for t in txns:
        if not t.debit or t.category in NEVER:
            continue
        # The bank's words for the first attempt say who a second one was for.
        says = retried.get(t.id, t)
        name = _brand(t) or rule_payee(says)
        if name or t.category == "insurance":
            named.append((t, says))
            names[name].append(says)
    joined = _spellings({n: ts for n, ts in names.items() if n})
    categories: dict[str, Counter[str]] = defaultdict(Counter)
    for t, says in named:
        if t.category not in (cat.NEEDS_REVIEW, cat.MISC):
            categories[joined.find(_brand(t) or rule_payee(says))][t.category] += 1
    out = []
    for t, says in named:
        payee = joined.find(_brand(t) or rule_payee(says))
        category = t.category
        if category in (cat.NEEDS_REVIEW, cat.MISC) and categories[payee]:
            category = categories[payee].most_common(1)[0][0]
        mandate = says.party.how == "ach" or bool(_MANDATE_RE.search(says.narration))
        group = _group(payee, category, f"{says.narration} {t.narration}", mandate)
        if group == BILLS and _BILL_APP_RE.search(payee):
            payee = OTHER_BILLS
        out.append(Paid(t, payee, group, mandate))
    return out
