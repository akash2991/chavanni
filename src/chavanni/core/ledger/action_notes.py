"""Plain notes about share merger/demerger statement credits and fractions (issue #26)."""

from __future__ import annotations

from chavanni.core.account_labels import account_label
from chavanni.core.ledger.models import ONE, ZERO, Ledger, ReplayResult
from chavanni.core.number_format import plain_decimal as _plain


def share_action_statement_notes(
    ledger: Ledger, replay: ReplayResult, *, pan: str | None = None
) -> dict[tuple[int, int], str]:
    """Say when a statement's whole-share credit is less than the action's exact units.

    One note at most for each (action id, account id). `pan` keeps only that person's accounts.
    """
    totals = getattr(replay, "statement_share_credit_totals_by_action", {}) or {}
    out: dict[tuple[int, int], str] = {}
    for eff in getattr(replay, "share_action_effects", ()) or ():
        key = (eff.action_id, eff.account_id)
        credited = totals.get(key, ZERO)
        if credited <= ZERO:
            continue
        acc = ledger.accounts.get(eff.account_id)
        if pan is not None and (acc is None or acc.owner_pan != pan):
            continue
        label = account_label(acc.institution, acc.external_id, acc.kind) if acc is not None else "the account"
        action_word = "merger" if eff.action_kind == "MERGER" else "demerger"
        if credited < eff.units_after:
            diff = eff.units_after - credited
            if diff < ONE:
                out[key] = (
                    f"{label}: the statement credited {_plain(credited)} whole shares, while "
                    f"the {action_word} gives {_plain(eff.units_after)}. The fractional "
                    f"{_plain(diff)} share and any cash paid for it are not counted, and no cash "
                    "amount is guessed."
                )
            else:
                out[key] = (
                    f"{label}: the statement credited {_plain(credited)} shares, while the "
                    f"{action_word} gives {_plain(eff.units_after)}. The action's units are kept "
                    "once; any whole shares the statement shows beyond them stay as an unlinked "
                    "statement credit."
                )
        elif credited > eff.units_after:
            out[key] = (
                f"{label}: the statement credited {_plain(credited)} shares, more than the "
                f"{action_word}'s {_plain(eff.units_after)}. The larger number is kept once, "
                "never their sum."
            )
    return out
