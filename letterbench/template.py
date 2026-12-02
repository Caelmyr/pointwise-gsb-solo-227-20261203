"""Stable serialized data for source-bound lettering evidence."""

import hashlib
import json
import re
import unicodedata

from .values import InputError,integer,text_value


GLYPH_TAG=re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,45}\Z")
MAX_GLYPHS=40
MAX_CONTOURS=30
MAX_POINTS=64


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(",",":"))


def glyph_name(raw):
    text=text_value(raw,"Glyph name",46)
    if not GLYPH_TAG.fullmatch(text):
        raise InputError("Use a short glyph name beginning with a letter or underscore.")
    return text


def codepoint(raw):
    value=integer(raw,"Glyph code point",32,0x10ffff)
    if 0xd800<=value<=0xdfff or unicodedata.category(chr(value)) in {"Cn","Cc","Cf"}:
        raise InputError("Choose an assigned character or a Private Use character.")
    return value


def csv_table(columns,rows):
    import csv
    from io import StringIO
    result=StringIO(newline="")
    writer=csv.writer(result)
    writer.writerow(columns)
    writer.writerows(rows)
    return result.getvalue().encode("utf-8")


def protocol_json(raw,label,limit=2*1024*1024):
    if not isinstance(raw,bytes) or len(raw)>limit:
        raise InputError(f"{label} exceeds its ordinary transfer limit.")
    try:
        target=json.loads(raw)
    except (ValueError,UnicodeError,RecursionError) as exc:
        raise InputError(f"The {label.lower()} is not valid JSON.") from exc
    if not isinstance(target,dict):
        raise InputError(f"The {label.lower()} must contain an object.")
    return target
