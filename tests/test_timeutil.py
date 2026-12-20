"""Offline checks for parsers/timeutil.py (no network)."""
import datetime
import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from parsers.timeutil import infer_year, local_datetime_from_ms

D = datetime.date

# infer_year: December run reads January as next year, recent past as this year
assert infer_year(1, 14, today=D(2026, 12, 20)) == D(2027, 1, 14)
assert infer_year(12, 31, today=D(2026, 12, 20)) == D(2026, 12, 31)
assert infer_year(12, 10, today=D(2026, 12, 20)) == D(2026, 12, 10)   # 10 days ago, within grace
assert infer_year(9, 1, today=D(2026, 12, 20)) == D(2027, 9, 1)       # >60 days ago -> next year
# Just after New Year, "Dec 30" is the show from last week, not next December
assert infer_year(12, 30, today=D(2027, 1, 5)) == D(2026, 12, 30)
# Leap day resolves to the next year that has one; impossible dates give None
assert infer_year(2, 29, today=D(2027, 6, 1)) == D(2028, 2, 29)
assert infer_year(2, 30, today=D(2027, 6, 1)) is None

# local_datetime_from_ms: Central time regardless of the machine's zone
evening_cst = local_datetime_from_ms(1798592400000)        # 2026-12-30 01:00 UTC
assert (evening_cst.date(), evening_cst.hour) == (D(2026, 12, 29), 19), evening_cst
evening_cdt = local_datetime_from_ms(1783468800000)        # 2026-07-08 00:00 UTC
assert (evening_cdt.date(), evening_cdt.hour) == (D(2026, 7, 7), 19), evening_cdt

print('test_timeutil: all checks passed')
