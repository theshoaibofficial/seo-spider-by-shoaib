"""Hreflang code validation: ISO 639-1 language, optional ISO 15924 script, optional ISO 3166-1 region.
Lists are loaded from vendor/ (downloaded from public datasets)."""
import csv
import json
import re
from pathlib import Path

V = Path(__file__).resolve().parent.parent / "vendor"
_langs, _regions = set(), set()


def _load():
    if _langs:
        return
    try:
        for row in csv.reader(open(V / "iso639.csv")):
            if row and len(row[0]) == 2:
                _langs.add(row[0].lower())
    except Exception:
        pass
    try:
        for c in json.load(open(V / "iso3166.json")):
            _regions.add(c["alpha-2"].lower())
    except Exception:
        pass
    _regions.add("419")          # Latin America, accepted by Google


def valid(code):
    _load()
    c = (code or "").strip().lower()
    if c == "x-default":
        return True
    parts = re.split(r"[-_]", c)
    if not parts or parts[0] not in _langs:
        return False
    rest = parts[1:]
    if rest and len(rest[0]) == 4 and rest[0].isalpha():   # script, e.g. zh-Hant
        rest = rest[1:]
    if not rest:
        return True
    if len(rest) == 1 and rest[0] in _regions:
        return True
    return False
