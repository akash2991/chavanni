"""Bank text made safe to show: no full account, card or phone number, and no PAN."""

from __future__ import annotations

import re

from chavanni.core.log_redaction import redact_text

# Account numbers have 9 digits or more, phone numbers 10; amounts and dates in narrations fewer.
_LONG_NUMBER_RE = re.compile(r"\d{5,}(\d{4})")


def masked(text: str) -> str:
    return _LONG_NUMBER_RE.sub(r"••\1", redact_text(text))
