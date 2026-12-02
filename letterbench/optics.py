"""Source-only optical checks for contours and separately scanned master plates."""

from dataclasses import dataclass

import numpy as np

from . import colour,contours,cover,quality,registration,render,optical_quality,transects
from .geometry import Registration,projected_preview,registered_point
from .imaging import png
from .values import InputError,integer,mapping,member,point,value_range


TOOLS={
    "focus":("Detail and blur on the paper glyph",quality.focus_grid),
    "colour":("Original ink and paper tone crops",colour.patch_colour),
    "backlight":("Ink contrast with local background variation",colour.exposure_falloff),
    "plate":("Paper density uniformity",quality.flatness_grid),
    "missing":("Gaps in original source evidence",cover.survey_gap),
    "histogram":("Native gray-level distribution",render.histogram_review),
    "edge":("Printed edge response",optical_quality.inspect_edge),
    "ink-level":("Supported contours of printing density",contours.draw_contours),
    "profile":("Raw section through an ink outline",transects.transect),
    "neutral":("Paper neutral reference",colour.neutral_balance),
    "symmetry":("Glyph-side ink differences",quality.symmetry_check),
}
PAIR={
    "align":("Independent prints alignment by held-out anchors",registration.registration_report),
    "exposure":("Independent print lighting comparison",registration.paired_light),
    "overlay":("Original registered plate preview",registration.overlay_payload),
    "shape-profile":("Compare independent ink-border profiles",transects.boundary_difference),
}


@dataclass(frozen=True)
class Scale:
    mm_per_pixel:float


@dataclass(frozen=True)
class ReadyFrame:
    rgb:np.ndarray
    valid:np.ndarray
    metadata:Scale

    @property
    def shape(self):
        return self.valid.shape


@dataclass(frozen=True)
class Paper:
    width:int
    height:int

    @property
    def bounds(self):
        return self.width,self.height


def specification():
    return [{"key":key,"label":row[0],"paired":key in PAIR} for key,row in (TOOLS|PAIR).items()]


def outside(plane):
    return [[0,0],[plane.width-1,0],[plane.width-1,plane.height-1],[0,plane.height-1]]


def wrap(plane,scale):
    if plane.support.size>3_600_000:
        raise InputError("Choose a teaching scan under 3.6 megapixels for the detailed optical checks.")
    return ReadyFrame(plane.rgb,plane.support,Scale(scale))


def chosen_incoming(store,project,source,raw):
    later=store.source(project,raw)
    if source["id"]==later["id"] or source["original"]==later["original"]:
        raise InputError("Use a separately prepared original for paired optical proof.")
    return later


def default_options(tool,data,plane,secondary):
    kwargs=dict(mapping(data.get("parameters",{}),"Optical options"))
    if tool in ("profile","shape-profile"):
        kwargs.setdefault("points",[[plane.width*.24,plane.height*.45],[plane.width*.76,plane.height*.45]])
    else:
        kwargs.setdefault("points",outside(plane))
    if secondary is not None and "markers" not in kwargs:
        kwargs["markers"]=[{"reference":u,"secondary":v} for u,v in zip(outside(plane),outside(secondary),strict=True)]
        kwargs.setdefault("model","affine")
        kwargs.setdefault("marker_tolerance_px",5)
    return kwargs


def run(store,project,capture,doc):
    request=mapping(doc,"Original print diagnostic")
    tool=member(request.get("tool"),{*TOOLS,*PAIR},"Optical tool")
    primary=store.source(project,capture)
    original=store.plane(primary)
    px_per_mm=request.get("pixels_per_mm")
    scale=1/value_range(px_per_mm,"Original pixels per millimeter",.04,5500) if px_per_mm is not None else 1.
    one=wrap(original,scale)
    if tool in PAIR:
        secondary=chosen_incoming(store,project,primary,request.get("second"))
        repeat=store.plane(secondary)
        title,function=PAIR[tool]
        answer,layers=function(one,wrap(repeat,scale),default_options(tool,request,original,repeat))
    else:
        secondary=None
        title,function=TOOLS[tool]
        answer,layers=function(one,default_options(tool,request,original,None))
    return answer|{"tool":tool,"caption":title,
                   "unit":"operator ruler millimeters" if px_per_mm is not None else "native pixel equivalents",
                   "original":primary["original"],"other":secondary["original"] if secondary else None},layers


def diagnostic_image(layers):
    allowed=("uncertain","gaps","cold","warm","shade","selection","permitted")
    marker=next((key for key in allowed if key in layers and layers[key].dtype==bool and layers[key].shape==layers["main"].shape),None)
    picture,scale=render.result_image(layers,{},marker)
    return render.png_bytes(picture)


def display_flat(plane,geometry):
    params=mapping(geometry,"Original plate registration")
    shape=Paper(integer(params.get("width"),"Printed working width",100,1600),
                integer(params.get("height"),"Printed working height",100,1600))
    perspective=Registration.read(params.get("corners"),shape,plane)
    return perspective,shape


def flatten(plane,raw):
    positioning,shape=display_flat(plane,raw)
    return projected_preview(positioning,plane,shape)


def independent_anchor(plane,doc):
    reg,shape=display_flat(plane,doc)
    report=reg.check(doc.get("paper_point"),doc.get("native_point"),plane,shape)
    report["geometry"]=reg.summary(shape)
    report["purpose"]="Independent check. Held-out points are excluded from the four-corner transform."
    return report
