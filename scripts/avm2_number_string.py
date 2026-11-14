"""AVM2/ECMAScript Number and Boolean String() formatting.

Force.toString and PhysParams.toString call String(value) in AVM2.
The recovered bytecode's string-concatenation structure is unchanged,
and the floating conversions below follow the ECMAScript shortest-roundtrip
decimal formatting conventions used for ActionScript's Number.

This does not implement locale conversions or Number.toPrecision(radix).
"""
from __future__ import annotations

from decimal import Decimal
import math


def as3_string(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, str):
        return value
    if not isinstance(value, (float, int)):
        return str(value)
    f = float(value)
    if math.isnan(f):
        return "NaN"
    if math.isinf(f):
        return "-Infinity" if f < 0 else "Infinity"
    if f == 0:
        return "0"
    # Python and AVM2 both use IEEE-754 binary64 shortest-roundtrip
    # for Number; reformat the Python shortest decimal at ECMA notation
    # thresholds: fixed [1e-6,1e21), exponent otherwise.
    sign = "-" if f < 0 else ""
    shortest = repr(abs(f)).lower()
    if 1e-6 <= abs(f) < 1e21:
        rendered = format(Decimal(shortest), "f")
        if "." in rendered:
            rendered = rendered.rstrip("0").rstrip(".")
        return sign + rendered
    # Scientific notation: one integer significand digit, no redundant
    # .0, no zero-padded exponent, explicit + for nonnegative exponent.
    if "e" not in shortest:
        return sign + shortest
    mantissa, exponent = shortest.split("e")
    mantissa = mantissa.rstrip("0").rstrip(".") if "." in mantissa else mantissa
    order = int(exponent)
    return sign + mantissa + "e" + ("+" if order >= 0 else "") + str(order)
