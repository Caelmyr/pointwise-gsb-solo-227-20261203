"""Inventory the real OpenType tables and compare normal design metrics across chosen proof coordinates."""

from collections import Counter
from io import BytesIO
from math import ceil

import numpy as np
from PIL import Image,ImageDraw

from . import fontio,proofs
from .template import csv_table
from .values import InputError,integer,mapping,rounded,sequence


def tag_display(font):
    rows=[]
    for found in sorted(font.reader.tables.values(),key=lambda item:item.tag):
        rows.append({"tag":found.tag,"bytes":found.length,"checksum":found.checkSum,
                     "purpose":{"glyf":"native TrueType contour data","gvar":"actual requested outline variation",
                                "fvar":"declared axes","cmap":"character codes","name":"display names",
                                "hmtx":"horizontal advances","head":"OpenType font size units"}.get(found.tag,"font metadata")})
    return rows


def extent(row):
    a,b,c,d=row
    return c-a,d-b


def variable_coverage(raw):
    font=fontio.open_font(raw)
    size=font["head"].unitsPerEm
    count=len(font.getGlyphOrder())
    metrics=[]
    glyphs=font["glyf"]
    lengths=font["hmtx"].metrics
    coordinates=font["gvar"].variations
    codes=font.getBestCmap()
    for code,name in sorted(codes.items()):
        item=glyphs[name]
        points,ends,_=item.getCoordinates(glyphs)
        width,block=lengths.get(name,(0,0))
        motions=coordinates.get(name,[])
        metrics.append({"codepoint":code,"glyph":name,"contours":len(ends),"points":len(points),
                        "advance":width,"left_bearing":block,"tuples":len(motions),
                        "variation_awareness":bool(motions),"composite":item.isComposite()})
    tallies=Counter("compiled" if row["variation_awareness"] else "fixed" for row in metrics)
    return {"glyph_count":count,"rows":metrics,"status_counts":dict(tallies),"units_per_em":size,
            "tables":tag_display(font),"axis":fontio.face_info(raw)["axis"]}


def table_csv(report):
    columns=("codepoint","glyph","contour_count","point_count","advance","left_bearing","variation_tuples","linked","composite")
    return csv_table(columns,[(row["codepoint"],row["glyph"],row["contours"],row["points"],row["advance"],
                               row["left_bearing"],row["tuples"],row["variation_awareness"],row["composite"])
                              for row in report["rows"]])


def actual_metrics(raw,doc):
    options=mapping(doc,"Font metric comparison")
    available=fontio.face_info(raw)
    preferred=options.get("codes")
    if preferred is not None:
        ids=[fontio.codepoint(raw) for raw in sequence(preferred,"Actual glyph codes",1,18)]
    else:
        ids=[row["codepoint"] for row in available["glyphs"][:8]]
    axis=available["axis"]
    rows=proofs.weights(options.get("weights"),axis)
    if len(ids)*len(rows)>48:
        raise InputError("Compare at most 48 actual glyph and weight pairs in one plate.")
    per_code={}
    for cp in ids:
        values=[]
        for w in rows:
            shape=fontio.glyph_at(raw,cp,w)
            box=shape["ink_bounds"]
            span=extent(box) if box else (0,0)
            values.append({"weight":w,"box":box,"advance":shape["advance"],"w":span[0],"h":span[1],
                           "sampled_contours":len(shape["contours"])})
        per_code[str(cp)]=values
    result={"basis":"Genuine font outline instancing at the recorded weights","units":available["units"],
            "original":available["sha256"],"by_character":per_code,"axis":axis}
    return result


def metrics_csv(report):
    keys=("font","codepoint","weight","advance","ink_width","ink_height","ink_left","ink_bottom","ink_right","ink_top","contours")
    return csv_table(keys,[(report["original"],cp,row["weight"],row["advance"],row["w"],row["h"],
                            *(row["box"] or [None]*4),row["sampled_contours"])
                           for cp,data in report["by_character"].items() for row in data])


def trend_map(results,capture):
    glyphs=results["by_character"]
    total=len(glyphs)
    width=960
    rows=ceil(total/3)
    image,view=proofs.make_panel(width,rows*219+135,"Sampled design metrics","Actual variation data · "+results["original"][:17])
    for index,(code,stack) in enumerate(glyphs.items()):
        posx=39+(index%3)*302
        posy=105+(index//3)*219
        measures=[row[capture] for row in stack]
        minimum=min(measures)
        maximum=max(measures)
        levels=np.interp(measures,[minimum,maximum],[144,46]) if maximum>minimum else np.full(len(measures),101)
        step=240/max(1,len(measures)-1)
        points=[(posx+i*step,posy+y) for i,y in enumerate(levels)]
        view.rectangle((posx-6,posy,posx+257,posy+184),outline=proofs.ASH,fill=(254,250,239))
        view.text((posx+7,posy+10),f"U+{int(code):04X}",fill=proofs.INK,font=proofs.ink_font(15))
        if len(points)>1:
            view.line(points,fill=(50,140,109),width=2)
        for y,((x,ord_y),sample) in enumerate(zip(points,stack,strict=True)):
            view.ellipse((x-4,ord_y-4,x+4,ord_y+4),fill=(32,106,85))
            view.text((x-6,posy+154),str(sample["weight"]),fill=proofs.TONE,font=proofs.ink_font(9))
        view.text((posx+6,posy+172),f"Range {rounded(minimum,3)}–{rounded(maximum,3)} type units",fill=proofs.TONE,font=proofs.ink_font(12))
    return proofs.as_png(image)
