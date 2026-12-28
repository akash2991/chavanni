"""Who in the family a name in a bank narration means.

Banks cut names short ("Asha Sha") and people spell them differently, so names are compared by
their consonants. A surname must agree too: a stranger can share a first name. Names come only from
the database: the family list, account holders, and names the person has added.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache

from chavanni.core.bank.narration import Party, payee_key
from chavanni.core.bank.store import HUF, PERSON, BankAccount, is_huf_pan


@lru_cache(maxsize=8192)
def _sound(word: str) -> str:
    consonants = re.sub(r"[AEIOUY]", "", re.sub(r"(.)\1+", r"\1", word.upper()))
    return re.sub(r"(.)\1+", r"\1", consonants)


@dataclass(slots=True)
class FamilyNames:
    # Owner id -> every full name known for them, as payee keys.
    names: dict[str, set[str]] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    # Last words of account holders' names; a person's own label is often a first name only.
    surnames: set[str] = field(default_factory=set)
    accounts: list[BankAccount] = field(default_factory=list)
    # The owner ids that are HUFs, with a PAN or without: never matched as the person they're named for.
    hufs: set[str] = field(default_factory=set)
    # UPI address -> whose it is, from payments that name them too.
    addresses: dict[str, set[str]] = field(default_factory=dict)

    def account_for(self, party: Party) -> BankAccount | None:
        """The saved account behind the visible digits, when the name agrees with its holder."""
        digits = party.account_digits
        if len(digits) < 3:
            return None
        found = [
            a for a in self.accounts
            if (a.last4.endswith(digits[-4:]) or digits.endswith(a.last4))
            and _starts_alike(party.payee, payee_key(a.holder))
        ]
        return found[0] if len(found) == 1 else None

    def owner_of(self, party: Party) -> str | None:
        """The owner id a payment's other side belongs to, or None for someone outside."""
        account = self.account_for(party)
        if account is not None:
            return account.owner_id
        key = party.payee
        if not key:
            return self._owner_of_address(party)
        is_huf = "HUF" in key.split()
        key = " ".join(w for w in key.split() if w != "HUF")
        found = {
            owner
            for owner, names in self.names.items()
            if (owner in self.hufs) == is_huf
            and any(self._same(key, party, full) for full in names)
        }
        return found.pop() if len(found) == 1 else None

    def _owner_of_address(self, party: Party) -> str | None:
        """ICICI can print a UPI address without a name. It is a member's when another payment named
        them with it, or when it holds their name and surname.
        """
        if known := self.addresses.get(party.upi_id):
            return next(iter(known)) if len(known) == 1 else None
        address = re.sub(r"[^a-z]", "", party.upi_id)
        found = {
            owner for owner, names in self.names.items() if owner not in self.hufs
            for words in (n.lower().split() for n in names)
            if len(words) > 1 and len(words[0]) > 3 and words[0] in address
            and _sound(address.replace(words[0], "", 1)) == _sound(words[-1])
        } if party.how == "upi" and address else set()
        return found.pop() if len(found) == 1 else None

    def _same(self, key: str, party: Party, full: str) -> bool:
        words, known = key.split(), full.split()
        if key == full or _sound(key.replace(" ", "")) == _sound(known[0] + known[-1]):
            return True
        if _sound(words[0]) != _sound(known[0]) or len(known) < 2:
            return False
        if len(words) == 1:
            # A payee you named yourself in net banking, or a UPI address that has the surname.
            address = re.sub(r"[^a-z]", "", party.upi_id)
            return party.how in ("neft", "imps", "rtgs", "transfer") or known[-1][:4].lower() in address
        last = words[-1]
        return _sound(last) == _sound(known[-1]) or any(
            w.startswith(last) for w in known[1:]
        )

    def learn(self, parties: Iterable[Party]) -> None:
        """Note the UPI addresses of members, and add a differently spelled name when its address
        holds a member's name and surname.
        """
        for party in parties:
            address = re.sub(r"[^a-z]", "", party.upi_id)
            if party.how != "upi" or len(party.payee.split()) < 2:
                continue
            if owner := self.owner_of(party):
                if party.upi_id:
                    self.addresses.setdefault(party.upi_id, set()).add(owner)
                continue
            for owner, label in self.labels.items():
                first = re.sub(r"[^a-z]", "", label.lower())
                if owner in self.hufs or len(first) < 4 or first not in address:
                    continue
                rest = _sound(address.replace(first, "", 1))
                if rest and rest in {_sound(s) for s in self.surnames}:
                    self.names[owner].add(party.payee)


def _starts_alike(key: str, holder: str) -> bool:
    return bool(key) and bool(holder) and (
        _sound(key.split()[0]) == _sound(holder.split()[0])
        or _sound(key.replace(" ", "")).startswith(_sound(holder.split()[0]))
    )


def _add_huf(family: FamilyNames, pan_id: str, label: str, banked: set[str]) -> None:
    """A HUF's PAN. Its bank accounts say its name; the label is used only when none can be its own."""
    family.hufs.add(pan_id)
    family.labels[pan_id] = label
    names = family.names.setdefault(pan_id, set())
    words = [w for w in payee_key(label).split() if w != "HUF"]
    if len(words) > 1 and _sound(words[0]) not in banked:
        names.add(" ".join(words))


def load_family(conn: sqlite3.Connection, accounts: list[BankAccount]) -> FamilyNames:
    family = FamilyNames(accounts=accounts)
    for a in accounts:
        if a.owner_kind in (PERSON, HUF):
            if a.owner_kind == HUF:
                family.hufs.add(a.owner_id)
            words = [w for w in payee_key(a.holder).split() if w != "HUF"]
            family.names.setdefault(a.owner_id, set()).add(" ".join(words))
            family.labels[a.owner_id] = a.owner_label
            if len(words) > 1:
                family.surnames.add(words[-1])
    banked = {_sound(n.split()[0]) for h in family.hufs for n in family.names[h] if n}
    for pan, pan_id, label in conn.execute("SELECT pan, pan_id, label FROM pans"):
        if is_huf_pan(pan) or str(pan_id) in family.hufs:
            _add_huf(family, str(pan_id), str(label), banked)
            continue
        names = family.names.setdefault(str(pan_id), set())
        family.labels[str(pan_id)] = str(label)
        key = payee_key(str(label))
        names.update({key} if " " in key else {f"{key} {s}" for s in family.surnames})
    for name, owner_id in conn.execute("SELECT name, owner_id FROM bank_names"):
        family.names.setdefault(str(owner_id), set()).add(str(name))
    return family
