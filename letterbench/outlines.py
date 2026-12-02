"""Trace actual ink regions into registered polygon paths with named native evidence."""

from collections import Counter
from dataclasses import dataclass
from math import ceil

import numpy as np
from scipy.ndimage import binary_erosion,label

from . import contours
from .geometry import signed_area
from .imaging import Plane,png
from .template import MAX_CONTOURS,MAX_POINTS
from .values import InputError,integer,mapping,point,rounded,sequence,value_range


FOUR=np.array([[0,1,0],[1,1,1],[0,1,0]],dtype=np.uint8)
MAX_FRAME_PIXELS=650000


@dataclass(frozen=True)
class Crop:
    left:int
    top:int
    right:int
    bottom:int

    @property
    def wide(self):
        return self.right-self.left

    @property
    def high(self):
        return self.bottom-self.top

    @property
    def slices(self):
        return slice(self.top,self.bottom),slice(self.left,self.right)

    def public(self):
        return [self.left,self.top,self.right,self.bottom]

    @classmethod
    def read(cls,raw,plane):
        left,top,right,bottom=sequence(raw,"Original crop bounds",4,4)
        l=integer(left,"Crop left",0,plane.width-4)
        t=integer(top,"Crop top",0,plane.height-4)
        r=integer(right,"Crop right",l+4,plane.width)
        b=integer(bottom,"Crop bottom",t+4,plane.height)
        if (r-l)*(b-t)>MAX_FRAME_PIXELS:
            raise InputError("Choose a glyph crop with at most 650,000 original pixels.")
        return cls(l,t,r,b)


@dataclass(frozen=True)
class Ruler:
    native:tuple
    units:tuple
    pixels_per_em:float

    @classmethod
    def read(cls,data,plane):
        origin=point(data.get("native_anchor"),"Printed calibration point")
        if not (0<=origin[0]<plane.width and 0<=origin[1]<plane.height):
            raise InputError("The calibration point must be in the original image.")
        coordinates=point(data.get("font_anchor"),"Anchor in design units")
        scale=value_range(data.get("pixels_per_em"),"Original pixels per 1,000 design units",30,8000)
        return cls(origin,coordinates,scale)

    @property
    def ratio(self):
        return 1000/self.pixels_per_em

    def to_units(self,geometry):
        x,y=np.asarray(geometry,dtype=float).T
        return np.column_stack(((x-self.native[0])*self.ratio+self.units[0],
                                (self.native[1]-y)*self.ratio+self.units[1]))

    def public(self):
        return {"native_anchor":list(self.native),"font_anchor":list(self.units),"pixels_per_em":self.pixels_per_em}


@dataclass(frozen=True)
class TraceSettings:
    region:Crop
    ruler:Ruler
    dark:float
    saturation:float
    minimum:int
    simplify:float

    @classmethod
    def read(cls,raw,plane):
        document=mapping(raw,"Original contour settings")
        return cls(Crop.read(document.get("crop"),plane),Ruler.read(document,plane),
                   value_range(document.get("ink_below",91),"Maximum original luminance for ink",8,230),
                   value_range(document.get("max_chroma",35),"Maximum RGB channel spread",1,255),
                   integer(document.get("minimum_component",9),"Minimum ink island size",1,2500),
                   value_range(document.get("simplify",.45),"Original outline tolerance",0,3))

    def public(self):
        return self.ruler.public()|{
            "crop":self.region.public(),"ink_below":self.dark,
            "max_chroma":self.saturation,"minimum_component":self.minimum,"simplify":self.simplify,
        }


def evidence_plane(plane,strategy):
    frame=strategy.region.slices
    rgb=plane.rgb[frame]
    nominal=plane.support[frame]
    ink=(plane.gray[frame]<=strategy.dark)&(np.ptp(rgb,axis=-1)<=strategy.saturation)&nominal
    by_component,count=label(ink,structure=FOUR)
    sizes=np.bincount(by_component.ravel())
    sizes[0]=0
    keep=sizes>=strategy.minimum
    return ink,keep[by_component],nominal,count


def if_close(vertices):
    if len(vertices)>1 and np.allclose(vertices[0],vertices[-1]):
        return vertices[:-1]
    return vertices


def choose_corner(vertices):
    return int(np.lexsort((vertices[:,0],vertices[:,1]))[0])


def outline_start(values):
    return np.roll(values,-choose_corner(values),axis=0)


def perpendicular_distances(chunk, start, finish):
    segment=finish-start
    width=np.linalg.norm(segment)
    if width<1e-9:
        return np.linalg.norm(chunk-start,axis=1)
    offsets=chunk-start
    return np.abs(offsets[:,0]*segment[1]-offsets[:,1]*segment[0])/width


def reduce_path(values,tolerance):
    if tolerance<=0 or len(values)<4:
        return values
    stack=[(0,len(values)-1)]
    keeps={0,len(values)-1}
    while stack:
        a,b=stack.pop()
        if b-a<=1:
            continue
        errors=perpendicular_distances(values[a+1:b],values[a],values[b])
        far=int(np.argmax(errors))
        if errors[far]>tolerance:
            mid=a+1+far
            keeps.add(mid)
            stack.extend(((a,mid),(mid,b)))
    return values[sorted(keeps)]


def compress_ring(ring, tolerance):
    if len(ring)<5 or tolerance<=0:
        return ring
    original=outline_start(ring)
    corner=int(np.argmax(np.linalg.norm(original-original[0],axis=1)))
    front=reduce_path(original[:corner+1],tolerance)
    back=reduce_path(np.vstack((original[corner:],original[:1])),tolerance)
    chained=np.vstack((front[:-1],back[:-1]))
    return chained if len(chained)>=3 else original


def respace(vertices,size):
    loop=np.vstack((vertices,vertices[0]))
    lengths=np.linalg.norm(np.diff(loop,axis=0),axis=1)
    stops=np.cumsum(np.r_[0,lengths])
    if stops[-1]<=1e-9:
        raise InputError("A contour must have a measurable perimeter.")
    marks=np.arange(size)*stops[-1]/size
    out=np.column_stack([np.interp(marks,stops,loop[:,axis]) for axis in (0,1)])
    return out


def enclosed(at,well):
    x,y=at
    hit=False
    for (x1,y1),(x2,y2) in zip(well,np.roll(well,-1,axis=0),strict=True):
        if (y1>y)!=(y2>y):
            bound=x1+(x2-x1)*(y-y1)/(y2-y1)
            if x<bound:
                hit=not hit
    return hit


def classify_ring(vertices,others):
    sample=vertices[0]
    return sum(enclosed(sample,test) for test in others if test is not vertices)


def source_bounds(vertices):
    return [rounded(v,4) for v in (*vertices.min(axis=0),*vertices.max(axis=0))]


def trace(plane,raw):
    picked=TraceSettings.read(raw,plane)
    measured,ink,support,count=evidence_plane(plane,picked)
    works=contours.contours(ink.astype(float),support,.5,2.)
    drawn=[]
    notes=[]
    offset=[picked.region.left,picked.region.top]
    for feature in works:
        coords=(if_close(feature.axes) if feature.closed else feature.axes)+offset
        if not feature.closed:
            notes.append({"state":"open observed outline","source_bounds":source_bounds(coords),"length":rounded(feature.length_px)})
            continue
        if len(coords)>=3 and abs(signed_area(coords))>1.:
            drawn.append(coords)
    if len(drawn)>MAX_CONTOURS:
        raise InputError(f"The crop has more than {MAX_CONTOURS} distinct outlines.")
    named=[]
    for path in sorted(drawn,key=lambda row:(row[:,0].mean(),row[:,1].mean())):
        nesting=classify_ring(path,drawn)
        thin=compress_ring(path,picked.simplify)
        if len(thin)>MAX_POINTS:
            raise InputError(f"An outline retains over {MAX_POINTS} vertices. Adjust the visible tolerance.")
        desired=-1 if nesting%2==0 else 1
        font=picked.ruler.to_units(thin)
        if np.sign(signed_area(font))!=desired:
            thin=np.flip(thin,axis=0)
            font=np.flip(font,axis=0)
        start=choose_corner(thin)
        row={"contour":len(named),"role":"counter" if nesting%2 else "ink","nesting":nesting,
             "source":np.roll(thin,-start,axis=0).round(5).tolist(),
             "font":np.roll(font,-start,axis=0).round(5).tolist(),
             "source_bounds":source_bounds(path),"perimeter_original":rounded(np.linalg.norm(np.diff(np.vstack((path,path[0])),axis=0),axis=1).sum())}
        row["source_center"]=[rounded((a+b)/2,5) for a,b in zip(row["source_bounds"][:2],row["source_bounds"][2:],strict=True)]
        named.append(row)
    omitted=int(support.size-support.sum())
    for y,x in zip(*np.nonzero((~support)&(~binary_erosion(~ink,FOUR)))):
        if len(notes)>=30:
            break
        notes.append({"state":"unsupported near retained ink","original":[int(x+offset[0]),int(y+offset[1])]})
    return {"settings":picked.public(),"contours":named,"problems":notes,"observed":int(support.sum()),
            "nominal":support.size,"missing":omitted,"ink_components_before_pruning":int(count),
            "ink_pixels":int(measured.sum()),"retained_ink_pixels":int(ink.sum())}


def isolate(plane,raw):
    picked=TraceSettings.read(raw,plane)
    _,ink,support,_=evidence_plane(plane,picked)
    result=np.zeros((*support.shape,4),dtype=np.uint8)
    result[support]=(250,248,233,255)
    result[ink]=(30,45,37,255)
    return png(result)


def contour_rows(edition):
    from .template import csv_table
    return csv_table(("contour","role","index","original_x","original_y","type_x","type_y"),[
        (row["contour"],row["role"],index,*a,*b)
        for row in edition["contours"]
        for index,(a,b) in enumerate(zip(row["source"],row["font"],strict=True))
    ])


def outline_overlay(plane,edition):
    from PIL import Image,ImageDraw
    image=plane.rgb.copy()
    image[~plane.support]=(169,115,166)
    paper=Image.fromarray(image)
    draw=ImageDraw.Draw(paper)
    styles={"ink":(23,174,145),"counter":(219,123,65)}
    for row in edition["contours"]:
        walk=[tuple(v) for v in row["source"]]
        draw.line([*walk,walk[0]],fill=styles[row["role"]],width=2)
        for i,(x,y) in enumerate(walk):
            draw.ellipse([x-1.5,y-1.5,x+1.5,y+1.5],fill=(30,73,64))
            if i==0:
                draw.text((x+4,y-6),str(row["contour"]),fill=(38,56,44))
    box=edition["settings"]["crop"]
    draw.rectangle((box[0],box[1],box[2]-1,box[3]-1),outline=(76,120,102),width=1)
    return png(np.asarray(paper))
