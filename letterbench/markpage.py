"""Immutable raw landmarks and cross-master proportional checks."""

from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from math import hypot
from uuid import uuid4

import numpy as np
from PIL import Image,ImageDraw,ImageOps

from . import outlines,proofs
from .geometry import registered_point
from .template import canonical,csv_table,digest
from .values import InputError,integer,mapping,now_iso,rounded,sequence,text_value,value_range


DDL="""
CREATE TABLE IF NOT EXISTS markpage(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), original TEXT NOT NULL REFERENCES original(id),
 title TEXT NOT NULL, data TEXT NOT NULL, sha TEXT NOT NULL, stamp TEXT NOT NULL
)
"""
COLORS={"alignment":(40,91,145),"source label":(150,90,51),"shape point":(39,135,99),"counter":(169,100,153)}
CAP=80


@dataclass(frozen=True)
class Anchor:
    name:str
    role:str
    original:tuple

    @classmethod
    def read(cls,raw,plane):
        data=mapping(raw,"Original witness point")
        name=text_value(data.get("name"),"Landmark name",42)
        role=data.get("role")
        if role not in COLORS:
            raise InputError("Use alignment, source label, shape point or counter for a mark role.")
        xy=registered_point(data.get("original"),(plane.width,plane.height),"Source point before rounding")
        return cls(name,role,xy)

    def capture(self,plane,ruler=None):
        x,y=self.original
        edge=(int(np.floor(x+.5)),int(np.floor(y+.5)))
        found=plane.point(edge)
        converted=ruler.to_units([self.original])[0].round(5).tolist() if ruler is not None else None
        return {"name":self.name,"role":self.role,"original":list(self.original),"sample":found,
                "design":converted,"availability":"observed" if found["supported"] else "unobserved"}


def probes(plane,raw):
    info=mapping(raw,"Multiple original landmarks")
    key=info.get("ruler")
    ruler=outlines.Ruler.read(mapping(key,"Landmark ruler"),plane) if key is not None else None
    clues=[Anchor.read(x,plane) for x in sequence(info.get("markers"),"Native landmark points",1,CAP)]
    labels=set()
    output=[]
    for clue in clues:
        if clue.name in labels:
            raise InputError("Use each landmark name once on an original.")
        labels.add(clue.name)
        output.append(clue.capture(plane,ruler))
    counts=Counter(row["availability"] for row in output)
    return {"markers":output,"counts":dict(counts),"ruler":ruler.public() if ruler else None,
            "source_resolution":[plane.width,plane.height]}


def read_page(store,project,conn,key):
    from .store import Missing,Conflict,converted
    from .values import record_id
    record_id(key,"retained landmark proof")
    hit=conn.execute("SELECT * FROM markpage WHERE project=? AND id=?",(project,key)).fetchone()
    if hit is None:
        raise Missing("Choose a saved native landmark card from this project.")
    row=converted(hit,"data")
    if digest(canonical(row["data"]).encode())!=row["sha"]:
        raise Conflict("The retained landmark card has changed.")
    return row


def install(conn):
    conn.execute(DDL)


def retain_marks(store,project,source,raw):
    args=mapping(raw,"Retain landmarks")
    captured=store.source(project,source)
    doc=probes(store.plane(captured),args)
    title=text_value(args.get("title"),"Landmark proof title",100)
    data=canonical(doc|{"original_sha256":captured["original"],"glyph":captured["glyph"]})
    key=uuid4().hex
    with store.session(True) as conn:
        conn.execute("INSERT INTO markpage VALUES (?,?,?,?,?,?,?)",
                     (key,project,source,title,data,digest(data.encode()),now_iso()))
        return read_page(store,project,conn,key)


def open_marks(store,project,key):
    with store.session() as conn:
        return read_page(store,project,conn,key)


def original_cards(store,project,source):
    store.source(project,source)
    with store.session() as conn:
        found=conn.execute("SELECT id,title,sha,stamp FROM markpage WHERE project=? AND original=? ORDER BY stamp DESC,id",
                           (project,source))
        return {"cards":[dict(row) for row in found]}


def mark_csv(mark):
    body=mark["data"]
    columns=("glyph","mark","role","raw_x","raw_y","red","green","blue","observed","design_x","design_y","original")
    return csv_table(columns,[(body["glyph"],row["name"],row["role"],*row["original"],*(row["sample"]["rgb"] or [None]*3),
                               row["sample"]["supported"],*(row["design"] or [None]*2),body["original_sha256"])
                              for row in body["markers"]])


def overview_image(plane,card):
    view=plane.rgb.copy()
    view[~plane.support]=(169,104,170)
    image=Image.fromarray(view)
    scale=min(1,945/plane.width,680/plane.height)
    resized=image.resize((round(plane.width*scale),round(plane.height*scale)),Image.Resampling.LANCZOS)
    base,painter=proofs.make_panel(max(resized.width+64,650),resized.height+174,card["title"],
                                  "Native mark card · "+card["data"]["original_sha256"][:16])
    base.paste(resized,(34,99))
    for mark in card["data"]["markers"]:
        raw=mark["original"]
        x,y=34+raw[0]*scale,99+raw[1]*scale
        color=COLORS[mark["role"]] if mark["sample"]["supported"] else (161,85,168)
        painter.ellipse((x-5,y-5,x+5,y+5),outline=color,width=2)
        painter.line((x-8,y,x-4,y),fill=color,width=1)
        painter.text((x+8,y-6),mark["name"],fill=color,font=proofs.ink_font(13),stroke_width=1,stroke_fill=(250,247,235))
    legend="  ·  ".join(f"{name}: {value}" for name,value in card["data"]["counts"].items())
    painter.text((36,resized.height+126),legend,fill=(63,91,71),font=proofs.ink_font(14))
    return proofs.as_png(base)


def cross_compare(first,second,raw):
    if first["id"]==second["id"] or first["data"]["glyph"]!=second["data"]["glyph"]:
        raise InputError("Choose different landmark cards for the same glyph.")
    request=mapping(raw,"Shared landmark comparison")
    minimum=value_range(request.get("tolerance",18),"Maximum design-unit difference",0,1000)
    earlier={row["name"]:row for row in first["data"]["markers"]}
    newer={row["name"]:row for row in second["data"]["markers"]}
    report=[]
    for code in sorted(earlier.keys()|newer.keys()):
        a,b=earlier.get(code),newer.get(code)
        same=bool(a and b and a["role"]==b["role"])
        seen=same and a["sample"]["supported"] and b["sample"]["supported"]
        units=seen and a["design"] is not None and b["design"] is not None
        drift=None
        distance=None
        if units:
            drift=[rounded(y-x,6) for x,y in zip(a["design"],b["design"],strict=True)]
            distance=hypot(*drift)
        tag=("within measured tolerance" if distance<=minimum else "moved in design units") if distance is not None else "needs shared original and ruler"
        report.append({"name":code,"seen_in_both":seen,"matching_role":same,"drift_design":drift,
                       "distance":rounded(distance,6) if distance is not None else None,"decision":tag,
                       "first":a["original"] if a else None,"second":b["original"] if b else None})
    return {"first":first["id"],"second":second["id"],"records":report,"tolerance":minimum}
