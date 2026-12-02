"""Cross-master scale and native side-bearing measurements for a retained face."""

from math import ceil

import numpy as np
from PIL import Image,ImageDraw

from . import proofs
from .imaging import crop_with_support
from .template import csv_table
from .values import InputError,integer,mapping,rounded,sequence


BARS={"light":(48,100,147),"heavy":(161,87,53)}


def profile_geometry(stored,glyph,role):
    doc=stored["body"]
    x0,y0,x1,y1=doc["settings"]["crop"]
    shift=value_extent(doc["contours"],glyph)
    ruler=doc["settings"]
    source=stored["original"]
    return {"role":role,"reading":stored["id"],"original":source["original"],"label":source["label"],
            "crop":[x0,y0,x1,y1],"image_scale":ruler["pixels_per_em"],"source_origin":ruler["native_anchor"],
            "design_origin":ruler["font_anchor"],"support":[doc["observed"],doc["nominal"]],
            "design_bounds":shift["bounds"],"ink_width":shift["width"],"left_bearing":shift["left"],
            "right_bearing":shift["right"],"ink_height":shift["height"]}


def value_extent(rows,glyph):
    if not rows:
        raise InputError("The recorded master has no measured ink geometry.")
    pts=np.array([p for item in rows for p in item["font"]],dtype=float)
    a,b=pts.min(axis=0)
    x,y=pts.max(axis=0)
    return {"bounds":[rounded(v,5) for v in (a,b,x,y)],"width":rounded(x-a,5),"height":rounded(y-b,5),
            "left":rounded(a,5),"right":rounded(glyph["advance"]-x,5)}


def sheet_pair(store,project,glyph):
    result=[]
    for role,key in zip(("light","heavy"),glyph["masters"],strict=True):
        orig=store.evidence(project,key)
        result.append((orig,profile_geometry(orig,glyph,role)))
    return result


def suggested_page(store,project,face,raw):
    data=mapping(raw,"Source master scale sheet")
    issue=store.face(project,face)
    all_codes={row["codepoint"]:row for row in issue["doc"]["glyphs"]}
    keys=data.get("codes")
    if keys is None:
        glyphs=list(all_codes.values())[:6]
    else:
        selected=[integer(code,"Retained glyph code",32,0x10ffff) for code in sequence(keys,"Source ruler glyphs",1,12)]
        if len(set(selected))!=len(selected) or any(code not in all_codes for code in selected):
            raise InputError("Choose distinct encoded glyphs from this retained face.")
        glyphs=[all_codes[code] for code in selected]
    rows=[]
    pages=[]
    for glyph in glyphs:
        prepared=sheet_pair(store,project,glyph)
        panes=[]
        for stored,article in prepared:
            source=store.plane(stored["original"])
            from io import BytesIO
            image=Image.open(BytesIO(crop_with_support(source,article["crop"]))).convert("RGBA")
            panes.append((image,article))
        rows.append({"glyph":glyph["name"],"codepoint":glyph["codepoint"],"advance":glyph["advance"],
                     "native":[paper for stored,paper in prepared]})
        if data.get("format") in ("pdf","png"):
            pages.append(render_sheet(issue,glyph,panes))
    return {"face":issue["id"],"font":issue["font"],"family":issue["doc"]["family"],"glyphs":rows},pages


def render_sheet(issue,glyph,panes):
    paper,painter=proofs.make_panel(1040,610,"Original ruler proof / "+glyph["name"],
                                  issue["doc"]["family"]+" · original files with saved scale and bearing")
    for i,(pane,report) in enumerate(panes):
        left=35+490*i
        width=465
        sample=proofs.thumb_nearest(pane,width-33,327)
        artist=BARS[report["role"]]
        painter.rectangle((left,112,left+width,553),outline=proofs.ASH,fill=(255,252,242))
        painter.text((left+14,126),report["role"].capitalize()+" · "+report["label"][:34],fill=artist,font=proofs.ink_font(18))
        paper.paste(sample,(left+(width-sample.width)//2,159),sample)
        painter.text((left+15,487),f"Scale {report['image_scale']} original px/em",fill=artist,font=proofs.ink_font(13))
        painter.text((left+15,508),f"Left {report['left_bearing']} / right {report['right_bearing']} units",fill=artist,font=proofs.ink_font(13))
        painter.text((left+15,531),"Native source "+report["original"][:20],fill=proofs.TONE,font=proofs.ink_font(12))
    return paper


def measure_csv(result):
    rows=("family","glyph","codepoint","source role","original","read","observed","nominal","pixels per em","left bearing",
          "right bearing","ink width","ink height")
    return csv_table(rows,[(result["family"],gly["glyph"],gly["codepoint"],row["role"],row["original"],row["reading"],*row["support"],
                            row["image_scale"],row["left_bearing"],row["right_bearing"],row["ink_width"],row["ink_height"])
                           for gly in result["glyphs"] for row in gly["native"]])


def registration_drift(result):
    rows=[]
    for glyph in result["glyphs"]:
        a,b=glyph["native"]
        dimensions=("left_bearing","right_bearing","ink_width","ink_height")
        scale_change=b["image_scale"]/a["image_scale"]
        for key in dimensions:
            first,last=a[key],b[key]
            rows.append({
                "glyph":glyph["glyph"],"codepoint":glyph["codepoint"],"metric":key,
                "actual_change":rounded(last-first,5),"first":first,"last":last,
                "both_sources_complete":all(item["support"][0]==item["support"][1] for item in (a,b)),
                "source_scale_ratio":rounded(scale_change,7),"originals":[x["original"] for x in (a,b)],
            })
    return {"face":result["face"],"family":result["family"],"rows":rows}


def drift_csv(report):
    fields=("glyph","codepoint","metric","light","heavy","change","both_sources_complete","source_scale_ratio",
            "light_original_sha256","heavy_original_sha256")
    return csv_table(fields,[(x["glyph"],x["codepoint"],x["metric"],x["first"],x["last"],x["actual_change"],
                              x["both_sources_complete"],x["source_scale_ratio"],*x["originals"]) for x in report["rows"]])
