import sys

# 32768-bit biguints have 9865 decimal digits
_MIN_INT_MAX_STR_DIGITS = 10_000
_current = sys.get_int_max_str_digits()
if _current and _current < _MIN_INT_MAX_STR_DIGITS:
    sys.set_int_max_str_digits(_MIN_INT_MAX_STR_DIGITS)
