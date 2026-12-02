"""Native OpenType quadratic outline exports for an actual selected weight."""

from io import StringIO
from xml.etree.ElementTree import Element,SubElement,tostring

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.varLib.instancer import instantiateVariableFont

from . import fontio
from .template import csv_table
from .values import InputError,integer,mapping,rounded,value_range


NS="http://www.w3.org/2000/svg"
ORIGINS={"expected":"#224936","received":"#be6445","baseline":"#87a080"}


def glyph_vector(raw,cp,weight):
    font=fontio.open_font(raw)
    axis=font["fvar"].axes[0]
    change=value_range(weight,"Actual font weight",axis.minValue,axis.maxValue)
    code=fontio.codepoint(cp)
    name=font.getBestCmap().get(code)
    if name is None:
        raise InputError("The actual font does not contain this character.")
    captured=instantiateVariableFont(font,{fontio.AXIS_TAG:change},inplace=True)
    glyphs=captured.getGlyphSet()
    native=glyphs[name]
    path=SVGPathPen(glyphs)
    frame=BoundsPen(glyphs)
    native.draw(path)
    native.draw(frame)
    info={"path":path.getCommands(),"bounds":frame.bounds,"advance":native.width,"codepoint":code,
          "glyph":name,"weight":change,"units":captured["head"].unitsPerEm}
    if not info["path"] or len(info["path"])>1_900_000:
        raise InputError("The selected glyph has no small native outline to show.")
    return info


def normalize(shape,master_em):
    ratio=master_em/shape["units"]
    return [coord*ratio for coord in shape["bounds"]],shape["advance"]*ratio,ratio


def pane_view(one,two,pad):
    bounds,advance,_=normalize(one,one["units"])
    if two:
        last,end,_=normalize(two,one["units"])
        bounds=[min(a,b) if i<2 else max(a,b) for i,(a,b) in enumerate(zip(bounds,last,strict=True))]
        advance=max(end,advance)
    left=min(bounds[0],0)-pad
    right=max(bounds[2],advance)+pad
    top=-max(bounds[3],0)-pad
    bottom=-min(bounds[1],0)+pad
    size=[left,top,right-left,bottom-top]
    return size


def new_canvas(crop):
    view=" ".join(str(rounded(cell,4)) for cell in crop)
    top=Element("svg",{"xmlns":NS,"viewBox":view,"role":"img","aria-label":"Rendered TrueType glyph outline"})
    return top


def line(parent,start,last,color,width,dashed=None):
    x1,y1=start
    x2,y2=last
    attrs={"x1":str(x1),"y1":str(y1),"x2":str(x2),"y2":str(y2),"stroke":color,"stroke-width":str(width)}
    if dashed:
        attrs["stroke-dasharray"]=dashed
    return SubElement(parent,"line",attrs)


def design_path(element,model,master,color,fill_alpha):
    _,advance,ratio=normalize(model,master)
    data={"d":model["path"],"transform":f"scale({ratio},{-ratio})","stroke":color,
          "stroke-width":"2.6","fill":color,"stroke-linejoin":"round","fill-opacity":str(fill_alpha)}
    path=SubElement(element,"path",data)
    SubElement(path,"title").text=f"{model['glyph']} weight {model['weight']} • native Bezier path"
    return advance


def outline_svg(raw,doc,returned=None):
    args=mapping(doc,"Vector proof settings")
    code=args.get("codepoint")
    wt=args.get("weight")
    first=glyph_vector(raw,code,wt)
    second=glyph_vector(returned,code,wt) if returned else None
    padding=integer(args.get("pad",50),"Proof design-unit padding",15,180)
    visible=pane_view(first,second,padding)
    left,top,width,height=visible
    canvas=new_canvas(visible)
    SubElement(canvas,"rect",{"x":str(left),"y":str(top),"width":str(width),"height":str(height),"fill":"#f9f6e7"})
    line(canvas,(left,0),(left+width,0),ORIGINS["baseline"],2.6)
    line(canvas,(0,top),(0,top+height),ORIGINS["baseline"],2.3)
    master=first["units"]
    one_extent=design_path(canvas,first,master,ORIGINS["expected"],.7 if second is None else .31)
    line(canvas,(one_extent,top),(one_extent,top+height),ORIGINS["expected"],1.8,"10 7")
    if second is not None:
        another=design_path(canvas,second,master,ORIGINS["received"],.26)
        line(canvas,(another,top),(another,top+height),ORIGINS["received"],1.8,"5 6")
    return tostring(canvas,encoding="utf-8",xml_declaration=True)


def true_point_csv(raw,params):
    report=fontio.glyph_at(raw,params.get("codepoint"),params.get("weight"))
    rows=[]
    for geometry in report["contours"]:
        paired=zip(geometry["points"],geometry["on_curve"],strict=True)
        for position,(point,curved) in enumerate(paired):
            rows.append((report["face_sha256"],report["glyph"],report["actual_weight"],geometry["index"],position,*point,curved))
    return csv_table(("digest","glyph","weight","contour","index","x_font_units","y_font_units","actual_on_curve"),rows)
