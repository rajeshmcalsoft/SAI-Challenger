"""The test files here are collected through tests/poc/test_poc_l3.py; do not collect them a second time.

Run them from there (select with -k). A file named here explicitly on the command line is still
collected by pytest and fails on missing fixtures.
"""

collect_ignore_glob = ["test_*.py"]
