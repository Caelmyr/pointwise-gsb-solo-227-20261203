"""Saved selections of source reads and representative actual font proof targets."""

from collections import Counter
from uuid import uuid4

from . import fontio
from .template import canonical,csv_table,digest
from .values import InputError,integer,mapping,now_iso,record_id,sequence,text_value


TABLE="""
CREATE TABLE IF NOT EXISTS proof_queue(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), face TEXT NOT NULL REFERENCES retained(id),
 title TEXT NOT NULL, doc TEXT NOT NULL, sha TEXT NOT NULL, stamp TEXT NOT NULL
)
"""


def install(conn):
    conn.execute(TABLE)


def expected_scope(store,project,key):
    saved=store.face(project,key)
    face=saved["doc"]
    return saved,{glyph["codepoint"]:glyph for glyph in face["glyphs"]}


def requested_cells(store,project,key,content):
    opts=mapping(content,"Define typography review targets")
    face,glyphs=expected_scope(store,project,key)
    rows=sequence(opts.get("targets"),"Font proof targets",1,35)
    axis=face["doc"]["axis"]
    found=[]
    seen=set()
    for raw in rows:
        entry=mapping(raw,"A print witness target")
        code=fontio.codepoint(entry.get("codepoint"))
        if code not in glyphs:
            raise InputError("Choose a character from these retained master plates.")
        weight=integer(entry.get("weight"),"Sample weight",axis["min"],axis["max"])
        size=integer(entry.get("pixels",130),"Sample proof scale",20,300)
        title=text_value(entry.get("label",f"U+{code:04X} at {weight}"),"Proof target name",70)
        if (code,weight,size) in seen:
            raise InputError("Use each actual proof target only once.")
        seen.add((code,weight,size))
        found.append({"codepoint":code,"weight":weight,"pixels":size,"label":title,"master_reads":glyphs[code]["masters"]})
    return face,found


def prepare_rows(raw,preflight):
    measured=[]
    for item in preflight:
        observed,_=fontio.raster_proof(raw,item["codepoint"],item["weight"],item["pixels"])
        recognized={
            "face_sha256":observed["design"]["face_sha256"],"native_advance":observed["design"]["advance"],
            "bounds":observed["render_bbox"],"ink_pixels":observed["ink_pixels"],
            "raster_components":observed["components"],"path_count":len(observed["design"]["contours"]),
        }
        measured.append(item|{"seen":recognized})
    return measured


def index(conn,project,queue):
    from .store import Conflict,Missing,converted
    record_id(queue,"font proof queue")
    row=conn.execute("SELECT * FROM proof_queue WHERE project=? AND id=?",(project,queue)).fetchone()
    if row is None:
        raise Missing("Choose a saved list of actual proof targets.")
    data=converted(row,"doc")
    if digest(canonical(data["doc"]).encode())!=data["sha"]:
        raise Conflict("The saved proof target set has changed.")
    return data


def create(store,project,face,raw):
    title=text_value(raw.get("title"),"Proof queue name",80)
    master,settings=requested_cells(store,project,face,raw)
    proof=prepare_rows(store.blob(master["font"]),settings)
    result=canonical({"face":face,"font":master["font"],"targets":proof,
                      "sample_type":"ordinary explicit native weight readback"})
    key=uuid4().hex
    with store.session(True) as conn:
        conn.execute("INSERT INTO proof_queue VALUES (?,?,?,?,?,?,?)",
                     (key,project,face,title,result,digest(result.encode()),now_iso()))
        return index(conn,project,key)


def load(store,project,key):
    with store.session() as conn:
        return index(conn,project,key)


def list_face(store,project,key):
    store.face(project,key)
    with store.session() as conn:
        return {"lists":[dict(row) for row in conn.execute(
            "SELECT id,title,sha,stamp FROM proof_queue WHERE project=? AND face=? ORDER BY stamp DESC,id DESC",
            (project,key))]}


def domain_decision(found,expected):
    if found is None:
        return "no supported returned glyph or weight"
    reads=found["seen"]
    designated=expected["seen"]
    if reads["raster_components"]!=designated["raster_components"]:
        return "different components at target"
    if reads["bounds"]!=designated["bounds"] or reads["native_advance"]!=designated["native_advance"]:
        return "different bounds or advance at target"
    return "same ordinary target shape metrics"


def compare(store,project,key,incoming):
    queue=load(store,project,key)
    returned=store.receipt(project,incoming)
    if returned["retained"]!=queue["face"]:
        raise InputError("This independent font came back for another retained typeface.")
    addr=returned["font"]
    file=store.blob(addr)
    coverage=fontio.face_info(file)
    current={line["codepoint"] for line in coverage["glyphs"]}
    axis=coverage["axis"]
    expected=queue["doc"]["targets"]
    rowset=[]
    for item in expected:
        eligible=item["codepoint"] in current and axis["min"]<=item["weight"]<=axis["max"]
        found=prepare_rows(file,[item])[0] if eligible else None
        statement=domain_decision(found,item)
        rowset.append({"label":item["label"],"codepoint":item["codepoint"],"weight":item["weight"],"pixels":item["pixels"],
                       "expected":item["seen"],"actual":found["seen"] if found else None,"result":statement})
    return {"queue":key,"receipt":incoming,"results":rowset,"counts":dict(Counter(x["result"] for x in rowset)),
            "retained":queue["doc"]["font"],"actual_return":addr,"caption":queue["title"]}


def result_csv(items):
    cols=("label","glyph_code","weight","pixels_per_em","source_raster_components","returned_raster_components",
          "expected_advance","actual_advance","decision")
    return csv_table(cols,[(item["label"],item["codepoint"],item["weight"],item["pixels"],item["expected"]["raster_components"],
                           item["actual"]["raster_components"] if item["actual"] else None,item["expected"]["native_advance"],
                           item["actual"]["native_advance"] if item["actual"] else None,item["result"])
                          for item in items["results"]])
