"""Actual-versus-retained proof cards, native overprints, and an archival face manifest."""

from collections import Counter
from io import BytesIO
from math import ceil

from PIL import Image,ImageDraw

from . import family_report,fontio,proofs
from .template import csv_table
from .values import InputError,integer,mapping,rounded,sequence,text_value


def raw_line(font,position,points):
    captions=[f"{label} U+{cp:04X}" for label,cp in points]
    out=[]
    for name,cp in points:
        design=fontio.glyph_at(font,cp,position)
        out.append((name,design))
    return out


def proof_header(expected,receipt,caption):
    left=fontio.face_info(expected)
    right=fontio.face_info(receipt)
    line_width=1160
    box,painter=proofs.make_panel(line_width,940,caption,
                                "Received font binary compared at individually recorded glyph weights")
    painter.text((38,103),"Retained face",fill=proofs.INK,font=proofs.ink_font(20))
    painter.text((603,103),"Independent return",fill=proofs.INK,font=proofs.ink_font(20))
    painter.text((40,136),left["font_name"],fill=proofs.TONE,font=proofs.ink_font(14))
    painter.text((606,136),right["font_name"],fill=proofs.TONE,font=proofs.ink_font(14))
    painter.text((40,159),"Actual bytes "+left["sha256"][:23],fill=proofs.TONE,font=proofs.ink_font(12))
    painter.text((606,159),"Actual bytes "+right["sha256"][:23],fill=proofs.TONE,font=proofs.ink_font(12))
    return box,painter,left,right


def comparison_weight(request,first,last):
    lo=max(first["axis"]["min"],last["axis"]["min"])
    hi=min(first["axis"]["max"],last["axis"]["max"])
    if lo>hi:
        raise InputError("The retained and received binaries do not have a common weight range.")
    return proofs.weights(request.get("weights"),{"min":lo,"max":hi}) if lo<hi else [lo]


def code_pair(request,first,last):
    s={p["codepoint"] for p in first["glyphs"]}
    t={p["codepoint"] for p in last["glyphs"]}
    both=s&t
    keys=request.get("codepoints")
    if keys is not None:
        order=[fontio.codepoint(y) for y in sequence(keys,"Output proof glyph IDs",1,8)]
        both&=set(order)
        if len(both)!=len(set(order)):
            raise InputError("Choose only actual glyph codes appearing in both font files.")
    if not both:
        raise InputError("The two OpenType files share no encoded glyph to compare.")
    return sorted(both)[:8]


def placed(img,x,y,side_width):
    sample=proofs.thumb_nearest(img,side_width-22,115)
    box=Image.new("RGB",sample.size,(31,67,52))
    surface=Image.new("RGB",(side_width,125),(252,250,241))
    surface.paste(box,((side_width-sample.width)//2,(125-sample.height)//2),sample)
    return surface


def proof_pair_layer(page,drawer,y,code,value,px,one,two):
    anchors=(38,603)
    results=[]
    for start,current in zip(anchors,(one,two),strict=True):
        datum,image=fontio.raster_proof(current,code,value,px)
        paper=placed(image,start,y,507)
        page.paste(paper,(start,y+31))
        drawer.text((start,y+5),f"U+{code:04X} at weight {value}",fill=proofs.INK,font=proofs.ink_font(14))
        drawer.text((start,y+166),f"{datum['components']} raster parts, {datum['ink_pixels']} pixels, advance {datum['design']['advance']}",
                    fill=proofs.TONE,font=proofs.ink_font(13))
        results.append(datum)
    a,b=results
    return {"codepoint":code,"weight":value,"retained_components":a["components"],"returned_components":b["components"],
            "ink_pixels_delta":b["ink_pixels"]-a["ink_pixels"],
            "retained_render_bbox":a["render_bbox"],"returned_render_bbox":b["render_bbox"],
            "retained_advance":a["design"]["advance"],"returned_advance":b["design"]["advance"]}


def paired_cards(one,two,raw):
    settings=mapping(raw,"Print actual font receipt")
    title=text_value(settings.get("title","Actual variable face return"),"Comparative proof caption",85)
    pixels=integer(settings.get("pixels",165),"Receipt size pixels per em",30,300)
    _,_,first,last=proof_header(one,two,title)
    weights=comparison_weight(settings,first,last)
    codepoints=code_pair(settings,first,last)
    plan=[(cp,w) for cp in codepoints for w in weights]
    if len(plan)>32:
        raise InputError("Use at most 32 actual variable font observations in the receipt.")
    cuts=ceil(len(plan)/3)
    pages=[]
    observations=[]
    for index in range(cuts):
        page,drawer,*_=proof_header(one,two,title)
        subset=plan[index*3:index*3+3]
        for inner,(cp,value) in enumerate(subset):
            block=217+inner*223
            drawer.line((40,block-12,1125,block-12),fill=proofs.ASH,width=1)
            observations.append(proof_pair_layer(page,drawer,block,cp,value,pixels,one,two)|{"page":index+1})
        drawer.text((38,906),f"Native renderer · compare {index+1} of {cuts}",fill=proofs.TONE,font=proofs.ink_font(12))
        pages.append(page)
    return {"title":title,"retained":first["sha256"],"received":last["sha256"],"pixels":pixels,
            "pages":cuts,"actual_pairs":observations},pages


def pair_csv(result):
    return csv_table(("page","character","weight","retained_components","received_components","ink_px_change",
                      "retained_advance","received_advance","retained_xmin","retained_ymin","retained_xmax","retained_ymax",
                      "received_xmin","received_ymin","received_xmax","received_ymax"),
                     [(item["page"],item["codepoint"],item["weight"],item["retained_components"],item["returned_components"],
                       item["ink_pixels_delta"],item["retained_advance"],item["returned_advance"],
                       *item["retained_render_bbox"],*item["returned_render_bbox"]) for item in result["actual_pairs"]])
