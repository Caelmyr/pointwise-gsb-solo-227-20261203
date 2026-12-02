"""Produce paper master contact proofs and pixel-evidence pages for independent human registration."""

from collections import Counter
from io import BytesIO
from math import ceil

import numpy as np
from PIL import Image,ImageDraw

from . import outlines,proofs
from .template import csv_table
from .values import InputError,integer,mapping,rounded,sequence,text_value


SIZE=(1210,1760)
HEAD=120


def choose_page(store,project,doc):
    objects=sequence(doc.get("readings"),"Contact proof originals",1,12)
    if len(set(objects))!=len(objects):
        raise InputError("Choose the source reading IDs once per proof.")
    raw=[store.evidence(project,source) for source in objects]
    ids={row["original"]["id"] for row in raw}
    if len(ids)!=len(raw):
        raise InputError("Contact masters use one current reading per distinct original.")
    return raw


def sheet_header(name,ordinal,count):
    return proofs.make_panel(*SIZE,name,f"Original face registration proofs   •   page {ordinal}/{count}")


def into_box(plane,read,cap):
    visible=outlines.outline_overlay(plane,read["body"])
    current=Image.open(BytesIO(visible)).convert("RGB")
    c=read["body"]["settings"]["crop"]
    crop=current.crop((max(0,c[0]-8),max(0,c[1]-8),min(plane.width,c[2]+8),min(plane.height,c[3]+8)))
    work=proofs.thumb_nearest(crop,*cap)
    return work,c


def mark_line(draw,y,x,text):
    draw.text((x+13,y),text,fill=proofs.TONE,font=proofs.ink_font(13))


def card(plane,read,image,draw,position):
    col=position%2
    row=position//2
    x=39+col*584
    y=HEAD+row*529
    draw.rectangle((x,y,x+549,y+485),outline=(178,193,172),fill=(255,253,244))
    body=read["body"]
    original=read["original"]
    title=original["label"][:57]
    draw.text((x+13,y+15),title,font=proofs.ink_font(20),fill=proofs.INK)
    mark_line(draw,y+43,x,f"{original['glyph']} · {original['kind']} · reading {read['revision']}")
    crop,where=into_box(plane,read,(505,330))
    image.paste(crop,(x+(549-crop.width)//2,y+70))
    identified=len(body["contours"])
    mark_line(draw,y+405,x,f"{identified} closed original outlines · observed {body['observed']} of {body['nominal']}")
    mark_line(draw,y+431,x,"Original crop "+str(where))
    mark_line(draw,y+455,x,"Actual file "+original["original"][:22])
    return {"master":original["id"],"glyph":original["glyph"],"title":title,"kind":original["kind"],
            "reading":read["id"],"sha256":original["original"],"contours":identified,"issues":len(body["problems"]),
            "outline_kinds":dict(Counter(x["role"] for x in body["contours"])),"bounds":where,
            "page_rect":[x,y,x+549,y+485],"reproduced_source":{"width":plane.width,"height":plane.height}}


def contact_pages(store,project,raw):
    options=mapping(raw,"Original-master contact proof")
    title=text_value(options.get("title","Original masters contact sheets"),"Proof title",90)
    records=choose_page(store,project,options)
    total=ceil(len(records)/6)
    articles=[]
    document=[]
    for index in range(total):
        image,painter=sheet_header(title,index+1,total)
        cells=records[index*6:index*6+6]
        for place,row in enumerate(cells):
            entry=card(store.plane(row["original"]),row,image,painter,place)
            document.append(entry|{"page":index+1})
        articles.append(image)
    return {"title":title,"pages":total,"source_count":len(records),"masters":document},articles


def contact_csv(report):
    fields=("page","glyph","master","reading","source_kind","source_sha256","contours","issues","x0","y0","x1","y1")
    return csv_table(fields,[(x["page"],x["glyph"],x["master"],x["reading"],x["kind"],x["sha256"],
                              x["contours"],x["issues"],*x["bounds"]) for x in report["masters"]])


def source_plane_location(raw):
    origin=sequence(raw,"Crop coordinates",4,4)
    return [integer(value,"Original crop bound",0,10000) for value in origin]


def edge_overlay(plane,settings):
    picked=outlines.TraceSettings.read(settings,plane)
    measured,ink,source,count=outlines.evidence_plane(plane,picked)
    non_matching=measured&~ink
    total_original=source.size
    replay=plane.rgb[picked.region.slices].copy()
    replay[~source]=(164,102,163)
    replay[non_matching]=(207,127,68)
    replay[ink]=(39,83,58)
    page,painter=proofs.make_panel(replay.shape[1]+64,replay.shape[0]+171,"Evidence mask vs resolved ink",
                                  f"Actual raw crop {picked.region.public()}   ·   supported {int(source.sum())}/{total_original}")
    page.paste(Image.fromarray(replay),(32,91))
    painter.text((33,replay.shape[0]+115),"Purple = unobserved · amber = excluded small ink islands · green = retained",
                 fill=proofs.TONE,font=proofs.ink_font(13))
    return {"png":proofs.as_png(page),"count":int(count),"ink":int(ink.sum()),
            "ignored_small_regions_pixels":int(non_matching.sum()),"crop":picked.region.public()}
