"""Font specimen layout from the actual compiled files, and frozen layout proof copies."""

from itertools import groupby
from math import ceil
from uuid import uuid4

import numpy as np
from PIL import Image,ImageDraw

from . import fontio,proofs
from .template import canonical,csv_table,digest
from .values import InputError,integer,mapping,member,now_iso,record_id,rounded,sequence,text_value,value_range


ARTICLES="""
CREATE TABLE IF NOT EXISTS specimen(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), retained TEXT NOT NULL REFERENCES retained(id),
 receipt TEXT REFERENCES received(id), title TEXT NOT NULL, report TEXT NOT NULL, report_sha TEXT NOT NULL,
 image TEXT NOT NULL, stamp TEXT NOT NULL
)
"""


MAX_PROOF_TEXT=100
DIM=(1050,1390)
PAD=37
TOP=147


def install(conn):
    conn.execute(ARTICLES)


def text_codes(raw,cmap):
    if isinstance(raw,str):
        if len(raw)>MAX_PROOF_TEXT:
            raise InputError("Choose a short specimen of no more than 100 characters.")
        allowed=[ord(value) for value in raw]
    else:
        allowed=[fontio.codepoint(i) for i in sequence(raw,"Glyph codes in specimen",1,MAX_PROOF_TEXT)]
    missing=[key for key in allowed if key not in cmap]
    if missing:
        raise InputError(f"The actual variable face has no glyph at U+{missing[0]:04X}.")
    return allowed


def parse_row(info,raw):
    row=mapping(raw,"Specimen line")
    cmap={entry["codepoint"] for entry in info["glyphs"]}
    codes=text_codes(row.get("codes"),cmap)
    if not codes:
        raise InputError("Give each proof a little text or at least one encoded glyph.")
    axis=info["axis"]
    weight=value_range(row.get("weight",axis["default"]),"Specimen row weight",axis["min"],axis["max"])
    pixels=integer(row.get("pixels",74),"Specimen row px/em",28,180)
    tracking=integer(row.get("tracking",6),"Specimen added pixel spacing",0,45)
    alignment=member(row.get("align","left"),{"left","center","right"},"Specimen line alignment")
    caption=text_value(row.get("label","Weight "+str(weight)),"Specimen row caption",55)
    return {"codes":codes,"weight":weight,"pixels":pixels,"tracking":tracking,"align":alignment,"label":caption}


def separate_glyphs(codes,font):
    return [{"codepoint":cp,"character":chr(cp),"advance":rounded(font.getlength(chr(cp)),5),
             "bounds":list(font.getbbox(chr(cp),anchor="ls"))} for cp in codes]


def packed_positions(glyphs,padding,line_width):
    if not glyphs:
        return []
    prior=0.
    tabs=[]
    for shape in glyphs:
        l,t,r,b=shape["bounds"]
        begin=prior
        end=prior+shape["advance"]
        placed=shape|{"origin":rounded(begin,5),"right":rounded(end,5),"ink_box":[l+begin,t,r+begin,b]}
        tabs.append(placed)
        prior=end+padding
    left=min(0,min(x["ink_box"][0] for x in tabs))
    right=max(tabs[-1]["right"],max(x["ink_box"][2] for x in tabs))
    if right-left>line_width:
        raise InputError("One specimen line is wider than its proof page. Reduce the count or point size.")
    return tabs,left,right


def positioning(glyphs,how,lo,hi):
    left=min(0,min(x["ink_box"][0] for x in glyphs))
    right=max(glyphs[-1]["right"],max(x["ink_box"][2] for x in glyphs))
    slack=hi-lo-(right-left)
    shift={"left":0,"center":slack/2,"right":slack}[how]
    return lo+shift-left


def place_row(file,box,pane,top,limits):
    font=fontio.pil_face(file,box["pixels"],box["weight"])
    available=limits[1]-limits[0]
    items=separate_glyphs(box["codes"],font)
    positioned,l,r=packed_positions(items,box["tracking"],available)
    baseline=top+box["pixels"]+42
    x=positioning(positioned,box["align"],*limits)
    ink=(27,51,42)
    frame=ImageDraw.Draw(pane)
    frame.text((limits[0],top+7),f"{box['label']}   /   {box['pixels']} px/em",fill=proofs.TONE,font=proofs.ink_font(13))
    frame.line((limits[0],baseline,limits[1],baseline),fill=(179,192,162),width=1)
    slots=[]
    for placement in positioned:
        at=x+placement["origin"]
        frame.text((at,baseline),placement["character"],fill=ink,anchor="ls",font=font)
        ring=placement["ink_box"]
        slots.append({
            "codepoint":placement["codepoint"],"advance":placement["advance"],"baseline_origin":[rounded(at,5),baseline],
            "page_ink_bounds":[rounded(ring[0]+x),rounded(ring[1]+baseline),rounded(ring[2]+x),rounded(ring[3]+baseline)]
        })
    return {
        "title":box["label"],"weight":box["weight"],"px":box["pixels"],"nominal_baseline":baseline,
        "alignment":box["align"],"total_advance":rounded(r-l,5),"glyphs":slots,
    },baseline+ceil(box["pixels"]*.43)+22


def make(raw,request):
    options=mapping(request,"Specimen proof options")
    info=fontio.face_info(raw)
    caption=text_value(options.get("title","Printed variable type specimen"),"Specimen proof title",85)
    lines=[parse_row(info,x) for x in sequence(options.get("lines"),"Specimen rows",1,8)]
    total=132+sum(row["pixels"]+ceil(row["pixels"]*.43)+64 for row in lines)+40
    if total>DIM[1]:
        raise InputError("This proof has more specimen lines than the page can hold at those sizes.")
    page,view=proofs.make_panel(DIM[0],max(330,total),caption,
                              info["font_name"]+"  ·  actual variable binary "+info["sha256"][:13])
    view.line((PAD,99,DIM[0]-PAD,99),fill=(164,185,159),width=1)
    latest=107
    rows=[]
    for line in lines:
        record,latest=place_row(raw,line,page,latest,(PAD,DIM[0]-PAD))
        rows.append(record)
    return {"title":caption,"font":info["sha256"],"image_size":list(page.size),"rows":rows,
            "proof_geometry":"Actual rendered outlines in specified variable font"},page


def rows_csv(report):
    slots=("font","row","weight","codepoint","advance","baseline_x","baseline_y","ink_left","ink_top","ink_right","ink_bottom")
    return csv_table(slots,[(report["font"],row["title"],row["weight"],cell["codepoint"],cell["advance"],
                             *cell["baseline_origin"],*cell["page_ink_bounds"])
                            for row in report["rows"] for cell in row["glyphs"]])


def original_group(store,project,face,receipt):
    first=store.face(project,face)
    if receipt:
        next_font=store.receipt(project,receipt)
        if next_font["retained"]!=face:
            raise InputError("Choose the returned font tied to this retained issue.")
        return store.blob(next_font["font"])
    return store.blob(first["font"])


def look(conn,project,key):
    from .store import Conflict,Missing,converted
    record_id(key,"retained specimen proof")
    found=conn.execute("SELECT * FROM specimen WHERE project=? AND id=?",(project,key)).fetchone()
    if found is None:
        raise Missing("Choose a retained specimen in this project.")
    row=converted(found,"report")
    if digest(canonical(row["report"]).encode())!=row["report_sha"]:
        raise Conflict("The saved specimen evidence changed.")
    return row


def keep(store,project,face,doc):
    source=mapping(doc,"Retained typography specimen")
    received=source.get("receipt")
    raw=original_group(store,project,face,received)
    report,pane=make(raw,source)
    result=canonical(report)
    key=uuid4().hex
    art=store.stash(proofs.as_png(pane))
    with store.session(True) as conn:
        conn.execute("INSERT INTO specimen VALUES (?,?,?,?,?,?,?,?,?)",
                     (key,project,face,received,report["title"],result,digest(result.encode()),art,now_iso()))
        return look(conn,project,key)


def open_saved(store,project,key):
    with store.session() as conn:
        return look(conn,project,key)


def saved_for(store,project,face):
    store.face(project,face)
    with store.session() as conn:
        return {"specimens":[dict(row) for row in conn.execute(
            "SELECT id,title,report_sha,stamp FROM specimen WHERE project=? AND retained=? ORDER BY stamp DESC,id",
            (project,face))]}
