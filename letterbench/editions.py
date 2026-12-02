"""Compare saved face bindings and actual proofs across two local release editions."""

from collections import Counter

from . import fontio,proofs
from .template import csv_table
from .values import InputError,integer,mapping,rounded,sequence


def by_code(retained):
    return {row["codepoint"]:row for row in retained["doc"]["glyphs"]}


def own_outline_keys(doc):
    return [(row["light"],row["heavy"],row["role"],row["points"]) for row in doc["matches"]]


def source_change(before,after,code):
    a,b=before.get(code),after.get(code)
    if a is None or b is None:
        title=(b or a)["name"]
        where="introduced" if a is None else "omitted"
        return {"glyph":title,"codepoint":code,"state":where,"before":a["masters"] if a else None,"after":b["masters"] if b else None}
    altered=[]
    if a["name"]!=b["name"]:
        altered.append("glyph name")
    if a["advance"]!=b["advance"]:
        altered.append("advance")
    if a["masters"]!=b["masters"]:
        altered.append("source revisions")
    if own_outline_keys(a)!=own_outline_keys(b):
        altered.append("contour register")
    if any(first["first"]!=last["first"] or first["last"]!=last["last"]
           for first,last in zip(a["matches"],b["matches"])):
        altered.append("derived geometry")
    return {"glyph":a["name"] if a["name"]==b["name"] else a["name"]+" / "+b["name"],"codepoint":code,
            "state":"changed" if altered else "equivalent release binding","details":altered,
            "before":a["masters"],"after":b["masters"]}


def overlap_axis(first,next):
    a,b=first["doc"]["axis"],next["doc"]["axis"]
    lower=max(a["min"],b["min"])
    upper=min(a["max"],b["max"])
    return {"min":lower,"max":upper} if lower<=upper else None


def ordinary_sample_plan(first,second,codes,doc):
    common=(set(first)&set(second))
    choice=doc.get("glyphs")
    if choice is None:
        return sorted(common)[:10]
    found=[fontio.codepoint(cp) for cp in sequence(choice,"Common proof characters",1,25)]
    if not set(found)<=common:
        raise InputError("Choose characters actually present in both font versions.")
    return sorted(set(found))


def maybe_samples(one,two,asked):
    overlap_axis_read=overlap_axis(one,two)
    if overlap_axis_read is None:
        return []
    return proofs.weights(asked,overlap_axis_read) if overlap_axis_read["max"]>overlap_axis_read["min"] else [overlap_axis_read["min"]]


def summary_before_and_after(a,b):
    comparison={}
    for key in ("actual_weight","checks"):
        comparison[key]=a.get(key)
    first,last=a["first"],a["received"]
    comparison["before_raster_bbox"]=first["render_bbox"]
    comparison["after_raster_bbox"]=last["render_bbox"]
    comparison["ink_delta"]=last["ink_pixels"]-first["ink_pixels"]
    comparison["component_delta"]=last["components"]-first["components"]
    comparison["raster_equal"]=a["checks"]["different_pixels"]==0
    return comparison


def version_comparison(store,project,raw):
    doc=mapping(raw,"Saved edition comparison")
    left=store.face(project,doc.get("before"))
    right=store.face(project,doc.get("after"))
    if left["id"]==right["id"]:
        raise InputError("Select two separate retained font editions.")
    a,b=by_code(left),by_code(right)
    diff=[source_change(a,b,code) for code in sorted(a.keys()|b.keys())]
    counts=Counter(row["state"] for row in diff)
    glyphs=ordinary_sample_plan(a,b,doc.get("glyphs"),doc)
    weights=maybe_samples(left,right,doc.get("weights"))
    if len(glyphs)*len(weights)>64:
        raise InputError("Use 64 or fewer actual samples per edition comparison.")
    px=integer(doc.get("pixels",114),"Render proof size",30,240)
    binary=[store.blob(row["font"]) for row in (left,right)]
    out=[]
    for cp in glyphs:
        for wt in weights:
            step=fontio.compare_rasters(*binary,cp,wt,px)
            out.append({"codepoint":cp}|summary_before_and_after(step,step))
    return {
        "earlier":{"face":left["id"],"title":left["title"],"font":left["font"]},"later":{"face":right["id"],"title":right["title"],"font":right["font"]},
        "design_units":1000,"common_axis":overlap_axis(left,right),"diff":diff,"counts":dict(counts),"sampled_faces":out,
    }


def edition_csv(result):
    return csv_table(("glyph","codepoint","state","changed_settings","earlier_light","earlier_heavy","later_light","later_heavy"),
                     [(row["glyph"],row["codepoint"],row["state"]," / ".join(row.get("details",[])),*(row["before"] or [None]*2),
                       *(row["after"] or [None]*2)) for row in result["diff"]])


def proof_changes_csv(result):
    fields=("codepoint","weight","same_advance","same_bbox","actual_ink_delta","actual_component_delta","raster_equal","pixels_different")
    return csv_table(fields,[(entry["codepoint"],entry["actual_weight"],entry["checks"]["same_advance"],
                              entry["checks"]["same_pixel_box"],entry["ink_delta"],entry["component_delta"],
                              entry["raster_equal"],entry["checks"]["different_pixels"])
                             for entry in result["sampled_faces"]])
