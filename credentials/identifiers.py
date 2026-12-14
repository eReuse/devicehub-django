"""Unit identifiers and passports.

A passport is public, so it never carries a unit's serial number, IMEI or MAC address in full. It may
carry the last characters of the serial number, like the last digits of a bank card: enough to tell a
unit from another of the same model (a refurbished unit is unique after its repairs and upgrades), not
enough to rebuild the number. Users of the issuing institution see the full number on the passport page,
read from DeviceHub.

serial_hint must be the ONLY masking function of every output: if one showed the end and another the
start, together they would give the whole number.
"""
import re

MAX_VISIBLE = 4   # at most this many final characters are shown
MIN_HIDDEN = 6    # and at least this many stay hidden; a shorter number gets no hint
MASK = "••••"     # always the same length, so it does not tell how long the number is

_MAC = re.compile(r"^(?:[0-9a-f]{2}[:-]?){5}[0-9a-f]{2}$", re.I)
_UNIT_IDENTIFIER_WORDS = {"serial", "sn", "imei", "imei1", "imei2", "meid", "mac", "uuid", "hid", "chid", "hwid",
                          "iccid", "imsi"}


def _luhn(number):
    if not number or not isinstance(number, str) or not number.isdigit():
        return False
    total = 0
    for i, c in enumerate(reversed(number)):
        d = int(c) * (2 if i % 2 else 1)
        total += d - 9 if d > 9 else d
    return total % 10 == 0


def serial_hint(serial):
    """'5CD1234567XY' -> '••••67XY'. None for short numbers, and for anything that looks like a MAC address
    (its first half is the vendor, which is public) or an IMEI (8 digits of model and a check digit)."""
    if not serial:
        return None
    v = re.sub(r"\s+", "", str(serial))
    # placeholders that firmware or forms leave instead of a number
    if v.upper() in ("NA", "N/A", "NONE", "UNKNOWN", "DEFAULTSTRING", "TOBEFILLEDBYO.E.M.", "SYSTEMSERIALNUMBER",
                     "0123456789", "000000000000"):
        return None
    if _MAC.match(v) or (v.isdigit() and len(v) == 15 and _luhn(v)):
        return None
    visible = min(MAX_VISIBLE, len(v) - MIN_HIDDEN)
    return MASK + v[-visible:] if visible > 0 else None


def is_unit_identifier(key):
    """Field names of unit identifiers: 'serial', 'Serial Number', 'IMEI 2', 'wifi_mac', 'MAC address'..."""
    words = [w for w in re.split(r"[^a-z0-9]+", str(key).lower()) if w]
    joined = "".join(words)
    return bool(set(words) & _UNIT_IDENTIFIER_WORDS) or any(
        s in joined for s in ("serial", "imei", "macaddress", "wifimac", "bluetoothmac"))
