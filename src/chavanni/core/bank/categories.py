"""Money in and money out: the categories, and the rules that need no private knowledge.

Built-in rules name only public merchants, companies and banking terms. What a person teaches the
app (payees, family names) is kept in the database.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

IN = "in"
OUT = "out"
BOTH = "both"

# An unrecognised amount below this is filed as Miscellaneous; from here up a person must look.
DEFAULT_SMALL_AMOUNT = Decimal("1000")
# Banks and apps send up to this much only to check that an account works.
TEST_PAYMENT_MAX = Decimal("1")

FAMILY = "family_transfer"
REVERSED = "reversed"
INVESTMENTS = "investments"
INVESTMENT_SOLD = "investment_sold"
LENT = "lent"
# Towards buying a home or land. Only a person can say so, as it is paid to people and builders alike.
PROPERTY = "property"
LOAN_RETURNED = "loan_returned"
FRIEND_LOANS = (LENT, LOAN_RETURNED)
# Money a friend or a lender lent the family, and paying it back. An EMI has interest in it that the bank doesn't tell apart.
BORROWED = "borrowed"
LOAN_REPAYMENT = "loan_repayment"
HOUSE_HELP = "house_help"
CASH = "cash"
SALARY = "salary"
OTHER_IN = "other_in"
# Claims, maturity money and premiums given back: `insurance.py` tells which.
INSURANCE_IN = "insurance_in"
MISC = "miscellaneous"
NEEDS_REVIEW = "needs_review"
# A whole payment whose parts have the categories (`splits.py`). Nobody chooses it, so it is in no list.
SPLIT = "split"


@dataclass(frozen=True, slots=True)
class Category:
    key: str
    label: str
    direction: str


CATEGORIES = (
    Category(SALARY, "Salary", IN),
    Category(INVESTMENT_SOLD, "Investment sold or redeemed", IN),
    Category("interest", "Interest", IN),
    Category("dividend", "Dividend", IN),
    Category("rent_received", "Rent received", IN),
    Category("refund", "Refund", IN),
    Category(INSURANCE_IN, "Paid by insurers", IN),
    Category(LOAN_RETURNED, "Loan returned", IN),
    Category(BORROWED, "Borrowed", IN),
    Category(OTHER_IN, "Other money in", IN),
    Category(INVESTMENTS, "Investments", OUT),
    Category(PROPERTY, "Property", OUT),
    Category("rent", "Rent", OUT),
    Category("food", "Food & groceries", OUT),
    Category("shopping", "Shopping", OUT),
    Category("entertainment", "Entertainment", OUT),
    Category("transport", "Transport", OUT),
    Category("car", "Car", OUT),
    Category("travel", "Travel", OUT),
    Category("medical", "Medical", OUT),
    Category("personal_care", "Personal care & fitness", OUT),
    Category("bills", "Bills & utilities", OUT),
    Category(HOUSE_HELP, "House help", OUT),
    Category("insurance", "Insurance", OUT),
    Category("education", "Education", OUT),
    Category("gifts", "Gifts & donations", OUT),
    Category("tax", "Tax", OUT),
    Category("bank_charges", "Bank charges", OUT),
    Category(CASH, "Cash withdrawal", OUT),
    Category("card_payment", "Card payment", OUT),
    Category(LOAN_REPAYMENT, "Loan repayment", OUT),
    Category(LENT, "Lent to a friend", OUT),
    Category(MISC, "Miscellaneous", BOTH),
    Category(FAMILY, "Family transfer", BOTH),
    Category(REVERSED, "Reversed & test payments", BOTH),
    Category(NEEDS_REVIEW, "Needs a category", BOTH),
)
BY_KEY = {c.key: c for c in (*CATEGORIES, Category(SPLIT, "Split", BOTH))}


def fits(category: str, direction: str) -> bool:
    found = BY_KEY.get(category)
    return found is not None and category != SPLIT and found.direction in (direction, BOTH)


@dataclass(frozen=True, slots=True)
class _Rule:
    category: str
    direction: str
    pattern: re.Pattern[str]
    reason: str


def _rule(category: str, direction: str, words: str, reason: str) -> _Rule:
    return _Rule(category, direction, re.compile(words, re.IGNORECASE), reason)


# How ICICI ("ACH/Payment for PF ...") and HDFC ("ACH C- CLAIM PAYMENT FOR PF-...") print an EPF withdrawal.
PF_PAYMENT = r"^ACH(?:/| C- CLAIM )PAYMENT FOR PF\b"

_CASH_DEPOSIT = r"^CASH DEPOSIT"

# What the bank itself did. Matched against the whole narration.
_BANK_RULES = (
    _rule("tax", OUT, r"^TAX RECOVERY|\bTCS (?:CHARGES|RECOVERY)\b", "Tax the bank deducted"),
    _rule("tax", OUT, r"^CBDT/|^GIB/\d+/[DI]?TAX\b", "Tax payment"),
    _rule("interest", IN, r"^INT(?:\.|EREST) ?AUTO", "Interest from the bank"),
    _rule(INVESTMENT_SOLD, IN, r"^MATURED [RF]D|AUTO[_ ]REDE(?:EM|MPTION)|^[RF]D CLOSURE|^\d{9,} [RF]D CLOS\b|: CLOSURE PROCEEDS|^ACCT CLOSURE", "Deposit paid out"),
    _rule(INVESTMENT_SOLD, IN, PF_PAYMENT, "Paid out of the provident fund"),
    _rule("interest", IN, r"\bINTEREST\b|\bINT\. ?PD\b", "Interest from the bank"),
    _rule(INVESTMENTS, OUT, r"^[FR]D (?:THROUGH|BOOKED)|\b[RF]D INSTALL?MENT", "Fixed or recurring deposit"),
    _rule("dividend", IN, r"\bDIV\b|DIVIDEND|FIN ?DIV|^ACH C-|^CEMTEX DEP ACHCR", "Paid by a company to its shareholders"),
    # The start of "Rent or Security Deposit", which banks offer as a payment purpose.
    _rule("rent_received", IN, r"/RENT\b", "The payment says rent"),
    _rule(OTHER_IN, IN, r"ASSURED RETURN", "The payment says assured return"),
    _rule("refund", IN, r"ITDTAX REFUND", "Income tax refund"),
    _rule(
        "bank_charges", OUT,
        r"INSTAALERTCHG|\bAMC\b|ISSUANCE FEE|MARKUP|\b[CS]GST\b|\bCHARGES?\b|\bCHG\b|\bANNUAL FEES?\b"
        r"|^SMSCHGS|^DCARDFEE|^ECSRTN|\bDP CHGS\b",
        "Bank charge",
    ),
    _rule(CASH, OUT, r"\bATM (?:WDL|CASH)|CASH WITHDRAWAL|^CAS CASH|^(?:NWD|ATW|EAW)-|^(?:NFS|ATM)/.*CASH WDL", "Cash"),
    _rule(OTHER_IN, IN, _CASH_DEPOSIT, "Cash paid in"),
    _rule("card_payment", OUT, r"^IB BILLPAY DR|CREDIT CA(?:RD)?\b|^AUTOPAY.*CARD|^BIL/.*/CC BILLPAY|^BIL/PAVC/", "Credit card bill"),
    _rule("refund", IN, r"^CMS/.*CREDIT CARD|^(?:MCD|IPS) REF\b|^IIN/RFND/|^(?:FT-)?BIL/? ?REV|^BIL/ONL/REVERSAL", "A payment sent back"),
    _rule("refund", IN, r"^EXC PYMT", "Extra card payment sent back"),
    _rule("insurance", OUT, r"\bPMSBY\b|\bPMJJBY\b", "Government insurance scheme"),
    # "TALIC" is Tata AIA Life on a bill payment. "MAX LIFE" may come after the app that collects it.
    _rule("insurance", OUT, r"\bINB LIFE INSURANCE CORPORAT|^BIL/.*/TALIC_|\bMAX LIFE\b", "Insurer"),
    _rule(MISC, OUT, r"^UPI-LITE-.*ADD MONEY|^UPL/", "UPI Lite top-up for small payments"),
)

# Public merchants and plain words in a payee's name. Matched against the name and UPI address.
_MERCHANT_RULES = (
    _rule("card_payment", OUT, r"\bCRED[ .]?(?:CLUB|CCBP|CC)\b", "Credit card bill, paid through CRED"),
    _rule("medical", OUT, r"HOSPITAL|CLINIC|PHARMA|MEDICO|MEDICAL|MEDICA?DE|DIAGNOSTIC|PATH ?LABS?|HEALTH ?CARE|MANIPALHEALTH|NURSING|PRACTO|1MG|NETMEDS|LIFE ?LINE|\bEYE\b|DENTAL|ARTEMIS", "Hospital, chemist or test lab"),
    _rule("insurance", OUT, r"LIFE ?INS|LIC ?BILL|LICPGI|TATA ?AI[AG]|INSURANCE|\bLIC\b|POLICYBAZAAR|\bACKO\b|STAR HEALTH|HDFC ERGO|HDFC LIFE", "Insurer"),
    _rule(
        INSURANCE_IN, IN,
        r"GENERAL INS|INSURANCE COMPANY|LIFE INSURANCE|HEALTH INSURANCE|LIFEINCORP|\bLIC OF INDIA\b|TATA ?AI[AG]|\bABHICL\b"
        r"|STAR ?HEALTH|NIVA ?BUPA|CARE ?HEALTH|HDFC ?ERGO|\bACKO\b",
        "Paid by an insurer",
    ),
    _rule("car", OUT, r"CARGO ?MOTORS|\bMG ?MOTORS?\b|MORRIS ?GARAGES", "Car maker or dealer"),
    _rule("transport", OUT, r"\bUBER\b|UBERRIDES|\bOLA\b|OLACABS|RAPIDO|METRO RAIL|\bDMRC\b|\bBMRCL\b|FASTAG|PARKIN|PETROL|\bOIL\b|\bBPCL\b|\bHPCL\b|FILLING|\bCAB\b|\bGMR\b|BLUSMART", "Rides, fuel or parking"),
    _rule("travel", OUT, r"INDIGO|INTERGLOBE|AIR INDIA|VISTARA|AKASA|MAKEMYTRIP|\bMMT\b|IRCTC|GOIBIBO|CLEARTRIP|IXIGO|REDBUS|AIRBNB|\bOYO\b|EASEMYTRIP|BOOKING\.COM|TRAVELS\b", "Travel company"),
    _rule("entertainment", OUT, r"BOOK ?MY ?SHOW|\bPVR\b|INOX|NETFLIX|HOTSTAR|SONYLIV|\bZEE5?\b|SPOTIFY|DISTRICT\b(?! DINING)|ORBGEN|APPLE MEDIA|GOOGLE PLAY|YOUTUBE", "Films, shows or streaming"),
    _rule("food", OUT, r"SWIGGY|ZOMATO|ETERNAL LIMITED|ZEPTO|BLINKIT|GROFERS|BIGBASKET|COUNTRY DELIGHT|LICIOUS|INSTAMART|GROCER|DAIRY|DINING|RESTAURANT|SWEETS?\b|HALDIRAM|MILK ?BASKET|\bOTIPY\b|MCDONALD|DOMINO|\bKFC\b|STARBUCKS|\bMOMO\b|\bCHAAT\b|\bWOK\b|FRESH|FRUITS?|KULFI|\bCAFE\b|BAKERY", "Food or groceries"),
    _rule("shopping", OUT, r"AMAZON|\bEMVANTAGE\b|\bTITAN WORLD\b|FLIPKART|MYNTRA|AJIO|NYKAA|MEESHO|DECATHLON|\bIKEA\b|CROMA|RELIANCE (?:DIGITAL|RETAIL)|JOYALUKKAS|TANISHQ|RELAXO|\bBATA\b|FOOTWEAR|HOME APPLIAN|ELECTRICALS", "Shop"),
    _rule("personal_care", OUT, r"SALON|SALOON|\bSPA\b|\bGYM\b|FITNESS|CULT\.?FIT|ATHLETE", "Salon or gym"),
    _rule("bills", OUT, r"AIRTEL|VODAFONE|\bVI\b|\bJIO|BSNL|BILLDESK|ELECTRICITY|\bBSES\b|\bBESCOM\b|TATA POWER|BROADBAND|\bGAS\b|GODADDY|GOOGLE INDIA|OPENAI", "Phone, power, internet or another bill"),
    _rule("education", OUT, r"SCHOOL|COLLEGE|UNIVERSITY|UDEMY|COURSERA|BYJU|UNACADEMY|ALUMNI", "School or course"),
    _rule("tax", OUT, r"\bCBDT\b|INCOME ?TAX|\bGSTN?\b", "Tax payment"),
    _rule("gifts", OUT, r"DONATION|TEMPLE|\bTRUST\b|FOUNDATION|\bNGO\b", "Donation"),
    _rule("refund", IN, r"AMAZON|\bEMVANTAGE\b|FLIPKART|SWIGGY|ZOMATO|DISTRICT|GOOGLE INDIA|MYNTRA|UBER|URBAN ?(?:CLAP|COMPANY)|DUNZO", "Paid back by a shop or service"),
)
# A refund that says so in one word or inside another, as in "payURefund" and "gpayrefund".
_REFUND_RE = re.compile(r"REFUND", re.IGNORECASE)
# Where a payment gateway collects for a shop. Money only comes back from it, and people don't have one.
_SHOP_ADDRESS_RE = re.compile(r"\.(?:payu|rz|cf)$|^paytm-|^pg\.razorpay$", re.IGNORECASE)
_RENT_RE = re.compile(r"\bRENT", re.IGNORECASE)
_RENT_NOTE_RE = re.compile(r"(?:HOUSE |FLAT |ROOM )?RENT", re.IGNORECASE)
_RENT_WORD_RE = re.compile(r"\bRENT\b", re.IGNORECASE)
_SALARY_RE = re.compile(r"\bSALARY\b|\bSAL CREDIT\b", re.IGNORECASE)
_COMPANY_RE = re.compile(r"\b(?:PVT|PRIVATE|PRIV|LTD|LIMITED|LLP|INC|LIM)\b", re.IGNORECASE)


# The same few thousand payments are read again after every price sync.
@lru_cache(maxsize=16384)
def bank_rule(narration: str, direction: str) -> tuple[str, str] | None:
    return _first(_BANK_RULES, narration, direction)


@lru_cache(maxsize=16384)
def merchant_rule(name: str, upi_id: str, note: str, direction: str) -> tuple[str, str] | None:
    found = _first(_MERCHANT_RULES, f"{name} {upi_id}", direction)
    if found is not None:
        return found
    if direction == OUT and _RENT_RE.search(note):
        return "rent", "You wrote “rent” on the payment"
    if direction == OUT and re.search(r"DONATION", note, re.IGNORECASE):
        return "gifts", "You wrote “donation” on the payment"
    if direction == IN and _SALARY_RE.search(note):
        return SALARY, "The payment says salary"
    if direction == IN and _RENT_NOTE_RE.fullmatch(note.strip()):
        return "rent_received", "The payment says rent"
    return None


def refund_rule(narration: str, upi_id: str) -> tuple[str, str] | None:
    """Money back from a shop or service, in full or in part."""
    if _REFUND_RE.search(narration):
        return "refund", "The payment says refund"
    if _SHOP_ADDRESS_RE.search(upi_id):
        return "refund", "Paid back from the address a shop collects at"
    return None


def is_cash_deposit(narration: str) -> bool:
    return bool(re.search(_CASH_DEPOSIT, narration, re.IGNORECASE))


def says_rent(narration: str) -> bool:
    return bool(_RENT_WORD_RE.search(narration))


def is_company(name: str) -> bool:
    return bool(_COMPANY_RE.search(name))


def _first(rules: tuple[_Rule, ...], text: str, direction: str) -> tuple[str, str] | None:
    for rule in rules:
        if rule.direction == direction and rule.pattern.search(text):
            return rule.category, rule.reason
    return None


# Which investment records a payment may belong to, by who was paid. In the order they are tried.
MUTUAL_FUNDS = "mutual_funds"
US = "us"
BROKER = "broker"
DEPOSITS = "deposits"
DIVIDENDS = "dividends"
PROVIDENT = "provident"
OTHER_INVESTMENT = "other"
