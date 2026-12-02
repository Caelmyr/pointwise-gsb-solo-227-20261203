"""Compile normal two-master faces and inspect actual font binary instances."""

from dataclasses import dataclass
from io import BytesIO
from math import hypot
from time import time
import re

import numpy as np
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont,TTLibError
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image,ImageDraw,ImageFont

from .geometry import signed_area
from .outlines import respace
from .template import MAX_CONTOURS,MAX_POINTS,codepoint,digest,glyph_name
from .values import InputError,integer,mapping,rounded,sequence,text_value,value_range


MAX_FONT=6*1024*1024
AXIS_TAG="wght"
EM=1000
TTF_WINDOWS_SHIFT=2082844800


@dataclass(frozen=True)
class FaceAxis:
    minimum:int
    maximum:int

    @classmethod
    def read(cls,raw):
        obj=mapping(raw,"Weight range")
        minimum=integer(obj.get("min",100),"Light weight",1,999)
        maximum=integer(obj.get("max",1000),"Heavy weight",minimum+1,1000)
        return cls(minimum,maximum)

    def public(self):
        return {"tag":AXIS_TAG,"min":self.minimum,"default":self.minimum,"max":self.maximum}


def master_paths(reading):
    return reading["body"]["contours"]


def index_policy(raw,left,right):
    size=len(left)
    if len(right)!=size or not 1<=size<=MAX_CONTOURS:
        raise InputError("Pick two source readings with the same observed contour count.")
    if raw is None:
        return list(range(size))
    order=[integer(x,"Heavy contour index",0,size-1) for x in sequence(raw,"Heavy contour matching",size,size)]
    if len(set(order))!=size:
        raise InputError("Use each heavy contour once across the mapping.")
    return order


def choose_points(raw):
    return integer(raw if raw is not None else 12,"Points in each proved contour",4,MAX_POINTS)


def measure_path(row, count):
    values=np.asarray(row["font"],dtype=float)
    if len(values)==count:
        return np.rint(values).astype(int)
    return np.rint(respace(values,count)).astype(int)


def make_compatible(left,right,raw=None,points=None):
    order=index_policy(raw,left,right)
    count=choose_points(points)
    rowset=[]
    for i,j in enumerate(order):
        start,stop=left[i],right[j]
        if start["role"]!=stop["role"] or start["nesting"]!=stop["nesting"]:
            raise InputError("Match ink outlines and counters with the same nesting.")
        first,last=measure_path(start,count),measure_path(stop,count)
        if len(np.unique(first,axis=0))!=count or len(np.unique(last,axis=0))!=count:
            raise InputError("An original contour is too small for that point count.")
        rowset.append({
            "index":i,"light":i,"heavy":j,"role":start["role"],"points":count,
            "light_original":start["source_bounds"],"heavy_original":stop["source_bounds"],
            "first":first.tolist(),"last":last.tolist(),
            "max_shift":rounded(np.linalg.norm(last-first,axis=1).max(),3),
        })
    return rowset


def glyph_shape(paths):
    pen=TTGlyphPen(None)
    for polygon in paths:
        pen.moveTo(tuple(polygon[0]))
        for value in polygon[1:]:
            pen.lineTo(tuple(value))
        pen.closePath()
    return pen.glyph()


def bearing(paths):
    if not paths:
        return 0
    return min(int(x) for polygon in paths for x,y in polygon)


def font_delta(before,after):
    return [(int(bx-ax),int(by-ay)) for a,b in zip(before,after,strict=True)
            for (ax,ay),(bx,by) in zip(a,b,strict=True)]+[(0,0)]*4


def ps_family(name):
    text=re.sub("[^A-Za-z0-9]","",name)[:30]
    return text or "OriginalLetterBench"


def family_spec(raw):
    data=mapping(raw,"Font metadata")
    return text_value(data.get("family"),"Font family name",60),FaceAxis.read(data.get("axis",{}))


def read_glyph(raw):
    data=mapping(raw,"Face glyph definition")
    name=glyph_name(data.get("name"))
    cp=codepoint(data.get("codepoint"))
    width=integer(data.get("advance",1000),"Glyph advance",140,2800)
    return {"name":name,"codepoint":cp,"advance":width}


def source_compat(first,last,doc):
    if first["id"]==last["id"] or first["original"]["original"]==last["original"]["original"]:
        raise InputError("Use distinct light and heavy original scans to compile two-master variation.")
    if first["glyph"]!=last["glyph"]:
        raise InputError("Both originals must be registered to the same glyph.")
    if not first["body"]["contours"] or not last["body"]["contours"]:
        raise InputError("Retain supported original outline readings for both masters first.")
    if any(source["body"]["problems"] for source in (first,last)):
        raise InputError("One original has incomplete outline evidence. Review or adopt a different reading.")
    return make_compatible(master_paths(first),master_paths(last),doc.get("order"),doc.get("vertices"))


def compile_face(doc,sources):
    setup=mapping(doc,"Compile lettering face")
    family,axis=family_spec(setup)
    selected=sequence(setup.get("glyphs"),"Face glyphs",1,40)
    processed=[]
    names=set()
    codes=set()
    for entry in selected:
        current=read_glyph(entry)
        key,cp=current["name"],current["codepoint"]
        if key in names or cp in codes:
            raise InputError("Give each compiled glyph a separate name and code point.")
        light,heavy=sources(entry.get("light"),entry.get("heavy"))
        if key!=light["glyph"]:
            raise InputError("The glyph name must match both chosen source readings.")
        matches=source_compat(light,heavy,entry)
        processed.append(current|{"masters":[light["id"],heavy["id"]],"matches":matches})
        names.add(key)
        codes.add(cp)
    typeface=build_ttf(family,axis,processed)
    settings={"family":family,"axis":axis.public(),"glyphs":processed,
              "declared_model":"manual contour order, plain two-master interpolation"}
    return settings,typeface


def build_ttf(family,axis,glyphs):
    codebook={}
    contours={".notdef":TTGlyphPen(None).glyph()}
    widths={".notdef":(EM,0)}
    ordering=[".notdef"]
    gvar={}
    for configured in glyphs:
        name=configured["name"]
        first=[row["first"] for row in configured["matches"]]
        last=[row["last"] for row in configured["matches"]]
        codebook[configured["codepoint"]]=name
        contours[name]=glyph_shape(first)
        widths[name]=(configured["advance"],bearing(first))
        gvar[name]=[TupleVariation({AXIS_TAG:(0.,1.,1.)},font_delta(first,last))]
        ordering.append(name)
    builder=FontBuilder(EM,isTTF=True)
    stamp=TTF_WINDOWS_SHIFT+min(946684800,int(time()))
    builder.setupHead(created=stamp,modified=stamp)
    builder.setupGlyphOrder(ordering)
    builder.setupCharacterMap(codebook)
    builder.setupGlyf(contours)
    builder.setupHorizontalMetrics(widths)
    builder.setupHorizontalHeader(ascent=1050,descent=-300)
    builder.setupNameTable({
        "familyName":family,"styleName":"Regular","uniqueFontIdentifier":"LetterBench "+family,
        "fullName":family+" Regular","psName":ps_family(family)+"-Regular",
    })
    builder.setupOS2(sTypoAscender=1050,sTypoDescender=-300,usWinAscent=1080,usWinDescent=310)
    builder.setupPost()
    builder.setupFvar([(AXIS_TAG,axis.minimum,axis.minimum,axis.maximum,"Weight")],[])
    builder.setupGvar(gvar)
    output=BytesIO()
    builder.save(output)
    raw=output.getvalue()
    if len(raw)>MAX_FONT:
        raise InputError("The compiled font exceeds the local font size cap.")
    return raw


def open_font(raw):
    if not isinstance(raw,bytes) or not 28<=len(raw)<=MAX_FONT or raw[:4]!=b"\x00\x01\x00\x00":
        raise InputError("Provide a TrueType TTF with native outlines under 6 MiB.")
    try:
        font=TTFont(BytesIO(raw),lazy=False,ignoreDecompileErrors=False,recalcTimestamp=False)
        if len(font.getGlyphOrder())>420 or any(tag not in font for tag in ("glyf","cmap","fvar","gvar","head","name","hmtx","maxp","loca")):
            raise InputError("Supply a small glyph face with an actual TrueType variation axis.")
        axes=font["fvar"].axes
        if len(axes)!=1 or axes[0].axisTag!=AXIS_TAG:
            raise InputError("The normal proof reader accepts one real weight axis.")
        font["gvar"].variations
        cmap=font.getBestCmap()
        glyphs=set(font.getGlyphOrder())
        if not cmap or len(cmap)>420 or any(name not in glyphs for name in cmap.values()):
            raise InputError("The font character map does not reference a small, readable set of actual glyphs.")
        return font
    except (AssertionError,TTLibError,OverflowError,KeyError,IndexError,TypeError,ValueError) as exc:
        if isinstance(exc,InputError):
            raise
        raise InputError("The returned font's outline or axis table could not be read.") from exc


def face_info(raw):
    font=open_font(raw)
    current=font["fvar"].axes[0]
    return {"sha256":digest(raw),"font_name":font["name"].getDebugName(1),"units":font["head"].unitsPerEm,
            "axis":{"tag":current.axisTag,"min":current.minValue,"default":current.defaultValue,"max":current.maxValue},
            "glyphs":[{"name":name,"codepoint":cp} for cp,name in sorted(font.getBestCmap().items())],
            "has_variation":len(font["gvar"].variations)>0,"bytes":len(raw)}


def bounds(points):
    x=points[:,0]
    y=points[:,1]
    return [int(value) for value in (x.min(),y.min(),x.max(),y.max())]


def glyph_at(raw,char,value):
    font=open_font(raw)
    axis=font["fvar"].axes[0]
    weight=value_range(value,"Actual face weight",axis.minValue,axis.maxValue)
    cp=codepoint(char)
    name=font.getBestCmap().get(cp)
    if name is None:
        raise InputError("The font has no outline for that requested character.")
    try:
        captured=instantiateVariableFont(font,{AXIS_TAG:weight},inplace=True)
        table=captured["glyf"]
        design=captured.getGlyphSet()
        pen=BoundsPen(design)
        design[name].draw(pen)
        coords,ends,flags=table[name].getCoordinates(table)
    except (TTLibError,AssertionError,IndexError,KeyError,TypeError,ValueError) as exc:
        raise InputError("The font could not instantiate the actual requested weight.") from exc
    if len(ends)>MAX_CONTOURS or len(coords)>14000:
        raise InputError("The font has more contours or point geometry than this review supports.")
    found=[]
    start=0
    for index,end in enumerate(ends):
        ring=np.asarray(coords[start:end+1],dtype=float)
        curve=[bool(value&1) for value in flags[start:end+1]]
        start=end+1
        found.append({"index":index,"bounds":bounds(ring),"center":[rounded(v,5) for v in ring.mean(axis=0)],
                      "signed_area_control_polygon":rounded(signed_area(ring),5),"points":ring.tolist(),"on_curve":curve})
    return {"glyph":name,"codepoint":cp,"actual_weight":weight,"contours":found,
            "ink_bounds":list(pen.bounds) if pen.bounds else None,"advance":captured["hmtx"][name][0],
            "face_sha256":digest(raw),"model":"actual instanced TrueType contours at requested coordinate"}


def pil_face(raw,pixels,weight):
    try:
        font=ImageFont.truetype(BytesIO(raw),size=pixels)
        font.set_variation_by_axes([weight])
        return font
    except (OSError,RuntimeError,ValueError) as exc:
        raise InputError("The native renderer cannot load this actual face or weight.") from exc


def raster_proof(raw,char,weight,pixels):
    data=glyph_at(raw,char,weight)
    px=integer(pixels,"Font proof pixels",20,300)
    font=pil_face(raw,px,data["actual_weight"])
    glyph=chr(data["codepoint"])
    l,t,r,b=font.getbbox(glyph)
    margin=16
    center=(margin-l,margin-t)
    pane=Image.new("L",(max(10,r-l+2*margin),max(10,b-t+2*margin)),0)
    painter=ImageDraw.Draw(pane)
    painter.text(center,glyph,font=font,fill=255)
    from scipy.ndimage import label
    count_per_id,count=label(np.asarray(pane)>=180)
    groups=np.bincount(count_per_id.reshape(-1))
    dark=int(np.count_nonzero(np.asarray(pane)>=180))
    observed={
        "design":data,"raster_pixels_per_em":px,"frame":list(pane.size),"draw_origin":list(center),
        "render_bbox":[l,t,r,b],"ink_pixels":dark,
        "components":int(np.count_nonzero(groups[1:]>=3)),"gray_threshold":180,
        "origin_model":"independent native FreeType rasterization",
    }
    return observed,pane


def compare_rasters(expected,returned,char,weight,px):
    left,first=raster_proof(expected,char,weight,px)
    right,later=raster_proof(returned,char,weight,px)
    metrics={
        "same_pixel_box":left["render_bbox"]==right["render_bbox"],
        "same_component_count":left["components"]==right["components"],
        "same_ink_pixels":left["ink_pixels"]==right["ink_pixels"],
        "same_advance":left["design"]["advance"]==right["design"]["advance"],
        "comparable_scale":left["raster_pixels_per_em"]==right["raster_pixels_per_em"],
    }
    if metrics["same_pixel_box"] and first.size==later.size:
        panel=np.asarray(first,dtype=np.int16)-np.asarray(later,dtype=np.int16)
        metrics["different_pixels"]=int(np.count_nonzero(np.abs(panel)>24))
    else:
        metrics["different_pixels"]=None
    return {"actual_weight":weight,"first":left,"received":right,"checks":metrics}
