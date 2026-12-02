"""Visible outline provenance, contour direction and calibrated raster stations for a retained original."""

from collections import Counter
from math import atan2,degrees,pi

import numpy as np
from PIL import Image,ImageDraw

from . import outlines,proofs
from .geometry import signed_area
from .template import csv_table
from .values import InputError,integer,mapping,rounded,value_range


MAX_STATIONS=260
OUTLINE_COLOR=(23,122,99)
COUNTER_COLOR=(193,84,49)
LIMIT_MARKS=100


def ring_limits(row):
    sample=np.array(row["font"],dtype=np.float64)
    dim=sample.max(axis=0)-sample.min(axis=0)
    return {"overall_width":rounded(dim[0]),"overall_height":rounded(dim[1]),
            "signed_area":rounded(signed_area(sample),4),"points":len(sample)}


def shape_turns(source):
    chain=np.asarray(source,dtype=float)
    turn=np.roll(chain,-1,axis=0)-chain
    before=np.roll(turn,1,axis=0)
    results=[]
    for index,(a,b) in enumerate(zip(before,turn,strict=True)):
        cross=a[0]*b[1]-a[1]*b[0]
        dot=float(np.dot(a,b))
        angle=degrees(atan2(cross,dot))
        results.append((index,round(angle,4)))
    return results


def summary(row):
    chain=np.asarray(row["font"],dtype=float)
    deltas=np.roll(chain,-1,axis=0)-chain
    length=np.linalg.norm(deltas,axis=-1)
    perimeter=float(length.sum())
    turns=shape_turns(chain)
    polygon=abs(signed_area(chain))
    return {
        "index":row["contour"],"role":row["role"],"nesting":row["nesting"],"limits":ring_limits(row),
        "perimeter":rounded(perimeter,4),"longest_edge":rounded(length.max(),4),
        "compactness":rounded(4*pi*polygon/(perimeter**2),5) if perimeter else None,
        "plain_corners":[{"vertex":ind,"degrees":value} for ind,value in turns if abs(value)>22],
        "native_box":row["source_bounds"],"type_origin":chain[0].tolist(),
    }


def full_review(evidence):
    body=evidence["body"]
    lines=[summary(row) for row in body["contours"]]
    counts=Counter(row["role"] for row in lines)
    coordinates=body["settings"]
    return {"glyph":evidence["glyph"],"observed_pixels":body["observed"],"missing":body["missing"],
            "native_ruler":coordinates["native_anchor"],"source_id":evidence["original"]["id"],"reading":evidence["id"],
            "scale_px_per_em":coordinates["pixels_per_em"],"contours":lines,"geometry_count":dict(counts)}


def read_outline(saved,raw_index):
    body=saved["body"]
    found=body["contours"]
    if not found:
        raise InputError("Read an actual closed outline from the source first.")
    which=integer(raw_index,"Outline index",0,len(found)-1)
    return found[which]


def nearest_native(plane,pt):
    x,y=(int(value) for value in np.rint(pt))
    if 0<=x<plane.width and 0<=y<plane.height:
        return plane.point([x,y])
    return {"x":x,"y":y,"supported":False,"rgb":None,"gray":None}


def layout_stations(points,count):
    closed=np.vstack((points,points[0]))
    diffs=np.diff(closed,axis=0)
    totals=np.linalg.norm(diffs,axis=1)
    running=np.cumsum(np.r_[0.,totals])
    if running[-1]<=1e-8:
        raise InputError("This outline has no measurable native length.")
    wanted=np.arange(count)*running[-1]/count
    segments=np.searchsorted(running,wanted,side="right")-1
    heads=totals[segments]
    frac=np.divide(wanted-running[segments],heads,out=np.zeros_like(wanted),where=heads>0)
    ratios=diffs[segments]/heads[:,None]
    marks=closed[segments]+diffs[segments]*frac[:,None]
    return wanted,marks,ratios


def transect_rows(plane,native,axis,distance):
    normal=np.array([axis[1],-axis[0]])
    requested=[native+mult*normal*distance for mult in (-1,0,1)]
    return [nearest_native(plane,at) for at in requested]


def visible_station(source,reads,index,length,min_delta):
    inner,on,outer=reads
    if not inner["supported"] or not outer["supported"]:
        contrast=None
        conclusion="missing original side"
    else:
        contrast=original_contrast(inner,outer)
        conclusion="edge seen" if contrast>=min_delta else "weak visible transition"
    return {"index":index,"along_native":rounded(length,5),"path_xy":[rounded(x,5) for x in source],
            "side_one":inner,"side_two":outer,"at_outline":on,"gray_delta":contrast,"state":conclusion}


def original_contrast(one,two):
    return round(abs(one["gray"]-two["gray"]),4)


def station_report(plane,reading,raw):
    doc=mapping(raw,"Outline native stations")
    loop=read_outline(reading,doc.get("contour",0))
    count=integer(doc.get("stations",100),"Proof station count",12,MAX_STATIONS)
    distance=value_range(doc.get("inset",2.5),"Normal sampling distance in pixels",.6,12)
    minimum=value_range(doc.get("minimum_contrast",42),"Actual gray difference",2,190)
    reference=np.asarray(loop["source"],dtype=float)
    along,source,direction=layout_stations(reference,count)
    found=[]
    for i,(where,at,line) in enumerate(zip(along,source,direction,strict=True)):
        reads=transect_rows(plane,at,line,distance)
        found.append(visible_station(at,reads,i,where,minimum))
    count_by_state=Counter(row["state"] for row in found)
    edges=[row["gray_delta"] for row in found if row["gray_delta"] is not None]
    return {"glyph":reading["glyph"],"source":reading["original"]["id"],"reading":reading["id"],
            "outline":loop["contour"],"role":loop["role"],"read_options":{"inset":distance,"minimum_contrast":minimum,"stations":count},
            "counts":dict(count_by_state),"mean_actual_delta":rounded(np.mean(edges),5) if edges else None,
            "native":found}


def native_station_csv(report):
    columns=("outline","index","length_in_native_pixels","path_x","path_y","side_one_x","side_one_y","side_one_gray",
             "side_two_x","side_two_y","side_two_gray","gray_difference","decision")
    return csv_table(columns,[(report["outline"],row["index"],row["along_native"],*row["path_xy"],
                              row["side_one"]["x"],row["side_one"]["y"],row["side_one"]["gray"],
                              row["side_two"]["x"],row["side_two"]["y"],row["side_two"]["gray"],
                              row["gray_delta"],row["state"]) for row in report["native"]])


def visible_bounds(sources,width,height):
    measured=np.array([item["path_xy"] for item in sources])
    low=np.maximum([0,0],np.floor(measured.min(axis=0)-14))
    high=np.minimum([width,height],np.ceil(measured.max(axis=0)+16))
    return tuple(map(int,[*low,*high]))


def visible_overview(plane,report):
    bounds=visible_bounds(report["native"],plane.width,plane.height)
    x,y,r,b=bounds
    source=np.array(plane.rgb[y:b,x:r],copy=True)
    source[~plane.support[y:b,x:r]]=(167,108,169)
    crop=Image.fromarray(source)
    scale=min(1.65,700/crop.width,510/crop.height)
    crop=crop.resize((int(crop.width*scale),int(crop.height*scale)),Image.Resampling.NEAREST)
    panel,view=proofs.make_panel(max(510,crop.width+64),crop.height+192,
                                f"Outline station map / {report['glyph']}",
                                f"Original crop {bounds} · path {report['outline']} · native display")
    panel.paste(crop,(32,96))
    colors={"edge seen":OUTLINE_COLOR,"weak visible transition":COUNTER_COLOR,"missing original side":(151,76,160)}
    for item in report["native"][::max(1,len(report["native"])//LIMIT_MARKS)]:
        xunit,yunit=item["path_xy"]
        px=32+(xunit-x)*scale
        py=96+(yunit-y)*scale
        view.ellipse([px-2,py-2,px+2,py+2],outline=colors[item["state"]],width=2)
    position=crop.height+111
    for category,tally in sorted(report["counts"].items()):
        view.text((33,position),f"{category}: {tally}",fill=colors[category],font=proofs.ink_font(13))
        position+=19
    return proofs.as_png(panel)
