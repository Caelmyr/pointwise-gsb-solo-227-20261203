"""Generate original practice masters with a separate colour ruler and real native contours."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image,ImageDraw,ImageFont


WIDTH=740
HEIGHT=540
PAPER=(250,246,235)
INK=(27,48,41)
GUIDE=(166,125,78)
SCALE=0.58
ANCHOR=[80,425]


def font(size):
    found=Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    return ImageFont.truetype(found,size) if found.is_file() else ImageFont.load_default(size=size)


def point(coords):
    x,y=coords
    return round(ANCHOR[0]+SCALE*x),round(ANCHOR[1]-SCALE*y)


def polygon(painter,poly,fill):
    painter.polygon([point(k) for k in poly],fill=fill)


def ring_borders(style):
    a=0 if style=="light" else 28
    outside=[(170-a,0),(170-a,623+a),(765+a,623+a),(765+a,0)]
    interior=[(305+a,120+a),(599-a,120+a),(599-a,501-a),(305+a,501-a)]
    return [outside,interior]


def step_borders(style):
    a=0 if style=="light" else 30
    return [[(190-a,0),(190-a,510+a),(445+a,510+a),(445+a,400+a),(595+a,400+a),
             (595+a,245+a),(765+a,245+a),(765+a,0)]]


GLYPHS={
    "frame":(0xE101,ring_borders),
    "stairs":(0xE102,step_borders),
}


def paper(glyph,style):
    number,paths=GLYPHS[glyph]
    actual="light" if style=="mask witness" else style
    img=Image.new("RGB",(WIDTH,HEIGHT),PAPER)
    p=ImageDraw.Draw(img)
    p.rectangle((19,20,WIDTH-20,HEIGHT-22),outline=(140,155,135),width=1)
    p.text((39,32),f"{glyph.capitalize()}   /   {style.capitalize()} original",fill=INK,font=font(26))
    p.text((39,72),"LETTERBENCH  •  PROGRAM-GENERATED PRINT SOURCE",fill=GUIDE,font=font(12))
    p.line((40,459,682,459),fill=(132,150,131),width=1)
    p.line((40,425,672,425),fill=GUIDE,width=1)
    for x in (80,196,312,428,544,660):
        p.line((x,465,x,477),fill=GUIDE,width=1)
        p.text((x-7,481),str(round((x-80)/SCALE)),font=font(11),fill=GUIDE)
    # The top of the crop begins at the printed border. Keep the title in the left margin.
    p.rectangle((130,15,600,103),fill=PAPER)
    p.text((619,48),"U+"+f"{number:04X}",fill=GUIDE,font=font(13))
    for i,part in enumerate(paths(actual)):
        polygon(p,part,PAPER if i else INK)
    mask=None
    if style=="mask witness":
        zone=Image.new("L",img.size,255)
        ImageDraw.Draw(zone).rectangle((160,179,206,223),fill=0)
        mask=encoded(zone)
    return encoded(img),mask


def encoded(image):
    output=BytesIO()
    image.save(output,format="PNG")
    return output.getvalue()


def start_settings():
    return {"crop":[135,12,585,444],"native_anchor":ANCHOR,"font_anchor":[0,0],"pixels_per_em":580,
            "ink_below":89,"max_chroma":37,"minimum_component":15,"simplify":.64}


def seed(store):
    project=store.create_project("Stencil type family teaching prints",True)
    room=project["id"]
    members=[]
    for key in GLYPHS:
        slots={}
        count=8 if key=="frame" else 12
        for style in ("light","heavy"):
            raw,mask=paper(key,style)
            original=store.add_scan(room,key,style.capitalize()+" original "+key,style,f"{key}-{style}.png",raw,mask)
            read=store.actual_read(room,original["id"],{"previous":0,"settings":start_settings()})
            slots[style]=read["id"]
        members.append({"name":key,"codepoint":GLYPHS[key][0],"advance":1000,"vertices":count}|slots)
    cut,mask=paper("frame","mask witness")
    witness=store.add_scan(room,"frame","Independent frame original with masked border","witness","masked-frame.png",cut,mask)
    store.actual_read(room,witness["id"],{"previous":0,"settings":start_settings()})
    store.keep_face(room,{"title":"Original two-master family","family":"LetterBench Teaching Shapes",
                          "axis":{"min":100,"max":1000},"glyphs":members})
    return store.case(room)
