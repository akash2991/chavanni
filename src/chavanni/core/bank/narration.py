"""What a bank's narration says: who was paid or paid you, how, and with which reference.

Built from the formats HDFC Bank, SBI, Axis Bank and ICICI Bank print. Nothing here knows any private name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

_WALLETS = {"PAYTM", "GPAY", "BHARATPE", "AMZN", "BOIM", "AIRTEL", "AUTOPAY"}
_TITLES = {"MR", "MRS", "MS", "MISS", "DR", "M", "SMT", "SHRI", "SH"}
_REFERENCE_RE = re.compile(r"(?<![A-Z0-9])[A-Z]{0,6}\d*[A-Z]?\d{9,}(?![A-Z0-9])")
_SBI_BRANCH_RE = re.compile(r"\s+(?:\d{10,}\s+)?AT \d{4,6} .*$")


@dataclass(frozen=True, slots=True)
class Party:
    # upi, neft, imps, rtgs, transfer, ach, or other.
    how: str
    # As printed, often cut short by the bank. "" when the narration names nobody.
    name: str = ""
    # The UPI address without its bank part, in lower case.
    upi_id: str = ""
    # The other bank's four letters, such as SBIN.
    bank: str = ""
    # The other account's visible digits: all of them, or the last few.
    account_digits: str = ""
    note: str = ""
    # What the bank charged for this transfer, when it is part of the amount: the other side gets less.
    fee: Decimal = Decimal(0)

    @property
    def payee(self) -> str:
        return payee_key(self.name)


def payee_key(name: str) -> str:
    """One spelling for a payee: capitals, single spaces, no titles."""
    words = re.sub(r"[^A-Z0-9&]+", " ", name.upper()).split()
    while len(words) > 1 and words[0] in _TITLES:
        words = words[1:]
    return " ".join(words)


def references(narration: str, reference: str) -> frozenset[str]:
    """Payment numbers (UPI, IMPS, NEFT, RTGS) that the other side's records may also hold."""
    if narration.upper().startswith(("ACH ", "ACH/")) or "ACHDR" in narration.upper():
        return frozenset()  # These hold a mandate number, the same on every payment.
    # ICICI joins the number to the date, "REV UPI 500000000001DT09 11 2025", or to the word before it.
    text = re.sub(r"^(REV UPI \d{12})DT", r"\1 DT", f"{narration} {reference}".upper())
    text = text.replace("UPI/RVSL", "UPI/")
    found = {m.lstrip("0") for m in _REFERENCE_RE.findall(text)}
    return frozenset(r for r in found if len(r) >= 9)


def deposit_numbers(narration: str) -> frozenset[str]:
    """The deposit's own number, where the bank prints one; SBI also adds a number for the branch.

    A transfer to or from another bank prints only the transfer's number.
    """
    if read_party(narration).how in ("upi", "neft", "imps", "rtgs"):
        return frozenset()
    return references(_SBI_BRANCH_RE.sub("", narration), "")


def read_party(narration: str) -> Party:
    text = narration.strip()
    upper = text.upper()
    if upper.startswith("REV-"):
        text, upper = text[4:], upper[4:]
    if upper.startswith(("WDL TFR", "DEP TFR", "DEBIT ACH", "CHQ TRFR", "POS ATM")):
        return _sbi(_SBI_BRANCH_RE.sub("", text) or text, text)
    if upper.startswith("UPI-"):
        return _hdfc_upi(text)
    if (icici := _icici(text, upper)) is not None:
        return icici
    if upper.startswith(("NEFT/", "RTGS/", "IMPS/")):
        return _axis(text)
    return _hdfc(text, upper)


def _hdfc_upi(text: str) -> Party:
    before, at, after = text[4:].partition("@")
    if not at:
        return Party("upi", note=text[4:])
    parts = [p.strip() for p in before.split("-")]
    if len(parts) > 1 and parts[0].upper() == "AUTOPAY":
        parts = parts[1:]
    address = [p for p in parts[1:] if p.upper() not in _WALLETS]
    rest = after.split("-")
    return Party(
        "upi",
        name=parts[0],
        upi_id="-".join(address).lower(),
        bank=rest[1][:4].upper() if len(rest) > 1 else "",
        note="-".join(rest[3:]),
    )


def _hdfc(text: str, upper: str) -> Party:
    if m := re.match(r"(NEFT|RTGS) (?:DR|CR)-([A-Z]{4})[A-Z0-9]*-(.*)", text, re.IGNORECASE):
        name, _, rest = m[3].partition("-")
        # "NAME-NETBANK, MUM-REFERENCE-what you typed" going out; "NAME-YOU-REFERENCE" coming in.
        tail = rest.split("-", 2)
        note = tail[2] if len(tail) > 2 and tail[0].upper().startswith("NETBANK") else rest
        return Party(m[1].lower(), name=name, bank=m[2].upper(), note=note)
    if m := re.match(r"IMPS-\d+-(.*?)-([A-Z]{4})-X*(\d*)-?(.*)", text, re.IGNORECASE):
        return Party("imps", m[1], bank=m[2].upper(), account_digits=m[3], note=m[4])
    if m := re.match(r"(\d{9,18})-TPT-(.*)-([^-]+)$", text, re.IGNORECASE):
        return Party("transfer", m[3], bank="HDFC", account_digits=m[1], note=m[2])
    if m := re.match(r"FT-X*(\d+)-(.*)-([^-]+)-FTIMPS\d+$", text, re.IGNORECASE):
        return Party("transfer", m[3], bank="HDFC", account_digits=m[1], note=m[2])
    if m := re.match(r"HDFC BANK LTD A/C (.*?) (?:DR|CR) - (\d+)", text, re.IGNORECASE):
        return Party("transfer", m[1], bank="HDFC", account_digits=m[2])
    if m := re.match(r"FT\s*-\s*CR\s*-\s*\d+\s*-\s*(.*)", text, re.IGNORECASE):
        return Party("transfer", m[1], bank="HDFC")
    if m := re.match(r"ACH [DC]-\s*(.*?)-[A-Z0-9]+$", text, re.IGNORECASE):
        return Party("ach", m[1])
    if m := re.match(r"(?:CHQ PAID-.*-|A2AINT\d+-|FT-\s*)([^-]+)(?:-(.*))?$", text, re.IGNORECASE):
        return Party("other", m[1], note=m[2] or "")
    if m := re.match(r"(?:POS [\dX]+|SLY) (.*)", upper):
        return Party("other", m[1])
    return Party("other", note=text)


def _sbi(text: str, full: str) -> Party:
    if m := re.search(r"UPI/(?:DR|CR)/\d+/([^/]*)/([^/]*)/([^/]*)/?(.*)", text, re.IGNORECASE):
        return Party(
            "upi", m[1].strip(), upi_id=m[3].strip().lower(), bank=m[2].strip()[:4].upper(),
            note=m[4],
        )
    if m := re.search(r"IMPS/\d+/([A-Z]{3,4})-X*(\d+)-([^/]*)/(.*)", text, re.IGNORECASE):
        bank = {"ICI": "ICIC", "SBI": "SBIN"}.get(m[1].upper(), m[1].upper())
        return Party("imps", m[3].strip(), bank=bank, account_digits=m[2], note=m[4])
    if m := re.search(r"NEFT\*([A-Z]{4})[A-Z0-9]*\*[A-Z0-9]+\*([^*]*)", text, re.IGNORECASE):
        return Party("neft", m[2].strip(), bank=m[1].upper())
    if m := re.search(r"INB IMPS/?(?:P2A/)?\d+/([^ ]*) ?(.*)", text, re.IGNORECASE):
        return Party("imps", note=f"{m[1]} {m[2]}")
    # "INB what you typed 0000000000000 OF Mrs. NAME"; from the YONO app, "SBIYA00000-Rent 000 OF NAME"
    if m := re.search(r"(?:INB |FROM |TFR SBI(?:LT|YA)\d+-)(.*?)\s*\b(\d{11,17}) OF (.*)", _own_words(full)):
        return Party("transfer", m[3], bank="SBIN", account_digits=m[2].lstrip("0"), note=m[1])
    if m := re.search(r"\bPURCH OTHPOS\d+\s*(.*)", full, re.IGNORECASE):
        return Party("other", m[1])
    if "ACHDR" in text.upper():
        return Party("ach", re.sub(r"^.*?ACHDr \S+\s*", "", text, flags=re.IGNORECASE))
    return Party("other", note=text)


def _own_words(full: str) -> str:
    return re.sub(r" AT \d{4,6} .*$", "", full)


def _axis(text: str) -> Party:
    parts = [p.strip() for p in text.split("/")]
    how = parts[0].lower()
    # NEFT/MB/REFERENCE/NAME/BANK/note, NEFT/REFERENCE/NAME/BANK, IMPS/P2A/REFERENCE/NAME
    start = next((i for i, p in enumerate(parts[1:], 1) if re.search(r"\d{8,}", p)), 1)
    name = parts[start + 1] if len(parts) > start + 1 else ""
    return Party(how, name, note=" ".join(p for p in parts[start + 2:] if p))


_IFSC_RE = re.compile(r"([A-Z]{4})0[A-Z0-9]{6}")
_ICICI_FEE_RE = re.compile(r"/?chgRs([\d.]+)GSTRs([\d.]+)", re.IGNORECASE)
# Banks ICICI names in words, cut short, where others print an IFSC code.
_BANK_WORDS = {
    "HDFC BANK": "HDFC", "STATE BANK OF I": "SBIN", "AXIS BANK": "UTIB", "CITI BANK": "CITI",
    "CITIBANK": "CITI", "IDBI": "IBKL", "KOTAK MAHINDRA": "KKBK", "YES BANK": "YESB",
}
# Where ICICI breaks an RTGS narration with a space, in the middle of a word or not.
_RTGS_BREAK = 49


def _bank_code(text: str) -> str:
    if m := _IFSC_RE.fullmatch(text.upper()):
        return m[1]
    return next((code for words, code in _BANK_WORDS.items() if text.upper().startswith(words)), "")


def _icici(text: str, upper: str) -> Party | None:
    """None when this isn't a format only ICICI Bank prints."""
    if upper.startswith(("UPI/", "UPL/")):
        return _icici_upi(text)
    if upper.startswith("MMT/"):
        return _icici_imps(text)
    if m := re.match(r"(NEFT|RTGS)-([A-Z0-9]{12,})-(.*)", text, re.IGNORECASE):
        # NEFT-REFERENCE-NAME-what they typed-ACCOUNT-IFSC, cut short at the end.
        name, _, rest = m[3].partition("-")
        tail = re.search(r"(?:^|-)(\d{9,18})\s*-([A-Z]{4})0?[A-Z0-9]*$", rest)
        return Party(
            m[1].lower(), name.strip(), bank=tail[2].upper() if tail else "",
            account_digits=tail[1] if tail else "", note=rest[: tail.start()] if tail else rest,
        )
    if upper.startswith("RTGS/ICICR"):
        if text[_RTGS_BREAK:_RTGS_BREAK + 1] == " ":
            text = text[:_RTGS_BREAK] + text[_RTGS_BREAK + 1:]
        parts = _parts(text)
        return Party("rtgs", " ".join(parts[3:]), bank=_bank_code(parts[2]) if len(parts) > 2 else "")
    if upper.startswith("BIL/"):
        return _icici_bill(_parts(text))
    parts = _parts(text)
    if upper.startswith(("MPS/", "VPS/", "IPS/", "MIN/", "IIN/", "CLG/")) and len(parts) > 1:
        skip = 2 if parts[1].upper() == "I-DEBIT" and len(parts) > 2 else 1
        return Party("other", parts[skip].removeprefix("WWW ").strip(), note=" ".join(parts[skip + 1:]))
    if m := re.match(r"CMS/ ?CMS\d+/(.*)", text, re.IGNORECASE):
        return Party("other", m[1].strip())
    if upper.startswith("ACH/") and len(parts) > 1:
        return Party("ach", parts[1])
    return None


def _parts(text: str) -> list[str]:
    return [p.strip() for p in text.split("/")]


def _icici_upi(text: str) -> Party | None:
    """The payment's number says which format it is: ICICI moved it, and later added the name."""
    # RVSL marks a payment that came back.
    parts = _parts(re.sub(r"^UPI/RVSL", "UPI/", text))
    at = next((i for i, p in enumerate(parts) if re.fullmatch(r"\d{12}", p)), 0)
    if at == 1 and len(parts) > 3:
        # UPI/NUMBER/what was typed/address/bank/...
        name, address, note = "", parts[3], parts[2]
    elif at == 4:
        # UPI/address/what was typed/bank/NUMBER/...
        name, address, note = "", parts[1], parts[2]
    elif at > 4:
        # UPI/NAME/address/what was typed/bank/NUMBER/...
        name, address, note = parts[1], parts[2], " ".join(parts[3:at - 1])
    else:
        return None
    return Party(
        "upi", name, upi_id=address.partition("@")[0].lower(),
        note="" if note == "UPI" else note,
    )


def _icici_imps(text: str) -> Party:
    """MMT/IMPS/NUMBER/what was typed/NAME/IFSC or bank/chgRs5.00GSTRs0.90, some parts left out."""
    fee = _ICICI_FEE_RE.search(text)
    parts = _parts(_ICICI_FEE_RE.sub("", text))
    at = next((i for i, p in enumerate(parts) if re.fullmatch(r"\d{12}", p)), len(parts))
    rest = [p for p in parts[at + 1:] if p]
    bank = _bank_code(rest[-1]) if rest else ""
    named = len(rest) > 1
    return Party(
        "imps", re.sub(r"[\s.]+$", "", rest[-2]) if named else "", bank=bank,
        note=" ".join(rest[:-2] if named else rest),
        fee=Decimal(fee[1]) + Decimal(fee[2]) if fee else Decimal(0),
    )


def _icici_bill(parts: list[str]) -> Party:
    """BIL/ONL/NUMBER/SHOP/its number, BIL/INFT/NUMBER/what was typed/NAME, BIL/NUMBER/SHOP/..."""
    kind = parts[1].upper() if len(parts) > 1 else ""
    after = [p for p in parts[3:] if p] if kind in ("ONL", "INFT", "NEFT", "BPAY", "PAVC") else [
        p for p in parts[2:] if p and not re.fullmatch(r"-\d+", p)
    ]
    if kind == "NEFT" and len(after) > 1:
        return Party("neft", after[-2], bank=_bank_code(after[-1]), note=" ".join(after[:-2]))
    if kind == "INFT" and after:
        return Party("transfer", after[-1], bank="ICIC", note=" ".join(after[:-1]))
    return Party("other", after[0] if after else "", note=" ".join(after[1:]))
