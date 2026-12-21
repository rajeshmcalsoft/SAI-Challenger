"""Track B (L3) test code, one file per SAI object type, collected through tests/poc/test_poc_l3.py."""

import pytest

# Before common is imported, so its helper asserts report their values too (test log and failures).
# The test_*.py files here are rewritten by pytest without this.
pytest.register_assert_rewrite(f"{__name__}.common")
