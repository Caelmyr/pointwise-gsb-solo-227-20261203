"""Film-output strip alignment proof (出片校样).

The work-card order carries the real paper-ruler readings and the promised
strings.  Every reading below is taken from the *actual* TTF bytes selected
for the check (the retained face, an Import-returned receipt, or an uploaded
same-kind face), never from a redrawn line or a per-strip layout setting.

Two station positioning methods are modelled over the same binary:

``old_pair``
    The legacy output station can only read one shared adjacent-pair table
    (the TrueType ``kern`` table).  The same ordered pair always receives the
    same adjustment; the station cannot see words, rows or context.

``new_context``
    The new station reads the current font's context positioning (OpenType
    GPOS: pair positioning plus contextual / chained-context rules).  A small
    dependency-free interpreter evaluates the tables the bench emits and the
    common constructs in swapped real faces.  When ``uharfbuzz`` is present it
    also runs the real HarfBuzz shaper as an independent oracle and records
    whether the two readings agree.

The geometry is measured from the fixed first point (the first pen origin on
the paper) to the final actual advance after the last glyph.  Ink bounding
widths are reported for reference only and never decide the verdict.
"""

from io import BytesIO
from uuid import uuid4

from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables._k_e_r_n import KernTable_format_0
from fontTools.varLib.instancer import instantiateVariableFont

from . import fontio, proofs
from .template import canonical, csv_table, digest
from .values import InputError, integer, mapping, now_iso, record_id, sequence, text_value, value_range


SCHEMA_TICKET = "letterbench.strip-ticket.v1"
SCHEMA_MEASURE = "letterbench.strip-measure.v1"
STATION_OLD = "old_pair"
STATION_NEW = "new_context"
DEFAULT_FEATURES = ("kern", "calt")
PAIR_VALUE_LIMIT = 2000

INSTALL_SQL = """
CREATE TABLE IF NOT EXISTS strip_order(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), face TEXT NOT NULL REFERENCES retained(id),
 title TEXT NOT NULL, ticket TEXT NOT NULL, ticket_sha TEXT NOT NULL, policy TEXT NOT NULL,
 plan TEXT, plan_sha TEXT, release_font TEXT, release_sha TEXT, release_stamp TEXT, stamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS strip_check(
 id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES strip_order(id), project TEXT NOT NULL REFERENCES project(id),
 kind TEXT NOT NULL, source_label TEXT NOT NULL, receipt TEXT REFERENCES received(id),
 font_key TEXT NOT NULL, font_sha TEXT NOT NULL, report TEXT NOT NULL, report_sha TEXT NOT NULL, stamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS strip_check_order ON strip_check(order_id,stamp);
"""


# The teaching paper ruler given with this order (gsb_solo_227_2).  Every figure
# is a original-image column/row reading; 100 original units == 1000 design
# units (factor 10).  A and B are the saved LetterBench paper-pattern glyphs
# frame (U+E101) and stairs (U+E102), each with a 1000-unit advance at wght 100.
TEACHING_TICKET = {
    "schema": SCHEMA_TICKET,
    "order_ref": "gsb_solo_227_2",
    "title": "教学纸尺工卡 · ABA / BAB 出片校样",
    "ruler": {
        "kind": "teaching-paper-ruler",
        "scale": {"original_units": 100, "design_units": 1000},
        "first_column": 55,
        "evidence": {
            "source": "Order statement for gsb_solo_227_2 (teaching paper ruler)",
            "witness": (
                "教学纸尺每100原像对应1000设计单位；两行固定首点均在原列55；"
                "第一行原行166的终尺在原列340；第二行原行337的终尺在原列370。"
            ),
            "readings": {
                "first_column": 55,
                "row_1_native_row": 166,
                "row_1_end_column": 340,
                "row_2_native_row": 337,
                "row_2_end_column": 370,
            },
        },
    },
    "weight": 100,
    "tolerance_design": 2,
    "old_priority": "R1",
    "glyphs": [
        {"label": "A", "name": "frame", "codepoint": 0xE101},
        {"label": "B", "name": "stairs", "codepoint": 0xE102},
    ],
    "rows": [
        {"id": "R1", "label": "第一行 · ABA", "native_row": 166, "text": "ABA",
         "codes": [0xE101, 0xE102, 0xE101], "end_column": 340},
        {"id": "R2", "label": "第二行 · BAB", "native_row": 337, "text": "BAB",
         "codes": [0xE102, 0xE101, 0xE102], "end_column": 370},
    ],
}


def teaching_ticket():
    """A fresh, mutable copy of the committed teaching order."""
    return json_loads(canonical(TEACHING_TICKET))


def json_loads(text):
    import json
    return json.loads(text)


def install(conn):
    conn.executescript(INSTALL_SQL)


# ---------------------------------------------------------------------------
# Ticket validation and ruler geometry
# ---------------------------------------------------------------------------

def _number(value, label, low=-100000.0, high=100000.0):
    return value_range(value, label, low, high)


def normalize_ticket(raw):
    """Validate a work-card ticket and fill derived ruler geometry.

    Malformed types/ranges raise InputError (HTTP 400).  A missing ruler block
    is *not* raised: the measurement then records the distinct
    ``ruler_evidence_missing`` finding and still returns the real advances.
    """
    doc = mapping(raw, "Strip proof work-card ticket")
    ticket = {
        "schema": SCHEMA_TICKET,
        "order_ref": text_value(doc.get("order_ref", "local-strip-order"), "Order reference", 90),
        "title": text_value(doc.get("title", "Strip alignment proof"), "Work-card title", 120),
        "weight": integer(doc.get("weight", 100), "Proof weight", 1, 10000),
        "tolerance_design": _number(doc.get("tolerance_design", 2), "Ruler tolerance", 0, 10000),
        "old_priority": text_value(doc.get("old_priority", "R1"), "Old-station priority row", 24),
        "glyphs": [],
        "rows": [],
        "ruler": None,
    }
    glyphs = sequence(doc.get("glyphs", TEACHING_TICKET["glyphs"]), "Ticket glyph dictionary", 1, 40)
    seen_codes = set()
    for item in glyphs:
        g = mapping(item, "Ticket glyph")
        cp = fontio.codepoint(g.get("codepoint"))
        if cp in seen_codes:
            raise InputError("Each ticket glyph needs a distinct code point.")
        seen_codes.add(cp)
        ticket["glyphs"].append({
            "label": text_value(g.get("label", chr(cp)), "Glyph label", 12),
            "name": text_value(g.get("name", f"u{cp:04x}"), "Glyph name", 46),
            "codepoint": cp,
        })
    rows = sequence(doc.get("rows"), "Promised work-card rows", 1, 12)
    seen_ids = set()
    for item in rows:
        row = mapping(item, "Promised ruler row")
        rid = text_value(row.get("id"), "Row id", 24)
        if rid in seen_ids:
            raise InputError("Each work-card row needs a unique id.")
        seen_ids.add(rid)
        codes = [fontio.codepoint(cp) for cp in sequence(row.get("codes"), "Row character codes", 1, 64)]
        ticket["rows"].append({
            "id": rid,
            "label": text_value(row.get("label", rid), "Row label", 80),
            "native_row": integer(row.get("native_row", 0), "Original paper row", 0, 100000),
            "text": text_value(row.get("text", "".join(chr(c) for c in codes)), "Row notation", 64, required=False),
            "codes": codes,
            "end_column": _number(row.get("end_column"), "Terminal ruler original column", -100000, 100000),
        })
    if ticket["old_priority"] not in seen_ids:
        ticket["old_priority"] = ticket["rows"][0]["id"]
    ruler = doc.get("ruler")
    if ruler is not None:
        r = mapping(ruler, "Paper ruler calibration")
        scale = mapping(r.get("scale", {}), "Ruler scale")
        if "design_per_original" in scale:
            factor = _number(scale["design_per_original"], "Design units per original unit", 0.0001, 100000)
            original_units = scale.get("original_units", 1)
            design_units = scale.get("design_units", round(factor))
        else:
            original_units = _number(scale.get("original_units", 100), "Original units in scale span", 0.0001, 100000)
            design_units = _number(scale.get("design_units", 1000), "Design units in scale span", 0.0001, 1000000)
            factor = design_units / original_units
        first_column = _number(r.get("first_column"), "Fixed first-point original column", -100000, 100000)
        evidence = r.get("evidence")
        ticket["ruler"] = {
            "kind": text_value(r.get("kind", "paper-ruler"), "Ruler kind", 60),
            "scale": {"original_units": original_units, "design_units": design_units,
                      "design_per_original": round(factor, 9)},
            "first_column": first_column,
            "evidence": evidence if isinstance(evidence, dict) else None,
        }
    return ticket


def ruler_geometry(ticket):
    """Derived design coordinates for every promised row, or None without ruler."""
    ruler = ticket.get("ruler")
    if not ruler:
        return None
    factor = ruler["scale"]["design_per_original"]
    start_x = ruler["first_column"] * factor
    rows = []
    for row in ticket["rows"]:
        target_end = row["end_column"] * factor
        rows.append({
            "row_id": row["id"],
            "start_design_x": round(start_x, 6),
            "target_end_design_x": round(target_end, 6),
            "required_advance": round(target_end - start_x, 6),
            "end_column": row["end_column"],
        })
    return {"factor": factor, "first_column": ruler["first_column"],
            "start_design_x": round(start_x, 6), "rows": rows}


def ruler_findings(ticket, geometry):
    findings = []
    ruler = ticket.get("ruler")
    if ruler is None or geometry is None:
        findings.append({"code": "ruler_evidence_missing", "severity": "block",
                         "detail": "No paper-ruler calibration or first/terminal readings were bound to this order.",
                         "missing": ["ruler.scale", "ruler.first_column", "rows[].end_column"]})
        return findings
    missing = []
    if not ruler.get("evidence"):
        missing.append("ruler.evidence witness/source")
    for row in ticket["rows"]:
        if not row.get("native_row"):
            missing.append(f"rows[{row['id']}].native_row")
    if missing:
        findings.append({"code": "ruler_evidence_witness_incomplete", "severity": "warn",
                         "detail": "The numeric ruler readings are present but the original ruler witness is not fully bound.",
                         "missing": missing})
    return findings


# ---------------------------------------------------------------------------
# Actual font reading and the two station positioning models
# ---------------------------------------------------------------------------

def open_measure_font(raw, weight):
    """Open any small TrueType face for measurement, instancing wght at weight."""
    if not isinstance(raw, bytes) or len(raw) < 28 or len(raw) > fontio.MAX_FONT * 4:
        raise InputError("Choose a nonempty TrueType TTF within the local font size limit.")
    if raw[:4] not in (b"\x00\x01\x00\x00", b"true", b"OTTO"):
        raise InputError("The supplied file is not a readable TrueType/OpenType font.")
    try:
        font = TTFont(BytesIO(raw), lazy=False, ignoreDecompileErrors=False, recalcTimestamp=False)
        for tag in ("cmap", "hmtx", "head", "maxp"):
            if tag not in font:
                raise InputError(f"The font is missing the required {tag} table.")
        axis = None
        if "fvar" in font:
            axes = font["fvar"].axes
            if len(axes) == 1 and axes[0].axisTag == fontio.AXIS_TAG:
                a = axes[0]
                axis = {"tag": a.axisTag, "min": a.minValue, "default": a.defaultValue, "max": a.maxValue}
                wanted = value_range(weight, "Proof weight", a.minValue, a.maxValue)
                if wanted != a.defaultValue:
                    instantiateVariableFont(font, {fontio.AXIS_TAG: wanted}, inplace=True)
    except InputError:
        raise
    except Exception as exc:  # TTLibError, struct errors, etc.
        raise InputError("The supplied font could not be read as a TrueType face.") from exc
    return font, axis


def kern_pair_map(font):
    """The one shared adjacent-pair table the old station can read (legacy kern)."""
    pairs = {}
    info = {"present": "kern" in font, "subtables": 0, "formats": [], "pair_count": 0}
    if "kern" not in font:
        return pairs, info
    table = font["kern"]
    for sub in getattr(table, "kernTables", []) or []:
        info["subtables"] += 1
        fmt = getattr(sub, "format", None)
        info["formats"].append(fmt)
        store = getattr(sub, "kernTable", None)
        if isinstance(store, dict):  # format 0: {(left_glyph, right_glyph): value}
            for key, value in store.items():
                if isinstance(key, tuple) and len(key) == 2:
                    pairs[(str(key[0]), str(key[1]))] = int(value)
        else:
            raw_pairs = getattr(sub, "kern", None)  # rare format 2 mapping
            if isinstance(raw_pairs, dict):
                for key, value in raw_pairs.items():
                    if isinstance(key, tuple) and len(key) == 2:
                        pairs[(str(key[0]), str(key[1]))] = int(value)
    info["pair_count"] = len(pairs)
    return pairs, info


def _coverage_glyphs(coverage):
    if coverage is None:
        return []
    if getattr(coverage, "Format", 1) == 1:
        return [str(g) for g in getattr(coverage, "glyphs", [])]
    glyphs = []
    for record in getattr(coverage, "RangeRecord", []) or []:
        start = int(record.StartGlyphID) if hasattr(record, "StartGlyphID") else int(record.start)
        end = int(record.EndGlyphID) if hasattr(record, "EndGlyphID") else int(record.end)
        glyphs.extend(str(g) for g in range(start, end + 1))
    return glyphs


def _class_map(class_def):
    """glyph name -> class id for a decompiled GPOS ClassDef."""
    result = {}
    if class_def is None:
        return result
    fmt = getattr(class_def, "Format", 1)
    if fmt == 1:
        for rec in getattr(class_def, "ClassRecord", []) or []:
            result[str(rec.Glyph)] = int(rec.Class)
    else:
        for rec in getattr(class_def, "ClassRangeRecord", []) or []:
            start = int(rec.Start) if hasattr(rec, "Start") else int(rec.StartGlyphID)
            end = int(rec.End) if hasattr(rec, "End") else int(rec.EndGlyphID)
            cls = int(rec.Class)
            for gid in range(start, end + 1):
                result[str(gid)] = cls
    return result


def _apply_value_record(vr, state, target, trace, where):
    if vr is None:
        return
    if getattr(vr, "XPlacement", 0):
        state["shift"][target] += int(vr.XPlacement)
        trace.append({"at": target, "kind": "XPlacement", "value": int(vr.XPlacement), "where": where})
    if getattr(vr, "XAdvance", 0):
        state["advance_extra"][target] += int(vr.XAdvance)
        trace.append({"at": target, "kind": "XAdvance", "value": int(vr.XAdvance), "where": where})


def _apply_single_lookup(lookup, target, names, state, trace, where):
    if lookup is None or getattr(lookup, "LookupType", None) != 1:
        return
    for sub in lookup.SubTable:
        coverage = set(_coverage_glyphs(getattr(sub, "Coverage", None)))
        if names[target] not in coverage:
            continue
        if getattr(sub, "Format", 1) == 1:
            _apply_value_record(getattr(sub, "Value", None), state, target, trace, where)
        else:
            glyphs = _coverage_glyphs(getattr(sub, "Coverage", None))
            idx = glyphs.index(names[target]) if names[target] in glyphs else 0
            values = getattr(sub, "Values", []) or []
            if idx < len(values):
                _apply_value_record(values[idx], state, target, trace, where)


def _apply_pair_lookup(lookup, names, state, trace, where):
    if lookup is None or getattr(lookup, "LookupType", None) != 2:
        return
    n = len(names)
    for sub in lookup.SubTable:
        fmt = getattr(sub, "Format", 1)
        if fmt == 1:
            cov = _coverage_glyphs(getattr(sub, "Coverage", None))
            cov_index = {g: i for i, g in enumerate(cov)}
            for i in range(n - 1):
                left, right = names[i], names[i + 1]
                ci = cov_index.get(left)
                if ci is None:
                    continue
                pair_sets = getattr(sub, "PairSet", []) or []
                if ci >= len(pair_sets) or pair_sets[ci] is None:
                    continue
                for pvr in getattr(pair_sets[ci], "PairValueRecord", []) or []:
                    if str(pvr.SecondGlyph) != right:
                        continue
                    _apply_value_record(pvr.Value1, state, i, trace, f"{where}:pair {left}|{right}")
                    _apply_value_record(pvr.Value2, state, i + 1, trace, f"{where}:pair {left}|{right}")
        elif fmt == 2:
            class1 = _class_map(getattr(sub, "ClassDef1", None))
            class2 = _class_map(getattr(sub, "ClassDef2", None))
            sets = getattr(sub, "ClassPairSet", []) or []
            for i in range(n - 1):
                c1, c2 = class1.get(names[i], 0), class2.get(names[i + 1], 0)
                if c1 >= len(sets) or sets[c1] is None:
                    continue
                records = getattr(sets[c1], "ClassPairValueRecord", []) or []
                if c2 >= len(records):
                    continue
                rec = records[c2]
                _apply_value_record(getattr(rec, "Value1", None), state, i, trace,
                                    f"{where}:class-pair {names[i]}|{names[i+1]}")
                _apply_value_record(getattr(rec, "Value2", None), state, i + 1, trace,
                                    f"{where}:class-pair {names[i]}|{names[i+1]}")


def _chain3_matches(sub, names):
    """Yield (anchor_k, record_target_offsets) for ChainContextPos format 3.

    The emitted rule stores the marked (positioned) glyph in InputCoverage and
    the preceding sequence in BacktrackCoverage (nearest predecessor first).
    Matching is validated against real HarfBuzz shaping over every A/B string.
    """
    back = [set(_coverage_glyphs(c)) for c in getattr(sub, "BacktrackCoverage", []) or []]
    inputs = [set(_coverage_glyphs(c)) for c in getattr(sub, "InputCoverage", []) or []]
    ahead = [set(_coverage_glyphs(c)) for c in getattr(sub, "LookAheadCoverage", []) or []]
    bcount, icount, acount = len(back), len(inputs), len(ahead)
    n = len(names)
    for k in range(n):
        ok = True
        for t in range(icount):
            if k + t >= n or names[k + t] not in inputs[t]:
                ok = False
                break
        if not ok:
            continue
        for j in range(bcount):
            pos = k - 1 - j
            if pos < 0 or names[pos] not in back[j]:
                ok = False
                break
        if not ok:
            continue
        for j in range(acount):
            pos = k + icount + j
            if pos >= n or names[pos] not in ahead[j]:
                ok = False
                break
        if ok:
            yield k


def _context_matches_type5(sub, names):
    """ContextPos format 1: Coverage is the first rule glyph; Rule.Input follows."""
    coverage = set(_coverage_glyphs(getattr(sub, "Coverage", None)))
    n = len(names)
    for k in range(n):
        if names[k] not in coverage:
            continue
        for ruleset in getattr(sub, "RuleSet", []) or []:
            for rule in getattr(ruleset, "Rule", []) or []:
                following = [str(g) for g in getattr(rule, "Input", []) or []]
                count = int(getattr(rule, "GlyphCount", len(following) + 1))
                if k + count > n:
                    continue
                if all(names[k + 1 + t] == following[t] for t in range(min(len(following), count - 1))):
                    yield k, rule


def _apply_context_lookup(lookup, names, gpos, state, trace, where):
    if lookup is None or getattr(lookup, "LookupType", None) not in (5, 8):
        return
    lookups = gpos.LookupList.Lookup if gpos is not None else []
    for sub in lookup.SubTable:
        ltype = getattr(lookup, "LookupType", None)
        fmt = getattr(sub, "Format", None)
        if ltype == 8 and fmt == 3:
            for k in _chain3_matches(sub, names):
                for rec in getattr(sub, "PosLookupRecord", []) or []:
                    target = k + int(rec.SequenceIndex)
                    ref = lookups[int(rec.LookupListIndex)] if int(rec.LookupListIndex) < len(lookups) else None
                    trace.append({"at": target, "kind": "context-chain3", "where": where, "anchor": k,
                                  "lookup": int(rec.LookupListIndex)})
                    if getattr(ref, "LookupType", None) == 1:
                        _apply_single_lookup(ref, target, names, state, trace, f"{where}->SP{rec.LookupListIndex}")
                    else:
                        _apply_pair_lookup(ref, names, state, trace, f"{where}->Pair{rec.LookupListIndex}")
        elif ltype == 5 and fmt == 1:
            for k, rule in _context_matches_type5(sub, names):
                for rec in getattr(rule, "LookupRecord", []) or []:
                    target = k + int(rec.SequenceIndex)
                    ref = lookups[int(rec.LookupListIndex)] if int(rec.LookupListIndex) < len(lookups) else None
                    trace.append({"at": target, "kind": "context5", "where": where, "anchor": k,
                                  "lookup": int(rec.LookupListIndex)})
                    if getattr(ref, "LookupType", None) == 1:
                        _apply_single_lookup(ref, target, names, state, trace, f"{where}->SP{rec.LookupListIndex}")
                    else:
                        _apply_pair_lookup(ref, names, state, trace, f"{where}->Pair{rec.LookupListIndex}")
        # Other context formats are accepted by the HarfBuzz cross-check but
        # not interpreted by the small built-in engine.


def gpos_feature_indices(gpos, tags=DEFAULT_FEATURES):
    if gpos is None:
        return []
    wanted = set(tags)
    indices = []
    for record in getattr(gpos.FeatureList, "FeatureRecord", []) or []:
        if str(record.FeatureTag) in wanted:
            for idx in getattr(record.Feature, "LookupListIndex", []) or []:
                if int(idx) not in indices:
                    indices.append(int(idx))
    return indices


def shape_new_context(font, names):
    """Evaluate the font's default context positioning for one glyph sequence."""
    hmtx = font["hmtx"].metrics
    base = [int(hmtx[n][0]) for n in names]
    state = {"advance_extra": [0] * len(names), "shift": [0] * len(names)}
    trace = []
    gpos = font["GPOS"].table if "GPOS" in font else None
    applied_features = []
    if gpos is not None:
        applied_features = [str(r.FeatureTag) for r in gpos.FeatureList.FeatureRecord
                            if str(r.FeatureTag) in set(DEFAULT_FEATURES)]
        lookups = gpos.LookupList.Lookup
        for li in gpos_feature_indices(gpos):
            if li >= len(lookups):
                continue
            lookup = lookups[li]
            ltype = getattr(lookup, "LookupType", None)
            where = f"GPOS lookup {li} (type {ltype})"
            if ltype == 1:
                for i in range(len(names)):
                    _apply_single_lookup(lookup, i, names, state, trace, where)
            elif ltype == 2:
                _apply_pair_lookup(lookup, names, state, trace, where)
            elif ltype in (5, 8):
                _apply_context_lookup(lookup, names, gpos, state, trace, where)
    else:
        # Modern shapers fall back to the legacy pair table when no GPOS exists.
        pairs, _ = kern_pair_map(font)
        for i in range(len(names) - 1):
            value = pairs.get((names[i], names[i + 1]), 0)
            if value:
                state["advance_extra"][i] += value
                trace.append({"at": i, "kind": "kern-fallback-XAdvance", "value": value, "where": "legacy kern"})
    origins = []
    pen = 0
    slots = []
    for i, name in enumerate(names):
        origin = pen + state["shift"][i]
        origins.append(origin)
        advance = base[i] + state["advance_extra"][i]
        slots.append({"glyph": name, "base_advance": base[i], "origin": int(round(origin)),
                      "advance": int(round(advance)),
                      "advance_extra": int(state["advance_extra"][i]),
                      "placement_shift": int(state["shift"][i])})
        pen += advance
    pair_delta = context_delta = single_delta = 0
    for item in trace:
        if item.get("kind") not in ("XAdvance", "kern-fallback-XAdvance"):
            continue
        value = int(item["value"])
        where = str(item.get("where", ""))
        if ":pair" in where or ":class-pair" in where or item.get("kind") == "kern-fallback-XAdvance":
            pair_delta += value
        elif "->SP" in where or "->Pair" in where or item.get("kind", "").startswith("context"):
            context_delta += value
        else:
            single_delta += value
    return {"slots": slots, "total_advance": int(round(pen)), "trace": trace,
            "features_applied": applied_features, "gpos": gpos is not None,
            "delta_breakdown": {"base_total": sum(base), "pair": pair_delta,
                                "context": context_delta, "single": single_delta,
                                "total_delta": pair_delta + context_delta + single_delta}}


def shape_old_pair(font, names):
    """The old station: the one shared kern pair table, context-free."""
    hmtx = font["hmtx"].metrics
    base = [int(hmtx[n][0]) for n in names]
    pairs, info = kern_pair_map(font)
    slots = []
    pen = 0
    pair_applied = []
    for i, name in enumerate(names):
        origin = pen
        adjustment = 0
        if i + 1 < len(names):
            adjustment = pairs.get((name, names[i + 1]), 0)
            if adjustment:
                pair_applied.append({"at": i, "left": name, "right": names[i + 1], "adjustment": adjustment})
        advance = base[i] + adjustment
        slots.append({"glyph": name, "base_advance": base[i], "origin": int(round(origin)),
                      "advance": int(round(advance)), "pair_adjustment": int(adjustment)})
        pen += advance
    return {"slots": slots, "total_advance": int(round(pen)), "pairs": pairs, "table": info,
            "pair_applied": pair_applied}


def harfbuzz_crosscheck(raw_instanced, ticket):
    """Optional independent real-shaper readback (HarfBuzz via uharfbuzz)."""
    try:
        import uharfbuzz as hb
    except ImportError:
        return None
    try:
        face = hb.Face(raw_instanced)
        font = hb.Font(face)
        rows = []
        for row in ticket["rows"]:
            text = "".join(chr(cp) for cp in row["codes"])
            buf = hb.Buffer()
            buf.add_str(text)
            buf.guess_segment_properties()
            hb.shape(font, buf)
            total = sum(int(p.x_advance) for p in buf.glyph_positions)
            rows.append({"row_id": row["id"], "harfbuzz_total_advance": total,
                         "advances": [int(p.x_advance) for p in buf.glyph_positions]})
        return {"engine": f"uharfbuzz {getattr(hb, '__version__', 'unknown')}",
                "harfbuzz_version": hb.version_string(), "rows": rows}
    except Exception as exc:  # cross-check must never break the bench reading
        return {"error": f"HarfBuzz cross-check unavailable: {type(exc).__name__}: {exc}"}


def _ink_reference(font, names, origins):
    gs = font.getGlyphSet()
    width = 0
    lefts, rights = [], []
    for name, origin in zip(names, origins, strict=True):
        pen = BoundsPen(gs)
        try:
            gs[name].draw(pen)
        except Exception:
            continue
        if pen.bounds:
            x0, _y0, x1, _y1 = pen.bounds
            lefts.append(origin + x0)
            rights.append(origin + x1)
    if lefts and rights:
        width = round(max(rights) - min(lefts), 3)
    return width


def measure(raw, ticket, *, font_label="selected TTF"):
    """Measure every promised row under both station models from actual bytes."""
    ticket = normalize_ticket(ticket) if not isinstance(ticket, dict) or ticket.get("schema") != SCHEMA_TICKET else ticket
    geometry = ruler_geometry(ticket)
    findings = ruler_findings(ticket, geometry)
    font, axis = open_measure_font(raw, ticket["weight"])
    cmap = font.getBestCmap() or {}
    sha = digest(raw)
    try:
        name = font["name"].getDebugName(1)
    except Exception:
        name = None
    kern_pairs, kern_info = kern_pair_map(font)
    gpos_present = "GPOS" in font
    # The evidence record keeps the full table count plus only the ordered pairs
    # that occur in the promised rows (the per-row trace records every application).
    relevant_keys = set()
    for row in ticket["rows"]:
        names = [cmap.get(cp) for cp in row["codes"]]
        if all(names):
            for i in range(len(names) - 1):
                relevant_keys.add((names[i], names[i + 1]))
    relevant_pairs = [{"left": l, "right": r, "adjustment": int(kern_pairs.get((l, r), 0)),
                        "present_in_table": (l, r) in kern_pairs}
                       for (l, r) in sorted(relevant_keys)]
    hb_read = None
    try:
        instanced_bytes = BytesIO()
        font.save(instanced_bytes)
        hb_read = harfbuzz_crosscheck(instanced_bytes.getvalue(), ticket)
    except Exception:
        hb_read = None

    geo_by_row = {item["row_id"]: item for item in (geometry["rows"] if geometry else [])}
    station_reports = {}
    flat_rows = []
    glyph_missing = []
    for station, model in ((STATION_OLD, "old"), (STATION_NEW, "new")):
        station_rows = []
        for row in ticket["rows"]:
            codes = row["codes"]
            missing = [cp for cp in codes if cmap.get(cp) is None]
            gnames = [cmap.get(cp) for cp in codes if cmap.get(cp) is not None]
            geo = geo_by_row.get(row["id"])
            result = {
                "row_id": row["id"], "label": row["label"], "native_row": row["native_row"],
                "text": row["text"], "codes": codes, "missing_codepoints": missing,
                "shaped": not missing,
            }
            if missing:
                glyph_missing.append({"row_id": row["id"], "codepoints": missing})
                result.update({"total_advance": None, "within_tolerance": None,
                               "deviation_design": None, "actual_end_design_x": None})
                station_rows.append(result)
                continue
            if station == STATION_OLD:
                shaped = shape_old_pair(font, gnames)
                pair_total = sum(s["pair_adjustment"] for s in shaped["slots"])
                context_total = 0
                trace = shaped["pair_applied"]
                breakdown = {"base_total": sum(s["base_advance"] for s in shaped["slots"]),
                             "pair": pair_total, "context": 0, "single": 0}
            else:
                shaped = shape_new_context(font, gnames)
                breakdown = shaped["delta_breakdown"]
                pair_total = breakdown["pair"]
                context_total = breakdown["context"] + breakdown["single"]
                trace = shaped["trace"]
            total = shaped["total_advance"]
            ink_width = _ink_reference(font, gnames, [s["origin"] for s in shaped["slots"]])
            entry = {
                **result,
                "glyphs": [{"codepoint": cp, "glyph": slot["glyph"], "base_advance": slot["base_advance"],
                            "origin_design": slot["origin"], "advance_design": slot["advance"]}
                           for cp, slot in zip(codes, shaped["slots"], strict=True)],
                "base_total_advance": breakdown["base_total"],
                "pair_adjustment_total": pair_total,
                "context_adjustment_total": context_total,
                "positioning_delta_total": total - breakdown["base_total"],
                "total_advance": total,
                "ink_outer_width_reference": ink_width,
                "trace": trace if station == STATION_NEW else shaped["pair_applied"],
            }
            if geo:
                actual_end = geo["start_design_x"] + total
                deviation = round(actual_end - geo["target_end_design_x"], 6)
                within = abs(deviation) <= ticket["tolerance_design"] + 1e-9
                entry.update({
                    "start_design_x": geo["start_design_x"],
                    "target_end_design_x": geo["target_end_design_x"],
                    "actual_end_design_x": round(actual_end, 6),
                    "deviation_design": deviation,
                    "tolerance_design": ticket["tolerance_design"],
                    "within_tolerance": bool(within),
                })
                if not within:
                    findings.append({"code": "row_out_of_ruler", "severity": "fail", "station": station,
                                     "row_id": row["id"], "measured_total": total,
                                     "target_advance": geo["required_advance"],
                                     "deviation_design": deviation})
            station_rows.append(entry)
            if station == STATION_NEW:
                flat_rows.append({"row": entry, "geometry": geo})
        station_reports[station] = {
            "method": ("Old film station: one shared adjacent-pair kern table; same pair => same adjustment, "
                       "no word/row context." if station == STATION_OLD else
                       "New station: current font GPOS context positioning (pair + contextual rules); "
                       "builtin interpreter plus optional HarfBuzz readback."),
            "pair_table": {"source": "kern" if kern_info["present"] else "none", **kern_info,
                           "relevant_pair_count": len(relevant_pairs), "pairs": relevant_pairs},
            "gpos_present": gpos_present,
            "rows": station_rows,
        }
    if glyph_missing:
        codes = sorted({cp for item in glyph_missing for cp in item["codepoints"]})
        findings.insert(0, {"code": "required_glyph_missing", "severity": "block",
                            "codepoints": codes,
                            "characters": " ".join(f"U+{cp:04X}" for cp in codes),
                            "rows": sorted({item["row_id"] for item in glyph_missing}),
                            "detail": "The selected font does not contain the specified original characters/outlines."})
    hb_rows = {item["row_id"]: item for item in (hb_read or {}).get("rows", [])} if hb_read else {}
    if hb_read and "rows" in hb_read:
        # HarfBuzz is an independent oracle for the NEW station's full context
        # shaping.  It is deliberately not compared with the old kern-only model,
        # whose whole point is that it cannot see the context rules.
        for row in station_reports[STATION_NEW]["rows"]:
            hb = hb_rows.get(row["row_id"])
            if hb and row.get("total_advance") is not None:
                row["harfbuzz_total_advance"] = hb["harfbuzz_total_advance"]
                row["harfbuzz_agrees"] = hb["harfbuzz_total_advance"] == row["total_advance"]
        agree = all(row.get("harfbuzz_agrees", True) for row in station_reports[STATION_NEW]["rows"])
        hb_read["builtin_agrees_all_rows"] = bool(agree)
    verdict = {
        "ruler_evidence_complete": not any(f["code"] == "ruler_evidence_missing" for f in findings),
        "glyphs_complete": not glyph_missing,
        "new_all_rows_within_tolerance": all(
            row.get("within_tolerance") for row in station_reports[STATION_NEW]["rows"] if row.get("shaped")),
        "old_passing_rows": [row["row_id"] for row in station_reports[STATION_OLD]["rows"]
                              if row.get("within_tolerance")],
        "old_failing_rows": [row["row_id"] for row in station_reports[STATION_OLD]["rows"]
                              if row.get("shaped") and not row.get("within_tolerance")],
        "findings_codes": sorted({f["code"] for f in findings}),
    }
    return {
        "schema": SCHEMA_MEASURE,
        "ticket_sha256": digest(canonical(ticket).encode()),
        "font_label": font_label,
        "font": {"sha256": sha, "name": name, "bytes": len(raw), "units_per_em": int(font["head"].unitsPerEm),
                 "axis": axis, "has_kern": kern_info["present"], "has_gpos": gpos_present,
                 "kern_pair_count": kern_info["pair_count"]},
        "ruler": geometry,
        "weight": ticket["weight"],
        "tolerance_design": ticket["tolerance_design"],
        "ticket": ticket,
        "stations": station_reports,
        "independent_shaping": hb_read,
        "findings": findings,
        "verdict": verdict,
    }


# ---------------------------------------------------------------------------
# Planner and finalized release font
# ---------------------------------------------------------------------------

def solve_plan(ticket, base_report, policy=None):
    """Choose the shared pair table and per-row context corrections.

    The pair table is one shared map: the policy row is committed on the old
    station with a balanced integer pair value; every other row keeps its real
    old-station projection in the plan.  The new station receives font-level
    contextual rules that supply each row's residual exactly.
    """
    ticket = normalize_ticket(ticket)
    policy = policy or ticket.get("old_priority") or ticket["rows"][0]["id"]
    geometry = ruler_geometry(ticket)
    if geometry is None:
        raise InputError("A ruler calibration is required before solving a release plan.")
    geo = {item["row_id"]: item for item in geometry["rows"]}
    base_station = base_report["stations"][STATION_OLD]
    base_rows = {row["row_id"]: row for row in base_station["rows"]}
    if not base_report.get("verdict", {}).get("glyphs_complete", True):
        raise InputError("The selected font lacks the promised original characters; no positioning plan can be solved.")
    # Glyph names are present in the base measurement per row.
    row_names = {}
    for row in ticket["rows"]:
        measured = base_rows.get(row["id"]) or {}
        row_names[row["id"]] = [g["glyph"] for g in measured.get("glyphs", [])]
    priority = next((r for r in ticket["rows"] if r["id"] == policy), ticket["rows"][0])
    pnames = row_names[priority["id"]]
    occurrences = max(0, len(pnames) - 1)
    required_p = geo[priority["id"]]["required_advance"] - base_rows[priority["id"]]["base_total_advance"]
    if occurrences == 0:
        q = 0
    else:
        q = int(round(required_p / occurrences))
    pairs = {}
    for i in range(occurrences):
        key = (pnames[i], pnames[i + 1])
        pairs[key] = q  # same shared adjustment for every pair occurrence in the committed row
    # Add any pairs seen in other rows at zero so the table is the complete shared map.
    for row in ticket["rows"]:
        names = row_names[row["id"]]
        for i in range(len(names) - 1):
            pairs.setdefault((names[i], names[i + 1]), 0)
    pair_projection = {}
    context_rules = []
    for row in ticket["rows"]:
        names = row_names[row["id"]]
        pair_total = sum(pairs.get((names[i], names[i + 1]), 0) for i in range(len(names) - 1))
        projected = base_rows[row["id"]]["base_total_advance"] + pair_total
        target = geo[row["id"]]["required_advance"]
        delta = int(round(target - projected))
        pair_projection[row["id"]] = {"pair_total": pair_total, "projected_total": projected,
                                      "target_advance": geo[row["id"]]["required_advance"],
                                      "old_deviation": round(projected - geo[row["id"]]["required_advance"], 6)}
        if delta != 0 and len(names) >= 2:
            context_rules.append({"row_id": row["id"], "sequence": names,
                                  "mark_index": len(names) - 1, "delta_x_advance": delta})
    return {
        "policy_row": priority["id"],
        "pair_value_per_occurrence": q,
        "pairs": [{"left": l, "right": r, "adjustment": v} for (l, r), v in sorted(pairs.items())],
        "pair_map": {f"{l}|{r}": v for (l, r), v in pairs.items()},
        "pair_projection": pair_projection,
        "context_rules": context_rules,
        "rationale": (
            "The old station applies one context-free shared pair table.  The committed policy row "
            f"{priority['id']} is balanced to its ruler (pair adjustment {q} per pair occurrence).  "
            "Rows whose ordered-pair multiset coincides cannot be separated by that table; the new "
            "station closes each remaining residual with a font-level contextual positioning rule."
        ),
    }


def add_shared_kern(font, pair_map):
    kern = newTable("kern")
    kern.version = 0
    sub = KernTable_format_0()
    sub.version = 0
    sub.format = 0
    sub.coverage = 0x01  # horizontal kerning
    sub.kernTable = {(str(l), str(r)): int(v) for (l, r), v in pair_map.items() if int(v) != 0 or True}
    kern.kernTables = [sub]
    font["kern"] = kern


def build_release(base_raw, ticket, plan):
    """Derive the single release TTF: outlines/codes/advances untouched, add positioning."""
    ticket = normalize_ticket(ticket)
    pair_map = {(item["left"], item["right"]): int(item["adjustment"]) for item in plan["pairs"]}
    font = TTFont(BytesIO(base_raw), lazy=False, ignoreDecompileErrors=False, recalcTimestamp=False)
    # 1) The old station's one shared adjacent-pair table.
    add_shared_kern(font, pair_map)
    # 2) The new station's context positioning in GPOS (same pair layer + rules).
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    lines = ["languagesystem DFLT dflt;", "languagesystem latn dflt;", "feature kern {"]
    for item in plan["pairs"]:
        if int(item["adjustment"]) != 0:
            lines.append(f"  pos {item['left']} {item['right']} {int(item['adjustment'])};")
    for rule in plan["context_rules"]:
        seq = list(rule["sequence"])
        mark = int(rule.get("mark_index", len(seq) - 1))
        seq[mark] = seq[mark] + "'"
        delta = int(rule["delta_x_advance"])
        lines.append("  pos " + " ".join(seq) + f" <0 0 {delta} 0>;")
    lines.append("} kern;")
    fea = "\n".join(lines) + "\n"
    addOpenTypeFeaturesFromString(font, fea)
    out = BytesIO()
    font.save(out)
    raw = out.getvalue()
    if len(raw) > fontio.MAX_FONT * 4:
        raise InputError("The release font exceeds the local font size cap.")
    # Reload and measure the actual derived binary before handing it back.
    reread = measure(raw, ticket, font_label="finalized release TTF")
    return raw, fea, reread


# ---------------------------------------------------------------------------
# Evidence image and CSV
# ---------------------------------------------------------------------------

def proof_image(ticket, report, font_raw=None, *, station=STATION_NEW):
    """Render the paper ruler, fixed first point, targets and real measured ends.

    Server-side panels use DejaVu (no CJK face in the runtime image), so the
    drawing labels are language-neutral English; the Chinese explanation lives
    in the order record and the workbench page.
    """
    ticket = report["ticket"]
    geometry = report.get("ruler") or ruler_geometry(ticket)
    panel_w = 1180
    margin_l, margin_r, top = 96, 60, 128
    band_h = 384
    panel_h = top + len(ticket["rows"]) * band_h + 70
    image, view = proofs.make_panel(
        panel_w, panel_h, "Strip Ruler Alignment Proof — film-output work card",
        f"Teaching paper ruler · strings ABA / BAB (A=U+E101 frame, B=U+E102 stairs) · "
        f"wght {ticket['weight']} · tol ±{ticket['tolerance_design']:g} design units · "
        f"font {report['font']['sha256'][:12]}")
    factor = geometry["factor"] if geometry else 10.0
    first_col = ticket["ruler"]["first_column"] if ticket.get("ruler") else 55
    cols = [first_col] + [row["end_column"] for row in ticket["rows"]]
    cmin, cmax = min(cols), max(cols)
    span = max(1.0, cmax - cmin)
    px_per_col = min(2.6, (panel_w - margin_l - margin_r) / span)

    def cx(column):
        return margin_l + (column - cmin) * px_per_col

    s_px_per_unit = px_per_col / factor
    em_px = round(1000 * s_px_per_unit)
    if font_raw:
        try:
            pil_font = fontio.pil_face(font_raw, em_px, ticket["weight"])
        except Exception:
            pil_font = proofs.ink_font(int(em_px * 0.5))
    else:
        pil_font = proofs.ink_font(int(em_px * 0.5))

    palette = {"target": (150, 44, 36), "old": (33, 92, 158), "new": (26, 116, 74),
               "ruler": (120, 104, 74), "paper": (255, 253, 244)}
    view.text((margin_l, 92),
              f"Ruler calibration: 100 original units = 1000 design units (factor x{factor:g})   "
              f"|   fixed first point at original column {first_col:g} = {first_col * factor:g} design units",
              fill=proofs.TONE, font=proofs.ink_font(14))
    for idx, row in enumerate(ticket["rows"]):
        y0 = top + idx * band_h
        baseline = y0 + 232
        ry = baseline + 46
        guide_top = baseline - 172
        geo = next((g for g in geometry["rows"] if g["row_id"] == row["id"]), None) if geometry else None
        view.rectangle((24, y0, panel_w - 24, y0 + band_h - 12), fill=palette["paper"], outline=proofs.ASH)
        view.text((44, y0 + 14),
                  f"Row {row['id']}  ·  string {row['text']}  ·  original paper row {row['native_row']}",
                  fill=proofs.INK, font=proofs.ink_font(20))
        # ruler axis and ticks
        view.line((cx(cmin), ry, cx(cmax), ry), fill=palette["ruler"], width=2)
        for col in range(int(cmin // 10 * 10), int(cmax) + 1, 10):
            x = cx(col)
            major = col % 50 == 0
            view.line((x, ry - (7 if major else 4), x, ry + (7 if major else 4)),
                      fill=palette["ruler"], width=2 if major else 1)
            if major:
                view.text((x - 11, ry + 9), str(col), fill=palette["ruler"], font=proofs.ink_font(11))
        for col in {first_col} | {r["end_column"] for r in ticket["rows"]}:
            x = cx(col)
            view.line((x, ry - 10, x, ry + 10), fill=palette["ruler"], width=2)
            view.text((x - 16, ry + 24), f"col {col:g}", fill=palette["ruler"], font=proofs.ink_font(12))
        # fixed first point guide (caption lives in the readout strip below)
        fx = cx(first_col)
        view.line((fx, guide_top, fx, ry + 16), fill=palette["new"], width=2)
        view.ellipse((fx - 6, ry - 6, fx + 6, ry + 6), fill=palette["new"], outline=(255, 255, 255), width=2)
        # target terminal ruler (the exact target is also in the readout strip)
        if geo:
            tx = cx(row["end_column"])
            view.line((tx, guide_top, tx, ry + 18), fill=palette["target"], width=3)
            view.polygon([(tx, ry - 10), (tx - 8, ry - 26), (tx + 8, ry - 26)], fill=palette["target"])
        # render the actual string with the real font at the true ruler scale,
        # using the new-station origins (the all-row passing layout).
        new_row = next((r for r in report["stations"][STATION_NEW]["rows"] if r["row_id"] == row["id"]), None)
        if new_row and new_row.get("shaped") and font_raw:
            for cell in new_row["glyphs"]:
                x = fx + cell["origin_design"] * s_px_per_unit
                view.text((x, baseline), chr(cell["codepoint"]), fill=proofs.INK, font=pil_font, anchor="ls")
        # measured endpoints of both stations as markers on the ruler
        for color, st_key in ((palette["old"], STATION_OLD), (palette["new"], STATION_NEW)):
            sr = next((r for r in report["stations"][st_key]["rows"] if r["row_id"] == row["id"]), None)
            if not sr or sr.get("total_advance") is None or not geo:
                continue
            end_col = (geo["start_design_x"] + sr["total_advance"]) / factor
            ex = cx(end_col)
            view.line((ex, ry - 20, ex, ry + 2), fill=color, width=3)
            view.ellipse((ex - 6, ry - 6, ex + 6, ry + 6), fill=color, outline=(255, 255, 255), width=2)
        # numeric readout strip below the ruler
        for line_idx, (st_key, color, tag) in enumerate((
                (STATION_OLD, palette["old"], "OLD station · one shared adjacent-pair kern table"),
                (STATION_NEW, palette["new"], "NEW station · current-font context GPOS positioning"))):
            sr = next((r for r in report["stations"][st_key]["rows"] if r["row_id"] == row["id"]), None)
            ly = y0 + 322 + line_idx * 22
            if not sr or sr.get("total_advance") is None:
                text = f"{tag}: specified characters missing {sr.get('missing_codepoints') if sr else ''}"
            else:
                verdict = ("PASS" if sr.get("within_tolerance") else "OFF-RULER") + \
                          f" (tol +/-{ticket['tolerance_design']:g})"
                hb_note = ""
                if st_key == STATION_NEW and sr.get("harfbuzz_total_advance") is not None:
                    hb_note = f" · HarfBuzz {sr['harfbuzz_total_advance']}u agree={sr.get('harfbuzz_agrees')}"
                end_col_now = (geo["start_design_x"] + sr["total_advance"]) / factor if geo else None
                text = (f"{tag.split(' · ')[0]}: advance {sr['total_advance']}u "
                        f"(base {sr['base_total_advance']} + pair {sr.get('pair_adjustment_total', 0):+d} "
                        f"+ context {sr.get('context_adjustment_total', 0):+d}) -> end "
                        f"{sr['actual_end_design_x']:g}u"
                        + (f" at col {end_col_now:g}" if end_col_now is not None else "")
                        + f", deviation {sr['deviation_design']:+g}u: {verdict}{hb_note}")
            view.text((44, ly), text, fill=color, font=proofs.ink_font(13))
    view.text((margin_l, panel_h - 56),
              "Measure convention: from the line's true start (fixed first pen point) to the final actual "
              "advance after the last glyph; ink outer width is reference only.",
              fill=proofs.TONE, font=proofs.ink_font(13))
    view.text((margin_l, panel_h - 34),
              "Red = paper ruler terminal · Blue = OLD shared pair table · Green = NEW context positioning.",
              fill=proofs.TONE, font=proofs.ink_font(13))
    return proofs.as_png(image)



def check_csv(report):
    cols = ("order_ref", "row_id", "row_label", "native_row", "string", "station", "codepoints",
            "base_total_advance", "positioning_delta", "total_advance", "start_design_x",
            "target_end_design_x", "actual_end_design_x", "deviation_design", "tolerance",
            "within_tolerance", "missing_codepoints", "font_sha256")
    lines = []
    for station in (STATION_OLD, STATION_NEW):
        for row in report["stations"][station]["rows"]:
            lines.append((report["ticket"].get("order_ref", ""), row["row_id"], row["label"], row["native_row"],
                          row["text"], station, " ".join(f"U+{c:04X}" for c in row["codes"]),
                          row.get("base_total_advance"), row.get("positioning_delta_total"),
                          row.get("total_advance"), row.get("start_design_x"), row.get("target_end_design_x"),
                          row.get("actual_end_design_x"), row.get("deviation_design"),
                          report["tolerance_design"], row.get("within_tolerance"),
                          " ".join(f"U+{c:04X}" for c in row.get("missing_codepoints", [])),
                          report["font"]["sha256"]))
    return csv_table(cols, lines)


# ---------------------------------------------------------------------------
# Durable order/check records (same store conventions as proof_queue/specimen)
# ---------------------------------------------------------------------------

def _order_row(conn, project, key):
    record_id(key, "strip order")
    row = conn.execute("SELECT * FROM strip_order WHERE project=? AND id=?", (project, key)).fetchone()
    if row is None:
        from .store import Missing
        raise Missing("Choose a retained strip-proof work-card order.")
    return dict(row)


def _check_row(conn, order_id, key=None):
    if key is None:
        row = conn.execute("SELECT * FROM strip_check WHERE order_id=? ORDER BY rowid DESC LIMIT 1",
                           (order_id,)).fetchone()
    else:
        record_id(key, "strip check")
        row = conn.execute("SELECT * FROM strip_check WHERE order_id=? AND id=?", (order_id, key)).fetchone()
    if row is None:
        from .store import Missing
        raise Missing("No strip station readback is retained for this order.")
    return dict(row)


def _public_order(conn, store, project, row):
    ticket = json_loads(row["ticket"])
    plan = json_loads(row["plan"]) if row.get("plan") else None
    checks = []
    for c in conn.execute("SELECT id,kind,source_label,receipt,font_sha,report_sha,stamp FROM strip_check "
                          "WHERE order_id=? ORDER BY rowid", (row["id"],)):
        checks.append(dict(c))
    return {"id": row["id"], "project": project, "face": row["face"], "title": row["title"],
            "ticket": ticket, "ticket_sha": row["ticket_sha"], "policy": row["policy"],
            "plan": plan, "plan_sha": row["plan_sha"], "release_font": row["release_font"],
            "release_sha": row["release_sha"], "release_stamp": row["release_stamp"],
            "stamp": row["stamp"], "checks": checks}


def list_orders(store, project):
    store.case(project)
    with store.session() as conn:
        rows = conn.execute("SELECT id,face,title,policy,ticket_sha,release_sha,stamp FROM strip_order "
                            "WHERE project=? ORDER BY rowid DESC", (project,)).fetchall()
        return {"orders": [dict(r) for r in rows]}


def create_order(store, project, face, doc):
    source = mapping(doc or {}, "Create strip proof order")
    saved = store.face(project, face)
    ticket_raw = source.get("ticket")
    ticket = normalize_ticket(ticket_raw if ticket_raw is not None else TEACHING_TICKET)
    ticket_text = canonical(ticket)
    title = text_value(source.get("title") or ticket["title"], "Strip order title", 120)
    key = uuid4().hex
    raw = store.blob(saved["font"])
    report = measure(raw, ticket, font_label=f"Retained face: {saved['title']}")
    report["recommended_plan"] = solve_plan(ticket, report, ticket["old_priority"])
    with store.session(True) as conn:
        conn.execute("INSERT INTO strip_order (id,project,face,title,ticket,ticket_sha,policy,stamp) "
                     "VALUES (?,?,?,?,?,?,?,?)",
                     (key, project, face, title, ticket_text, digest(ticket_text.encode()),
                      ticket["old_priority"], now_iso()))
        check_id = _insert_check(conn, key, project, "retained", f"Retained {saved['title']}", None,
                                 saved["font"], raw, report)
        return _check_payload(conn, project, key, check_id)


def open_order(store, project, key):
    with store.session() as conn:
        row = _order_row(conn, project, key)
        return _public_order(conn, store, project, row)


def open_check(store, project, order_id, check_id=None):
    with store.session() as conn:
        order = _public_order(conn, store, project, _order_row(conn, project, order_id))
        check = _check_row(conn, order_id, check_id)
        report = json_loads(check["report"])
        return {"order": order, "check": {k: check[k] for k in
                                          ("id", "kind", "source_label", "receipt", "font_key",
                                           "font_sha", "report_sha", "stamp")}, "report": report}


def _check_payload(conn, project, order_id, check_id):
    order_row = _order_row(conn, project, order_id)
    order_doc = _public_order(conn, None, project, order_row)
    check = _check_row(conn, order_id, check_id)
    report = json_loads(check["report"])
    return {"order": order_doc,
            "check": {k: check[k] for k in
                      ("id", "kind", "source_label", "receipt", "font_key",
                       "font_sha", "report_sha", "stamp")},
            "report": report}


def _insert_check(conn, order_id, project, kind, label, receipt_id, font_key, raw, report):
    check_id = uuid4().hex
    text = canonical(report)
    conn.execute("INSERT INTO strip_check VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (check_id, order_id, project, kind, label, receipt_id, font_key,
                  digest(raw), text, digest(text.encode()), now_iso()))
    return check_id


def run_check(store, project, order_id, doc):
    args = mapping(doc or {}, "Strip station recheck")
    with store.session(True) as conn:
        order_row = _order_row(conn, project, order_id)
        ticket = json_loads(order_row["ticket"])
        source_kind = str(args.get("source", "receipt"))
        receipt_id = None
        if source_kind == "retained":
            saved = store.face(project, order_row["face"])
            raw = store.blob(saved["font"])
            key = saved["font"]
            label = f"Retained {saved['title']}"
            kind = "retained"
        elif source_kind == "release":
            if not order_row["release_font"]:
                raise InputError("Finalize a release font for this order first.")
            raw = store.blob(order_row["release_font"])
            key = order_row["release_font"]
            label = "Finalized common release TTF"
            kind = "release"
        else:
            receipt_id = record_id(args.get("receipt"), "received font")
            receipt = store.receipt(project, receipt_id)
            if receipt["retained"] != order_row["face"]:
                raise InputError("This returned font is attached to another retained face.")
            raw = store.blob(receipt["font"])
            key = receipt["font"]
            label = f"Import returned: {receipt['title']} ({receipt['filename']})"
            kind = "receipt"
        report = measure(raw, ticket, font_label=label)
        check_id = _insert_check(conn, order_id, project, kind, label, receipt_id, key, raw, report)
        return _check_payload(conn, project, order_id, check_id)


def run_upload_check(store, project, order_id, filename, raw, note=""):
    with store.session(True) as conn:
        order_row = _order_row(conn, project, order_id)
        ticket = json_loads(order_row["ticket"])
        key = store.stash(raw)
        label = f"Uploaded same-kind TTF: {Path_name(filename)}"
        report = measure(raw, ticket, font_label=label)
        if note:
            report["upload_note"] = text_value(note, "Upload note", 200, required=False)
        check_id = _insert_check(conn, order_id, project, "upload", label, None, key, raw, report)
        return _check_payload(conn, project, order_id, check_id)


def Path_name(name):
    from pathlib import Path
    return Path(name).name[:140]


def finalize_release(store, project, order_id, doc=None):
    """Solve the plan against the saved font and retain the actual release TTF."""
    args = mapping(doc or {}, "Finalize strip release")
    with store.session(True) as conn:
        order_row = _order_row(conn, project, order_id)
        ticket = normalize_ticket(json_loads(order_row["ticket"]))
        saved = store.face(project, order_row["face"])
        base_raw = store.blob(saved["font"])
        base_report = measure(base_raw, ticket, font_label=f"Retained {saved['title']}")
        policy = args.get("old_priority") or order_row["policy"] or ticket["old_priority"]
        plan = solve_plan(ticket, base_report, policy)
        release_raw, fea, release_report = build_release(base_raw, ticket, plan)
        release_key = store.stash(release_raw)
        plan_text = canonical(plan | {"fea": fea})
        release_report["plan"] = plan
        check_id = _insert_check(conn, order_id, project, "release",
                                 "Finalized common release TTF (kern + GPOS context)",
                                 None, release_key, release_raw, release_report)
        conn.execute("UPDATE strip_order SET policy=?, plan=?, plan_sha=?, release_font=?, release_sha=?, "
                     "release_stamp=? WHERE id=?",
                     (policy, plan_text, digest(plan_text.encode()), release_key, digest(release_raw),
                      now_iso(), order_id))
        payload = _check_payload(conn, project, order_id, check_id)
        payload["release_download"] = f"/api/letters/{project}/strip-orders/{order_id}/release.ttf"
        payload["fea"] = fea
        return payload


def release_file(store, project, order_id):
    with store.session() as conn:
        row = _order_row(conn, project, order_id)
        if not row["release_font"]:
            from .store import Missing
            raise Missing("This order has no finalized release font yet.")
        return store.blob(row["release_font"]), row["release_sha"]


def latest_report(store, project, order_id, check_id=None):
    found = open_check(store, project, order_id, check_id)
    raw = store.blob(found["check"]["font_key"])
    return found, raw
