"""Vertical math glyph assembly plans and returned-font joint verdicts."""

from itertools import product
from uuid import uuid4

import numpy as np
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image,ImageDraw
from scipy.ndimage import binary_dilation

from . import fontio,proofs
from .template import canonical,digest
from .values import InputError,integer,mapping,now_iso,record_id,text_value


TABLES="""
CREATE TABLE IF NOT EXISTS math_plan(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), face TEXT NOT NULL REFERENCES retained(id),
 receipt TEXT NOT NULL REFERENCES received(id), title TEXT NOT NULL, doc TEXT NOT NULL, sha TEXT NOT NULL,
 stamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS math_verdict(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), plan TEXT NOT NULL REFERENCES math_plan(id),
 receipt TEXT NOT NULL REFERENCES received(id), doc TEXT NOT NULL, sha TEXT NOT NULL, stamp TEXT NOT NULL,
 UNIQUE(plan,receipt)
)
"""

MAX_PARTS=24
MAX_TARGET=32000
FLATTEN_STEPS=20
MARGIN=8
SEAM_OK=(46,125,79)
SEAM_BAD=(180,60,54)


def install(conn):
    conn.executescript(TABLES)


def math_font(raw):
    font=fontio.open_font(raw)
    if "MATH" not in font:
        raise InputError("This font carries no MATH table of vertical variants and parts.")
    return font


def vertical_data(font,codepoint):
    name=font.getBestCmap().get(codepoint)
    if name is None:
        raise InputError("The chosen math font has no glyph for that character.")
    variants=font["MATH"].table.MathVariants
    coverage=variants.VertGlyphCoverage.glyphs if variants.VertGlyphCoverage else []
    if name not in coverage:
        raise InputError("The chosen character has no vertical math construction in this font.")
    construction=variants.VertGlyphConstruction[coverage.index(name)]
    sizes=[{"glyph":v.VariantGlyph,"advance":int(v.AdvanceMeasurement)}
           for v in (construction.MathGlyphVariantRecord or [])]
    parts=[]
    if construction.GlyphAssembly:
        for part in construction.GlyphAssembly.PartRecords:
            parts.append({"glyph":part.glyph,"start":int(part.StartConnectorLength),
                          "end":int(part.EndConnectorLength),"full":int(part.FullAdvance),
                          "extender":bool(part.PartFlags&1)})
    return {"base":name,"min_overlap":int(variants.MinConnectorOverlap or 0),"variants":sizes,"parts":parts}


def spread_overlaps(caps,minimum,total):
    count=len(caps)
    if count*minimum>total or sum(caps)<total or min(caps)<minimum:
        return None
    floor=max(minimum,min(total//count,min(caps)))
    overlaps=[floor]*count
    rest=total-count*floor
    for j,cap in enumerate(caps):
        add=min(rest,cap-overlaps[j])
        overlaps[j]+=add
        rest-=add
    return overlaps if rest==0 else None


def assembly_layouts(data,target,max_parts):
    parts=data["parts"]
    extenders=[i for i,p in enumerate(parts) if p["extender"]]
    fixed=len(parts)-len(extenders)
    if not parts or fixed>max_parts:
        return []
    found=[]
    budget=max_parts-fixed
    for extra in range(0,budget+1):
        for reps in product(range(extra+1),repeat=len(extenders)):
            if sum(reps)!=extra:
                continue
            seq=[]
            use=iter(reps)
            for part in parts:
                seq+=[part]*(next(use) if part["extender"] else 1)
            if not seq:
                continue
            needed=sum(p["full"] for p in seq)-target
            caps=[min(seq[j]["end"],seq[j+1]["start"]) for j in range(len(seq)-1)]
            overlaps=spread_overlaps(caps,data["min_overlap"],needed) if caps else ([] if needed==0 else None)
            if overlaps is None:
                continue
            found.append({"sequence":seq,"overlaps":overlaps,"thinnest":min(overlaps) if overlaps else None})
    return found


def solve(raw,codepoint,weight,target,max_parts):
    font=math_font(raw)
    axis=font["fvar"].axes[0]
    if not axis.minValue<=weight<=axis.maxValue:
        raise InputError("The plan weight must stay within the math font's actual weight axis.")
    data=vertical_data(font,codepoint)
    exact=[v for v in data["variants"] if v["advance"]==target]
    if exact:
        return {"kind":"variant","codepoint":codepoint,"glyph":data["base"],"weight":weight,
                "target_height":target,"max_parts":max_parts,"min_connector_overlap":data["min_overlap"],
                "parts":[{"index":0,"glyph":exact[0]["glyph"],"origin":0,"full_advance":target,"role":"whole"}],
                "joints":[],"total_height":target,"variants_available":data["variants"],
                "alternatives":[{"parts":1,"min_joint_overlap":None}],
                "tradeoff":"A single prefabricated variant reaches the target exactly; no joints and one slot used."}
    layouts=assembly_layouts(data,target,max_parts)
    if not layouts:
        raise InputError(f"No bottom-up layout of the font's own parts reaches exactly {target} design units "
                         f"within {max_parts} parts; not signing a plan.")
    layouts.sort(key=lambda x:(len(x["sequence"]),-(x["thinnest"] or 0)))
    chosen=layouts[0]
    seq=chosen["sequence"]
    origins=[]
    y=0
    for j,part in enumerate(seq):
        origins.append(y)
        if j<len(chosen["overlaps"]):
            y+=part["full"]-chosen["overlaps"][j]
    roles=["bottom"]+["extender" if p["extender"] else "middle" for p in seq[1:-1]]+["top"]
    pieces=[{"index":j,"glyph":p["glyph"],"origin":origins[j],"full_advance":p["full"],
             "role":roles[j] if len(seq)>1 else "whole","extender":p["extender"]} for j,p in enumerate(seq)]
    joints=[{"index":j,"lower":j,"upper":j+1,"overlap":chosen["overlaps"][j],
             "min_overlap":data["min_overlap"],"max_overlap":min(seq[j]["end"],seq[j+1]["start"]),
             "seam":[origins[j+1],origins[j]+seq[j]["full"]]} for j in range(len(seq)-1)]
    total=origins[-1]+seq[-1]["full"]
    alternatives=sorted({(len(x["sequence"]),x["thinnest"] if x["thinnest"] is not None else -1) for x in layouts})
    roomiest=max(layouts,key=lambda x:x["thinnest"] or 0)
    used=len(seq)
    note=f"Uses {used} of {max_parts} allowed slots."
    if len(roomiest["sequence"])>used:
        note+=(f" Fewest possible pieces; the thinnest joint keeps {chosen['thinnest']} design units of overlap, "
               f"{roomiest['thinnest']-chosen['thinnest']} less than the {roomiest['thinnest']} a "
               f"{len(roomiest['sequence'])}-part layout would allow.")
    elif used>min(a for a,_ in alternatives):
        note+=f" Roomiest joints; it needs {used-min(a for a,_ in alternatives)} more slot(s) than the leanest layout."
    else:
        note+=" This is both the leanest and the roomiest layout within the slot limit."
    return {"kind":"assembly","codepoint":codepoint,"glyph":data["base"],"weight":weight,
            "target_height":target,"max_parts":max_parts,"min_connector_overlap":data["min_overlap"],
            "parts":pieces,"joints":joints,"total_height":total,
            "variants_available":data["variants"],
            "alternatives":[{"parts":a,"min_joint_overlap":b if b>=0 else None} for a,b in alternatives],
            "tradeoff":note}


def flatten_ring(points,flags):
    count=len(points)
    ring=[]
    for i in range(count):
        ring.append((points[i],flags[i]))
        nxt=(i+1)%count
        if not flags[i] and not flags[nxt]:
            ring.append((((points[i][0]+points[nxt][0])/2,(points[i][1]+points[nxt][1])/2),True))
    start=next(i for i,(_,on) in enumerate(ring) if on)
    ring=ring[start:]+ring[:start]
    polygon=[]
    i=0
    while i<len(ring):
        point,on=ring[i]
        follow,follow_on=ring[(i+1)%len(ring)]
        if on and follow_on:
            polygon.append(point)
            i+=1
        else:
            end=ring[(i+2)%len(ring)][0]
            for step in range(FLATTEN_STEPS):
                t=step/FLATTEN_STEPS
                polygon.append(((1-t)**2*point[0]+2*(1-t)*t*follow[0]+t**2*end[0],
                                (1-t)**2*point[1]+2*(1-t)*t*follow[1]+t**2*end[1]))
            i+=2
    return polygon


def part_polygons(font,name):
    table=font["glyf"]
    coords,ends,flags=table[name].getCoordinates(table)
    rings=[]
    start=0
    for end in ends:
        rings.append(flatten_ring([(float(coords[i][0]),float(coords[i][1])) for i in range(start,end+1)],
                                  [bool(flags[i]&1) for i in range(start,end+1)]))
        start=end+1
    return rings


def signed_area(ring):
    return .5*sum(x1*y2-x2*y1 for (x1,y1),(x2,y2) in zip(ring,ring[1:]+ring[:1]))


def draw_part(rings,origin,box):
    width,height,x_floor=box
    sheet=Image.new("L",(width,height),0)
    painter=ImageDraw.Draw(sheet)
    areas=[signed_area(ring) for ring in rings]
    outer=areas[max(range(len(areas)),key=lambda i:abs(areas[i]))]>0
    for ring,area in zip(rings,areas):
        ink=255 if (area>0)==outer else 0
        painter.polygon([(x-x_floor+MARGIN,height-MARGIN-(y+origin)) for x,y in ring],fill=ink)
    return np.asarray(sheet)>0


def assemble_masks(font,parts):
    rings=[part_polygons(font,p["glyph"]) for p in parts]
    x_floor=min(0,min(x for piece in rings for ring in piece for x,_ in ring))
    x_ceil=max(x for piece in rings for ring in piece for x,_ in ring)
    total=parts[-1]["origin"]+parts[-1]["full_advance"]
    box=(int(x_ceil-x_floor)+2*MARGIN,int(total)+2*MARGIN,x_floor)
    return [draw_part(piece,p["origin"],box) for piece,p in zip(rings,parts)],box


def joint_review(plan,masks,box):
    width,height,x_floor=box
    parts=plan["parts"]
    reviewed=[]
    for joint in plan["joints"]:
        lower,upper=joint["lower"],joint["upper"]
        contact=binary_dilation(masks[upper],structure=np.ones((3,3)))&masks[lower]
        seam_lo,seam_hi=joint["seam"]
        r0,r1=height-MARGIN-int(round(seam_hi)),height-MARGIN-int(round(seam_lo))
        def span(mask):
            cols=np.where(mask[r0:r1+1].any(axis=0))[0]
            return [int(cols[0]+x_floor-MARGIN),int(cols[-1]+x_floor-MARGIN)] if len(cols) else None
        reviewed.append({"index":joint["index"],"lower_part":parts[lower]["glyph"],"upper_part":parts[upper]["glyph"],
                         "between":[lower,lower+1],"seam":joint["seam"],"overlap":joint["overlap"],
                         "connected":bool(contact.any()),
                         "lower_ink_x":span(masks[lower]),"upper_ink_x":span(masks[upper])})
    return reviewed


def preview_image(plan,masks,box,reviewed):
    width,height,_=box
    union=np.zeros((height,width),dtype=bool)
    for mask in masks:
        union|=mask
    page=Image.new("RGB",(width,height),proofs.PAPER)
    page.paste(proofs.INK,[0,0,width,height],Image.fromarray(union.astype(np.uint8)*255))
    painter=ImageDraw.Draw(page)
    for joint in reviewed:
        colour=SEAM_OK if joint["connected"] else SEAM_BAD
        for seam_y in joint["seam"]:
            row=height-MARGIN-int(round(seam_y))
            painter.line((0,row,width,row),fill=colour,width=2)
        painter.text((4,height-MARGIN-int(round(joint["seam"][1]))+3),
                     f"J{joint['index']} {'joins' if joint['connected'] else 'BREAK'}",fill=colour,font=proofs.ink_font(13))
    return page


def plan_row(conn,project,key):
    from .store import Conflict,Missing,converted
    record_id(key,"math assembly plan")
    row=conn.execute("SELECT * FROM math_plan WHERE project=? AND id=?",(project,key)).fetchone()
    if row is None:
        raise Missing("Choose a saved math assembly plan.")
    data=converted(row,"doc")
    if digest(canonical(data["doc"]).encode())!=data["sha"]:
        raise Conflict("The saved math assembly plan has changed.")
    return data


def verdict_rows(conn,project,key):
    from .store import converted
    return [converted(row,"doc") for row in conn.execute(
        "SELECT * FROM math_verdict WHERE project=? AND plan=? ORDER BY stamp DESC,id",(project,key))]


def create(store,project,face,raw):
    options=mapping(raw,"Math assembly plan")
    saved=store.face(project,face)
    source=store.receipt(project,options.get("receipt"))
    if source["retained"]!=face:
        raise InputError("Choose a math font returned for this exact saved family.")
    title=text_value(options.get("title"),"Assembly plan title",90)
    codepoint=fontio.codepoint(options.get("codepoint"))
    target=integer(options.get("target"),"Target height in design units",1,MAX_TARGET)
    max_parts=integer(options.get("max_parts"),"Maximum layout parts",1,MAX_PARTS)
    file=store.blob(source["font"])
    axis=fontio.face_info(file)["axis"]
    weight=integer(options.get("weight"),"Plan weight",axis["min"],axis["max"])
    doc=solve(file,codepoint,weight,target,max_parts)
    doc["source"]={"receipt":source["id"],"font_sha256":source["font"],"font_name":source["info"]["font_name"]}
    doc["rules"]=("Font's own vertical variants or bottom-up assembly parts, original size and shared horizontal "
                  "origin, integer part origins, every joint overlap at least MinConnectorOverlap and at most the "
                  "smaller adjacent connector length, extenders are the only repeatable parts.")
    rendered=canonical(doc)
    key=uuid4().hex
    with store.session(True) as conn:
        conn.execute("INSERT INTO math_plan VALUES (?,?,?,?,?,?,?,?)",
                     (key,project,face,source["id"],title,rendered,digest(rendered.encode()),now_iso()))
        return plan_row(conn,project,key)


def list_plans(store,project,face):
    store.face(project,face)
    with store.session() as conn:
        return {"plans":[dict(row) for row in conn.execute(
            "SELECT id,title,receipt,sha,stamp FROM math_plan WHERE project=? AND face=? ORDER BY stamp DESC,id DESC",
            (project,face))]}


def load(store,project,key):
    with store.session() as conn:
        plan=plan_row(conn,project,key)
        plan["verdicts"]=verdict_rows(conn,project,key)
        return plan


def check_return(store,project,key,raw):
    options=mapping(raw,"Returned font joint check")
    plan=load(store,project,key)
    returned=store.receipt(project,options.get("receipt"))
    if returned["retained"]!=plan["face"]:
        raise InputError("This returned font belongs to another saved family.")
    doc=plan["doc"]
    file=store.blob(returned["font"])
    font=math_font(file)
    weight=doc["weight"]
    axis=font["fvar"].axes[0]
    order=set(font.getGlyphOrder())
    used=[p["glyph"] for p in doc["parts"]]
    missing=sorted({g for g in used if g not in order})
    verdict={"plan":key,"receipt":returned["id"],"returned_title":returned["title"],
             "returned_font_sha256":returned["font"],"weight":weight,"parts_used":used}
    if missing:
        verdict|={"status":"pending","missing_parts":missing,
                  "summary":"Returned font lacks parts used by the signed plan; awaiting a complete return."}
    elif not axis.minValue<=weight<=axis.maxValue:
        verdict|={"status":"pending","missing_parts":[],
                  "summary":f"Returned font's weight axis {axis.minValue:g}–{axis.maxValue:g} cannot reach the plan weight {weight}."}
    else:
        instanced=instantiateVariableFont(font,{"wght":weight},inplace=False)
        masks,box=assemble_masks(instanced,doc["parts"])
        reviewed=joint_review(doc,masks,box)
        breaks=[j for j in reviewed if not j["connected"]]
        verdict|={"joints":reviewed,"breaks":breaks,
                  "status":"accepted" if not breaks else "broken",
                  "summary":("All parts present and every joint's ink connects at the signed positions."
                             if not breaks else
                             f"Ink breaks at {len(breaks)} joint(s): "+
                             "; ".join(f"between parts {j['between'][0]+1} and {j['between'][1]+1} "
                                       f"({j['lower_part']} / {j['upper_part']})" for j in breaks))}
        if options.get("format")=="png":
            verdict["_preview"]=preview_image(doc,masks,box,reviewed)
    rendered=canonical({k:v for k,v in verdict.items() if not k.startswith("_")})
    with store.session(True) as conn:
        plan_row(conn,project,key)
        conn.execute("INSERT INTO math_verdict VALUES (?,?,?,?,?,?,?) "
                     "ON CONFLICT(plan,receipt) DO UPDATE SET doc=excluded.doc,sha=excluded.sha,stamp=excluded.stamp",
                     (uuid4().hex,project,key,returned["id"],rendered,digest(rendered.encode()),now_iso()))
    return verdict
