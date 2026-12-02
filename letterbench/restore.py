"""Restore a replayed delivery to a separate local folder with its actual scans and fonts."""

from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

from . import exchange,fontio
from .imaging import read_scan
from .template import canonical,digest,protocol_json
from .values import InputError,mapping,now_iso,sequence,text_value


def material(archive,source,store):
    raw=source["source"]
    original=archive.read(raw["original"]["file"])
    support=archive.read(raw["input_mask"]["file"]) if raw.get("input_mask") else None
    source_scan=read_scan(original,support)
    files=[store.stash(data) for data in (source_scan.source,source_scan.native,source_scan.coverage,source_scan.input_mask)]
    native={
        "details":source_scan.metadata(),"source_labels":source["label"],"ids":files,
        "original_key":source["source_id"],"reading_key":source["reading_id"],
        "scan_id":uuid4().hex,"trace_id":uuid4().hex,
        "glyph":source["glyph"],"ordinal":source["ordinal"],"reading":source["reading"],
        "filename":raw["original"]["file"].split("/")[-1],
    }
    return native


def rewrite_context(settings,known):
    output=dict(settings)
    gloss=[]
    for glyph in output["glyphs"]:
        refs=glyph["masters"]
        replacement=[known[old]["trace_id"] for old in refs]
        gloss.append(glyph|{"masters":replacement})
    output["glyphs"]=gloss
    return output


def print_roles(settings):
    rules={}
    for glyph in settings["glyphs"]:
        light,heavy=glyph["masters"]
        rules[light]="light"
        rules[heavy]="heavy"
    return rules


def write_originals(conn,project,materials,roles,stamp):
    installed={}
    for item in materials:
        old=item["original_key"]
        if old in installed:
            scan=installed[old]
        else:
            scan=item["scan_id"]
            connect=(scan,project,item["glyph"],item["source_labels"],item["filename"],
                     roles[item["reading_key"]],canonical(item["details"]),*item["ids"],stamp)
            conn.execute("INSERT INTO original VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",connect)
            installed[old]=scan
        proof=canonical(item["reading"])
        conn.execute("INSERT INTO trace VALUES (?,?,?,?,?,?)",
            (item["trace_id"],scan,item["ordinal"],proof,digest(proof.encode()),stamp))


def import_artifact(archive,header,filepath,store):
    address=header["actual_face"]["file"]
    raw=archive.read(address)
    current=store.stash(raw)
    reprint=None
    if header.get("received"):
        received=header["received"]
        member=received["font"]["file"]
        opened=archive.read(member)
        info=fontio.face_info(opened)
        if current==info["sha256"]:
            raise InputError("The declared independent return is identical to its retained face.")
        reprint={"font":store.stash(opened),"document":info,"label":received["title"],"notes":received.get("notes",""),
                 "filename":member.split("/")[-1]}
    return current,reprint


def retain_separately(store,header,name,materials,expected,received):
    project=uuid4().hex
    face=uuid4().hex
    stamp=now_iso()
    roles=print_roles(header["settings"])
    by_original={item["reading_key"]:item for item in materials}
    copies=canonical(rewrite_context(header["settings"],by_original))
    trial=header.get("trial")
    independent_key=uuid4().hex if received else None
    saved_trial=uuid4().hex if trial else None
    with store.session(True) as conn:
        conn.execute("INSERT INTO project VALUES (?,?,?,?)",(project,name,1,stamp))
        write_originals(conn,project,materials,roles,stamp)
        conn.execute("INSERT INTO retained VALUES (?,?,?,?,?,?,?)",
                     (face,project,header["caption"],copies,digest(copies.encode()),expected,stamp))
        if received:
            conn.execute("INSERT INTO received VALUES (?,?,?,?,?,?,?,?,?)",
                (independent_key,project,face,received["label"],received["filename"],received["font"],
                 canonical(received["document"]),received["notes"],stamp))
        if trial:
            report=canonical(trial["report"])
            conn.execute("INSERT INTO trial VALUES (?,?,?,?,?,?,?,?)",
                         (saved_trial,project,face,independent_key if trial["independent"] else None,
                          trial["caption"],report,digest(report.encode()),stamp))
    return {"project":project,"face":face,"receipt":independent_key,"trial":saved_trial,
            "source_count":len(materials),"verified":True,"font_sha256":expected}


def local_restore(store,raw,title):
    receipt=exchange.verify(raw,True)
    name=text_value(title,"Name of separate restored project",90)
    with ZipFile(BytesIO(raw)) as archive:
        header=protocol_json(archive.read(exchange.HEADER),"Normal face manifest",5*1024*1024)
        matrices=sequence(header["masters"],"Native outlines to recover",2,80)
        materials=[material(archive,row,store) for row in matrices]
        output,reprint=import_artifact(archive,header,name,store)
    report=retain_separately(store,header,name,materials,output,reprint)
    return report|{"restored_packet_sha256":receipt["archive_sha256"]}
