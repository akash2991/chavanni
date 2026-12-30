"""How sure the tax returns, the insurance policies and the payments that repeat are."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator
from decimal import Decimal

from chavanni.core.bank import recurring as rep
from chavanni.core.bank.categories import NEEDS_REVIEW
from chavanni.core.bank.insurance import CURRENT, NOT_SEEN, PAPER_ONLY, Insurance, Policy
from chavanni.core.bank.insurance import MAYBE as MAYBE_CURRENT
from chavanni.core.bank.insurance_papers import POLICY
from chavanni.core.bank.recurring_payees import INSURANCE as INSURANCE_GROUP
from chavanni.core.confidence.evidence import BANK_STATEMENT, OWN_RECORD, TAX_PAPER
from chavanni.core.confidence.levels import (
    AMOUNT,
    ANSWER,
    CLAUDE,
    DOCUMENT,
    INSURANCE,
    PURPOSE,
    RECURRING,
    TAX,
    Level,
    Part,
    Rated,
    Step,
)
from chavanni.core.ledger.models import ZERO
from chavanni.core.tax_docs import returns as ret
from chavanni.core.tax_docs.compare import ComparisonLine
from chavanni.core.tax_docs.model import AIS, FORM_26AS, financial_year
from chavanni.core.tax_docs.store import SavedDocument

_RUPEE = Decimal(1)

# --- Tax -------------------------------------------------------------------------------------

# Parts of another line, or the money behind the gains: rating them too would count them twice.
_PARTS_OF_OTHERS = frozenset({"interest_savings", "interest_rest", "sales"})
# The payer or company reports these, so our own bank statement is a second source. Interest isn't
# here: the bank that printed the statement also reported it to the department.
_BANK_IS_SECOND = frozenset({"dividend", "rent"})

_FILED: dict[str, tuple[Level, str]] = {
    ret.MATCHED: (Level.DOCUMENTED, "The acknowledgment and the computation have the same figures."),
    ret.NO_COMPUTATION: (Level.DOCUMENTED, "The acknowledgment shows what was filed."),
    ret.NAMED: (Level.INFERRED, "Another computation names this return, but its acknowledgment isn't here."),
    ret.ASSUMED: (Level.INFERRED, "Only a computation is here. It is taken as what was filed."),
    ret.WHICH_NOT_KNOWN: (Level.ESTIMATED, "There are several computations, and nothing says which was filed."),
    ret.DIFFERS: (Level.UNKNOWN, "The acknowledgment has other figures than the computation."),
    ret.NOT_KNOWN: (Level.UNKNOWN, "No return is here for this year."),
}


def rate_year(year: ret.TaxYear, lines: Iterable[ComparisonLine]) -> Iterator[Rated]:
    owner, fy = year.owner, financial_year(year.assessment_year)
    link = f"/tax?tab=returns&pan_id={owner.id}"
    level, reason = _FILED[year.status]
    needs = Step(DOCUMENT, "The filed return's acknowledgment (ITR-V)")
    if year.status == ret.DIFFERS:
        needs = Step(DOCUMENT, "The computation of the return that was filed")

    def rated(code: str, name: str, amount: Decimal | None, part: Part, apart: Decimal | None = None) -> Rated:
        return Rated(
            key=f"tax-{owner.id}-{fy}-{code}", area=TAX, owner_id=owner.id, name=f"{name}, {fy}", amount=amount,
            parts=(part,), fix=f"tax:{owner.id}:{fy}:{part.step.text if part.step else ''}",
            fix_name=f"{owner.label}'s tax return for {fy}", fy=fy, link=link,
            difference=apart,
        )

    yield rated("filed", "Tax for the year", year.filed("tax_total"), Part(AMOUNT, level, reason, (TAX_PAPER,), needs))
    for line in lines:
        if line.code not in _PARTS_OF_OTHERS and (line.official.amount or line.filed.amount):
            amount = line.filed.amount if line.filed.amount is not None else line.official.amount
            part = _tax_line(line, filed=(level, reason, needs))
            yield rated(line.code, line.label, amount, part, line.difference if part.level is Level.UNKNOWN else None)


def _tax_line(line: ComparisonLine, *, filed: tuple[Level, str, Step]) -> Part:
    official, returned = line.official.amount, line.filed.amount
    if official is not None and returned is not None and abs(official - returned) > _RUPEE:
        if line.difference is not None and not line.notes:
            return Part(
                AMOUNT, Level.UNKNOWN, "The department and the return have different amounts.", (TAX_PAPER,),
                Step(CLAUDE, "Find which payer's amount differs"),
            )
        why = line.notes[0] if line.notes else "They differ by a few rupees of rounding."
        return Part(
            AMOUNT, Level.INFERRED, f"The department and the return differ. {why}", (TAX_PAPER,),
            Step(CLAUDE, "Check that this explains the whole difference"),
        )
    both = official is not None and returned is not None
    if both and line.code == "refund":
        return Part(
            AMOUNT, Level.PROVEN, "The department paid what the return asked for.", ("Filed return", "Department's list")
        )
    known = official if official is not None else returned
    if line.code in _BANK_IS_SECOND and line.bank is not None and known is not None and abs(line.bank - known) <= _RUPEE:
        return Part(AMOUNT, Level.PROVEN, "The tax papers and the bank agree.", (TAX_PAPER, BANK_STATEMENT))
    if both:
        return Part(
            AMOUNT, Level.DOCUMENTED,
            "The return and the department agree. A return is made from the department's list, so that is one source.",
            (TAX_PAPER,), Step(DOCUMENT, "The payer's own certificate"),
        )
    if official is not None:
        return Part(
            AMOUNT, Level.DOCUMENTED, "The department's list shows it.", (TAX_PAPER,), Step(DOCUMENT, "The filed return")
        )
    level, reason, needs = filed
    if level < Level.DOCUMENTED:
        return Part(AMOUNT, level, f"Only the computation has it. {reason}", (TAX_PAPER,), needs)
    return Part(
        AMOUNT, Level.DOCUMENTED, "The filed return has it.", (TAX_PAPER,), Step(DOCUMENT, "The payer's own certificate")
    )


def tax_payments(documents: Iterable[SavedDocument]) -> set[tuple[str, int]]:
    """(owner, whole rupees) of every tax payment and refund that a tax paper prints."""
    found = set()
    for d in documents:
        for f in d.doc.figures:
            paid = f.code == "self_assessment_tax" or (f.code == "refund_paid" and d.doc.kind in (AIS, FORM_26AS))
            if paid and f.amount:
                found.add((d.owner.id, round(f.amount)))
    return found


# --- Insurance -------------------------------------------------------------------------------


def rate_insurance(insurance: Insurance) -> Iterator[Rated]:
    """Each policy that goes on, or may, by what it costs a year. Its payments are rated in Bank."""
    for p in insurance.policies:
        if p.state not in (CURRENT, MAYBE_CURRENT, NOT_SEEN, PAPER_ONLY) or (p.paper and p.paper.finished):
            continue
        amount, purpose = _policy_parts(p)
        premium = p.paper.paper.premium if p.paper else None
        yearly = p.item.yearly if p.item else premium.amount if premium else None
        name = p.name if not p.paper else p.paper.paper.name or p.name
        key = f"paper-{p.paper.paper.id}" if p.paper else f"txn-{p.id}"
        yield Rated(
            key=f"policy-{key}", area=INSURANCE, owner_id=p.owner_id, name=name, amount=yearly,
            parts=(amount, purpose), fix=f"policy:{key}", fix_name=name, link="/insurance",
        )


def _policy_parts(p: Policy) -> tuple[Part, Part]:
    paper = p.paper.paper if p.paper else None
    policy = Step(DOCUMENT, "The policy, or its newest renewal notice")
    printed = paper.premium.amount if paper and paper.premium and paper.source == POLICY else None
    paid = {t.amount for t in p.payments if t.id > 0}
    if p.state == NOT_SEEN:
        amount = Part(
            AMOUNT, Level.ESTIMATED, "The last premium seen. The bank no longer shows it, so a card may pay it.",
            (BANK_STATEMENT,), Step(DOCUMENT, "The newest premium receipt, or the card statement"),
        )
    elif printed is not None and printed in paid:
        amount = Part(AMOUNT, Level.PROVEN, "The policy and the bank have the same premium.", ("Policy papers", BANK_STATEMENT))
    elif printed is not None and p.state == PAPER_ONLY:
        amount = Part(
            AMOUNT, Level.INFERRED, "The policy has the premium, but no payment for it is found.", ("Policy papers",),
            Step(DOCUMENT, "The premium receipt"),
        )
    elif paid and p.item and not p.item.estimated:
        amount = Part(AMOUNT, Level.DOCUMENTED, "The bank statement shows the premium.", (BANK_STATEMENT,), policy)
    else:
        amount = Part(AMOUNT, Level.ESTIMATED, "The premium is typed in, or worked out from fewer payments.", (OWN_RECORD,), policy)
    if paper and paper.source == POLICY:
        purpose = Part(PURPOSE, Level.PROVEN, "The policy's papers say what it covers.", ("Policy papers",))
    elif p.state == MAYBE_CURRENT:
        purpose = Part(PURPOSE, Level.ESTIMATED, "It isn't sure that this policy goes on.", (), policy)
    elif paper:
        purpose = Part(
            PURPOSE, Level.INFERRED, "Only notes or a proposal say what it covers, not the policy.", ("Notes",), policy
        )
    elif p.chosen:
        purpose = Part(PURPOSE, Level.INFERRED, "What it covers was typed in, without the policy.", (OWN_RECORD,), policy)
    else:
        purpose = Part(PURPOSE, Level.ESTIMATED, "What it covers is a guess from the insurer's name.", (), policy)
    return amount, purpose


# --- What repeats ----------------------------------------------------------------------------

_WHY_MAYBE = {
    rep.TOO_FEW: "Paid too few times to be sure that it repeats.",
    rep.OWN_ACCOUNT: "It goes to an account of the same name, which may be your own.",
    rep.MAYBE_FAMILY: "It may be money for a relative rather than a bill.",
    rep.OLD_STATEMENT: "The statements are too old to show whether it goes on.",
}


def rate_recurring(found: rep.Found, said: Collection[int]) -> Iterator[Rated]:
    """By what each costs a year. Premiums are in Insurance. `said` are payments the person named."""
    for items, sure in ((found.items, True), (found.maybe, False), (found.by_card, False)):
        for i in items:
            if i.group == INSURANCE_GROUP or i.yearly <= ZERO:
                continue
            yield Rated(
                key=f"repeats-{i.id}", area=RECURRING, owner_id=i.owner_id, name=i.name, amount=i.yearly,
                parts=_repeats(i, sure=sure, said=said), fix=f"repeats:{i.id}", fix_name=i.name, link="/recurring",
                txn_ids=tuple(t.id for t in i.payments if t.id > 0),
            )


def _repeats(i: rep.Item, *, sure: bool, said: Collection[int]) -> tuple[Part, Part]:
    ask = Step(ANSWER, "Say whether it still repeats, and how much it is")
    if i.estimated or i.known is not None or i.standing == rep.UNSEEN:
        amount = Part(AMOUNT, Level.ESTIMATED, "The yearly cost is an estimate.", (BANK_STATEMENT,), ask)
    elif i.average is not None:
        amount = Part(
            AMOUNT, Level.INFERRED, "The amount changes, so the yearly cost is an average.", (BANK_STATEMENT,), ask
        )
    else:
        amount = Part(AMOUNT, Level.DOCUMENTED, "The bank statement shows the last amount.", (BANK_STATEMENT,), ask)
    if not i.confirmed and i.payments and i.payments[0].category == NEEDS_REVIEW:
        repeats = Part(
            PURPOSE, Level.UNKNOWN, "It seems to repeat, but nothing says what it is for.", (BANK_STATEMENT,),
            Step(ANSWER, "Say what this is for"),
        )
    elif not sure:
        why = _WHY_MAYBE.get(i.why, "It isn't clear that this repeats.")
        repeats = Part(PURPOSE, Level.ESTIMATED, why, (BANK_STATEMENT,), ask)
    elif i.standing == rep.MISSED:
        repeats = Part(PURPOSE, Level.ESTIMATED, "The last one that was due isn't in the bank.", (BANK_STATEMENT,), ask)
    elif i.confirmed and i.payments and i.payments[0].id in said:
        repeats = Part(PURPOSE, Level.PROVEN, "You said that it repeats.", ("You",))
    elif i.confirmed:
        repeats = Part(
            PURPOSE, Level.INFERRED, "Marked as repeating, but not recorded as your own answer.", (OWN_RECORD,), ask
        )
    else:
        repeats = Part(PURPOSE, Level.INFERRED, "Worked out from how often it was paid.", (BANK_STATEMENT,), ask)
    return amount, repeats
