"""Bank statements: import, categories, family transfers and reconciliation with investments.

Everything here lives in its own `bank_*` tables (`schema.py`). Nothing writes ledger events, so net
worth, cost, XIRR and tax never depend on it.
"""
