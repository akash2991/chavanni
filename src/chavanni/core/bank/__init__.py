"""Bank statements: import, categories, family transfers and reconciliation with investments.

Everything here lives in its own `bank_*` tables (`schema.py`). Nothing writes ledger events, so
cost, XIRR and tax never depend on it. Net worth adds the printed balances (`money.py`).
"""
