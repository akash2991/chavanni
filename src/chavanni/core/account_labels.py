"""Account label formatting shared by the API, MCP, previews and logs.

A PRAN is a personal number like a PAN: it is masked wherever an account label is built,
keeping only its last four characters. Other account identities (demat numbers, folios) are
shown as stored.
"""

from __future__ import annotations

from chavanni.core.secrets import mask_pran


def account_label(
    institution: str | None, external_id: str | None, kind: str | None = None
) -> str:
    """Display label for an account, masking an NPS account's PRAN.

    An account named only after its institution (a file with no account number) shows it once.
    """
    ext = str(external_id or "")
    if kind == "nps":
        ext = mask_pran(ext)
    inst = institution or ""
    if inst.strip() and inst.strip().casefold() == ext.strip().casefold():
        return inst
    return f"{inst} · {ext}"
