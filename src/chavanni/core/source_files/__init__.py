"""The files your data came from, as the ground truth: is each one still here, and does it still say
what the database says?

`verify.py` only reads and reports. `repair.py` is the separate step that saves missing originals and
row numbers, and it only ever adds: when a file and the database disagree, nothing is changed.
"""
