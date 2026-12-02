"""Fit an independent native ruler and report held-out measurements on the original paper."""

from math import hypot

import numpy as np
from PIL import Image

from . import proofs
from .geometry import registered_point
from .template import csv_table
from .values import InputError,mapping,point,rounded,sequence,text_value,value_range


COLORS={"fit":(36,108,153),"held out":(172,99,67),"missed":(156,76,152)}


def sample_position(plane,row,index):
    doc=mapping(row,"Calibration original mark")
    name=text_value(doc.get("name","Mark "+str(index)),"Ruler mark name",36)
    native=registered_point(doc.get("original"),(plane.width,plane.height),"Ruler native mark")
    design=point(doc.get("design"),"Known design coordinate")
    cell=[int(np.floor(v+.5)) for v in native]
    observed=plane.point(cell)
    return {"name":name,"original":native,"design":design,"source":observed}


def check_each(plane,body):
    control=sequence(body.get("fit"),"Fitted printed mark list",3,14)
    check=sequence(body.get("holdout"),"Independent printed mark list",1,16)
    fit=[sample_position(plane,item,i) for i,item in enumerate(control,1)]
    held=[sample_position(plane,item,i) for i,item in enumerate(check,1)]
    labels=[item["name"] for item in fit+held]
    if len(labels)!=len(set(labels)):
        raise InputError("Use separate unique names for fitted and independently checked ruler marks.")
    if len({item["original"] for item in fit+held})!=len(labels):
        raise InputError("Repeat and fit markers must be different actual native locations.")
    if not all(row["source"]["supported"] for row in fit):
        raise InputError("Choose actual observed source marks for the ruler fit.")
    return fit,held


def matrix_fit(before,target):
    native=np.asarray(before,dtype=float)
    desired=np.asarray(target,dtype=float)
    spans=np.ptp(native,axis=0)
    if any(value<10 for value in spans):
        raise InputError("Calibration marks have too little separation in one page direction.")
    midpoint=native.mean(axis=0)
    centered=native-midpoint
    A=np.column_stack((centered,np.ones(len(native))))
    transform,res,rank,vals=np.linalg.lstsq(A,desired,rcond=None)
    if rank<3 or vals[0]/vals[-1]>2000:
        raise InputError("Use noncollinear printed ruler marks.")
    if np.linalg.det(transform[:2,:])>=-1e-8:
        raise InputError("The printed ruler must convert downwards paper rows to upwards font coordinates.")
    verify=np.linalg.svd(transform[:2,:],compute_uv=False)
    if verify[-1]<=.05 or verify[0]/verify[-1]>1.8:
        raise InputError("The selected marks imply an extreme print skew or scale.")
    return transform,midpoint,verify


def actual_calibration(plane,raw):
    info=mapping(raw,"Independent print calibration")
    tolerance=value_range(info.get("tolerance",10),"Design-unit residual tolerance",.1,200)
    train,exam=check_each(plane,info)
    fit,origin,stretch=matrix_fit([q["original"] for q in train],[q["design"] for q in train])
    records=[]
    for kind,group in (("fit",train),("held out",exam)):
        for row in group:
            projected=np.r_[np.asarray(row["original"])-origin,1.]@fit
            measured=row["source"]["supported"]
            delta=np.asarray(row["design"])-projected
            length=float(np.linalg.norm(delta)) if measured else None
            category=("within tolerance" if length<=tolerance else "residual above tolerance") if length is not None else "needs original evidence"
            records.append(row|{"source":row["source"],"kind":kind,"projected":projected.round(6).tolist(),
                                 "residual":rounded(length,6) if length is not None else None,"decision":category})
    call={"first":[rounded(v,7) for v in fit[0,:]],"second":[rounded(v,7) for v in fit[1,:]],
          "origin_design":fit[2,:].round(6).tolist(),"origin_native":origin.round(6).tolist()}
    return {"ruler":call,"scale_units_per_px":stretch.round(7).tolist(),
            "tolerance":tolerance,"marks":records,"checked":len(exam),"statement":"Held-out source was never used for the fit."}


def matrix_csv(data):
    keys=("landmark","role","native_x","native_y","desired_x","desired_y","actual_x","actual_y","residual","decision")
    return csv_table(keys,[(row["name"],row["kind"],*row["original"],*row["design"],*row["projected"],row["residual"],row["decision"])
                           for row in data["marks"]])


def field_image(plane,valid):
    material=plane.rgb.copy()
    material[~plane.support]=(166,97,161)
    source=Image.fromarray(material)
    view=proofs.thumb_nearest(source,980,610)
    width=max(640,view.width+68)
    height=view.height+215+18*len(valid["marks"])
    sheet,painter=proofs.make_panel(width,height,"Original ruler fit and held-out checks",
                                  f"Actual source pixels  ·  design tolerance {valid['tolerance']}")
    sheet.paste(view,(32,100))
    residual=[]
    for item in valid["marks"]:
        raw_x,raw_y=item["original"]
        x=32+raw_x*view.width/plane.width
        y=100+raw_y*view.height/plane.height
        color=COLORS[item["kind"]] if item["residual"] is not None else COLORS["missed"]
        painter.ellipse((x-4,y-4,x+4,y+4),outline=color,width=2)
        painter.text((x+8,y-5),item["name"],font=proofs.ink_font(12),fill=color,stroke_width=1,stroke_fill=proofs.PAPER)
        residual.append((item["name"],item["decision"],item["residual"],color))
    for index,(name,verdict,num,color) in enumerate(residual):
        location=view.height+124+18*index
        value="" if num is None else f" · {num:g} design units"
        painter.text((35,location),f"{name}: {verdict}{value}",font=proofs.ink_font(12),fill=color)
    return proofs.as_png(sheet)
