"""Native rendering articles, sampled proof sheets and ordinary revision comparisons."""

from collections import Counter
from io import BytesIO
from math import ceil
from pathlib import Path

import numpy as np
from PIL import Image,ImageDraw,ImageFont

from . import fontio,outlines
from .imaging import crop_with_support,png
from .template import csv_table
from .values import InputError,integer,mapping,rounded,sequence,text_value


PAPER=(250,247,235)
INK=(40,62,48)
TONE=(72,105,88)
ASH=(216,228,213)
FONT_COUNT=9


def ink_font(size):
    path=Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    return ImageFont.truetype(path,size) if path.is_file() else ImageFont.load_default(size=size)


def thumb_nearest(image,w,h):
    work=image.copy()
    work.thumbnail((w,h),Image.Resampling.NEAREST)
    return work


def image_pdf(pages,title):
    result=BytesIO()
    front,*rest=pages
    front.convert("RGB").save(result,format="PDF",append_images=[p.convert("RGB") for p in rest],
                              save_all=True,resolution=142,title=title)
    return result.getvalue()


def as_png(img):
    return png(np.asarray(img))


def make_panel(width,height,title,subtitle):
    image=Image.new("RGB",(width,height),PAPER)
    view=ImageDraw.Draw(image)
    view.text((33,25),title,fill=INK,font=ink_font(27))
    view.text((35,66),subtitle,fill=TONE,font=ink_font(14))
    return image,view


def field_result(plane,raw,reading=None):
    options=mapping(raw,"Original glyph print dial")
    data=outlines.Crop.read(options.get("crop"),plane)
    frame=plane.rgb[data.slices]
    seen=plane.support[data.slices]
    actual=frame[seen]
    if not len(actual):
        raise InputError("The selected crop has no actual paper observations.")
    margins={}
    for key,values in (
        ("top",seen[0,:]),("right",seen[:,-1]),("bottom",seen[-1,:]),("left",seen[:,0])
    ):
        margins[key]=round(float(values.mean()),6)
    stats={"nominal":seen.size,"observed":int(seen.sum()),"edges_observed_fraction":margins,
           "area_point_rgb":np.rint(np.quantile(actual,[.1,.5,.9],axis=0)).astype(int).tolist(),
           "bounds":data.public()}
    if reading is not None:
        counts=Counter(item["role"] for item in reading["body"]["contours"])
        stats["reading"]={"id":reading["id"],"revision":reading["revision"],"contour_roles":dict(counts)}
    return stats


def original_crop_image(plane,original,raw,trace=None):
    content=field_result(plane,raw,trace)
    bounds=content["bounds"]
    nat=Image.open(BytesIO(crop_with_support(plane,bounds))).convert("RGBA")
    width=820
    portrait=thumb_nearest(nat,741,530)
    image,painter=make_panel(width,portrait.height+154,original["label"],
                            f"Source {original['original'][:16]}   •   native crop {bounds}")
    image.paste(portrait,((width-portrait.width)//2,98),portrait)
    a,b=content["observed"],content["nominal"]
    painter.text((36,portrait.height+113),f"{a} of {b} source cells seen; transparent field = uncovered.",
                 fill=TONE,font=ink_font(14))
    return image,content


def compare_bounds(one,two):
    return [rounded(b-a,5) for a,b in zip(one,two,strict=True)]


def delta_readings(left,right):
    if left["glyph"]!=right["glyph"] or left["id"]==right["id"]:
        raise InputError("Compare two distinct retained readings of the same glyph.")
    a,b=left["body"],right["body"]
    pairs=[]
    for i in range(max(len(a["contours"]),len(b["contours"]))):
        first=a["contours"][i] if i<len(a["contours"]) else None
        last=b["contours"][i] if i<len(b["contours"]) else None
        compatible=first is not None and last is not None and (first["role"],first["nesting"])==(last["role"],last["nesting"])
        pairs.append({
            "index":i,"first_type":first["role"] if first else None,"second_type":last["role"] if last else None,
            "first_original_box":first["source_bounds"] if first else None,"second_original_box":last["source_bounds"] if last else None,
            "roles_match":compatible,"vertex_counts":[len(first["source"]) if first else None,len(last["source"]) if last else None],
            "original_displacement":compare_bounds(first["source_bounds"],last["source_bounds"]) if compatible else None,
        })
    return {"glyph":left["glyph"],"first":left["id"],"second":right["id"],"same_original":left["original"]["original"]==right["original"]["original"],
            "contours":pairs,"observed":[a["observed"],b["observed"]],"missing":[a["missing"],b["missing"]],
            "warning":"Ordinary comparison uses printed contour order in the original readings."}


def delta_csv(report):
    columns=("glyph","index","earlier_role","later_role","role_match",
             "earlier_vertices","later_vertices","source_left_delta","source_top_delta","source_right_delta","source_bottom_delta")
    return csv_table(columns,[(report["glyph"],row["index"],row["first_type"],row["second_type"],row["roles_match"],
                               *row["vertex_counts"],*(row["original_displacement"] or [None]*4))
                              for row in report["contours"]])


def weights(raw,axis):
    if raw is None:
        lower,upper=axis["min"],axis["max"]
        picks=np.linspace(lower,upper,5)
        return [round(float(value)) for value in picks]
    rows=sequence(raw,"Printed proof weights",1,FONT_COUNT)
    result=[integer(value,"Weight in proof",axis["min"],axis["max"]) for value in rows]
    if len(set(result))!=len(result):
        raise InputError("Use each requested proof weight once.")
    return result


def proof_row(raw,code,weight,pixels):
    details,face=fontio.raster_proof(raw,code,weight,pixels)
    return {
        "weight":weight,"components":details["components"],"ink_pixels":details["ink_pixels"],
        "advance":details["design"]["advance"],"pixel_box":details["render_bbox"],
        "outline_count":len(details["design"]["contours"]),"sha256":details["design"]["face_sha256"],
    },face


def scaled_page(raw,report,rows,specimens):
    width=1000
    lines=3
    height=120+ceil(len(rows)/lines)*240
    image,view=make_panel(width,height,report["title"],f"Glyph U+{report['codepoint']:04X}   •   {report['native_px']} px/em test renderer")
    for i,(row,skin) in enumerate(zip(rows,specimens,strict=True)):
        left=36+(i%lines)*326
        top=104+(i//lines)*240
        view.rectangle((left,top,left+282,top+195),fill=(255,253,244),outline=ASH)
        view.text((left+15,top+10),f"Weight {row['weight']}",fill=INK,font=ink_font(16))
        expected=thumb_nearest(skin,243,113)
        fill=Image.new("RGB",expected.size,INK)
        image.paste(fill,(left+(283-expected.width)//2,top+48),expected)
        view.text((left+15,top+173),f"{row['components']} raster regions & {row['outline_count']} outlines",fill=TONE,font=ink_font(12))
    return image


def sampled_sheet(raw,doc):
    request=mapping(doc,"Sampled type proof sheet")
    head=fontio.face_info(raw)
    axis=head["axis"]
    code=fontio.codepoint(request.get("codepoint"))
    px=integer(request.get("pixels",155),"Proof pixels per em",28,300)
    title=text_value(request.get("title","Recorded weight samples"),"Proof caption",90)
    test=[]
    photos=[]
    for value in weights(request.get("weights"),axis):
        sample,image=proof_row(raw,code,value,px)
        test.append(sample)
        photos.append(image)
    report={"title":title,"codepoint":code,"native_px":px,"font":head["sha256"],"rows":test,
            "method":"Representative independently rendered weights"}
    return report,scaled_page(raw,report,test,photos)


def proof_csv(report):
    return csv_table(("weight","ink_pixels","connected_raster_components","contours","advance","x0","y0","x1","y1","font_digest"),
                     [(row["weight"],row["ink_pixels"],row["components"],row["outline_count"],row["advance"],*row["pixel_box"],row["sha256"])
                      for row in report["rows"]])


def proof_point(report,raw):
    point=sequence(raw,"Proof pixel position",2,2)
    shape=report["frame"]
    return integer(point[0],"Proof x",0,shape[0]-1),integer(point[1],"Proof y",0,shape[1]-1)


def sampled_pixels(raw,doc):
    report,pane=fontio.raster_proof(raw,doc.get("codepoint"),doc.get("weight"),doc.get("pixels",150))
    location=proof_point(report,doc.get("point"))
    return {"weight":report["design"]["actual_weight"],"native_px_per_em":report["raster_pixels_per_em"],
            "expected_codepoint":report["design"]["codepoint"],"face_sha256":report["design"]["face_sha256"],
            "xy":location,"observed_alpha":pane.getpixel(location),"frame":report["frame"]}


def overlay_samples(one,two,doc):
    px=doc.get("pixels",150)
    expected,first=fontio.raster_proof(one,doc.get("codepoint"),doc.get("weight"),px)
    received,second=fontio.raster_proof(two,doc.get("codepoint"),doc.get("weight"),px)
    positions=[expected["render_bbox"],received["render_bbox"]]
    corner=[min(box[i] for box in positions) for i in (0,1)]
    last=[max(box[i] for box in positions) for i in (2,3)]
    size=[max(1,b-a+42) for a,b in zip(corner,last,strict=True)]
    arrays=[]
    for picture,location in zip((first,second),positions,strict=True):
        layer=Image.new("L",size,0)
        shift=(21+location[0]-corner[0]-16,21+location[1]-corner[1]-16)
        layer.paste(picture,shift)
        arrays.append(np.asarray(layer)>=180)
    all_ink=np.zeros((size[1],size[0],3),np.uint8)
    all_ink[:]=PAPER
    a,b=arrays
    all_ink[a&~b]=(39,134,203)
    all_ink[b&~a]=(225,108,64)
    all_ink[a&b]=(37,72,56)
    report={"expected_only":int(np.count_nonzero(a&~b)),"received_only":int(np.count_nonzero(b&~a)),
            "shared":int(np.count_nonzero(a&b)),"baseline_origin":corner,"size":size,
            "expected":expected["design"]["face_sha256"],"received":received["design"]["face_sha256"]}
    return report,all_ink
