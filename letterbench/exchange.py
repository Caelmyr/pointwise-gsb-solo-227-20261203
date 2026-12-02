"""Transfer actual variable faces, original paintings, and independently bound received files."""

from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZIP_DEFLATED,BadZipFile,ZipFile

from . import fontio,outlines,proofs
from .imaging import read_scan
from .template import canonical,csv_table,digest,protocol_json
from .values import InputError,boolean,integer,mapping,sequence,text_value


SCHEMA="letterbench.paper-face.v1"
MAX_ZIP=47*1024*1024
MAX_EXPANDED=86*1024*1024
MAX_ITEMS=250
HEADER="typeface.json"
ORIGINAL_ROLES=("original","input_mask","native","coverage")
PROPER_EXT={"image/png":".png","image/jpeg":".jpg","image/webp":".webp","image/tiff":".tif"}


def add_file(files,name,raw):
    if raw is None:
        return None
    previous=files.get(name)
    if previous is not None and previous!=raw:
        raise InputError("Two packet entries claim different originals under one file name.")
    files[name]=raw
    return {"file":name,"sha":digest(raw),"bytes":len(raw)}


def source_record(store,project,key,files):
    retained=store.evidence(project,key)
    original=retained["original"]
    actual={}
    prefix="source/"+original["id"]
    for role in ORIGINAL_ROLES:
        extension=PROPER_EXT[original["details"]["mime"]] if role=="original" else ".png"
        actual[role]=add_file(files,prefix+"-"+role+extension,store.blob(original[role]))
    label=original["label"]
    return {"label":label,"glyph":original["glyph"],"ordinal":retained["revision"],"source":actual,"reading":retained["body"],
            "reading_sha256":retained["sha"],"source_id":original["id"],"reading_id":key}


def return_record(store,project,key,face,files):
    result=store.receipt(project,key)
    if result["retained"]!=face:
        raise InputError("The chosen received face belongs to another retained issue.")
    return {"id":result["id"],"title":result["title"],"font":add_file(files,"incoming/"+result["id"]+".ttf",store.blob(result["font"])),
            "info":result["info"],"notes":result["author_note"]}


def trial_record(store,project,key,face,receipt):
    trial=store.recheck(project,key)
    if trial["retained"]!=face or (trial["receipt"] is not None and trial["receipt"]!=receipt):
        raise InputError("The chosen additional proof is for a different retained face or return.")
    return {"id":trial["id"],"caption":trial["title"],"sha":trial["doc_sha"],"report":trial["doc"],
            "independent":trial["receipt"] is not None}


def transfer_metadata(store,project,key,raw):
    args=mapping(raw,"Archive delivery options")
    saved=store.face(project,key)
    files={}
    examined=set()
    master=[]
    receive=args.get("receipt")
    for glyph in saved["doc"]["glyphs"]:
        for reading in glyph["masters"]:
            if reading not in examined:
                examined.add(reading)
                master.append(source_record(store,project,reading,files))
    headers={
        "schema":SCHEMA,"record":key,"caption":saved["title"],"source_project":project,
        "actual_face":add_file(files,"retained.ttf",store.blob(saved["font"])),
        "settings":saved["doc"],"settings_sha":saved["doc_sha"],"masters":master,
        "received":return_record(store,project,receive,key,files) if receive else None,
        "trial":trial_record(store,project,args.get("trial"),key,receive) if args.get("trial") else None,
    }
    if len(files)>MAX_ITEMS or sum(len(data) for data in files.values())>MAX_EXPANDED:
        raise InputError("Select a smaller face or fewer original plates for one evidence transfer.")
    return headers,files


def archive_zip(store,project,key,raw):
    recorded,files=transfer_metadata(store,project,key,raw)
    receipt=BytesIO()
    with ZipFile(receipt,"w",ZIP_DEFLATED,compresslevel=5) as archive:
        archive.writestr(HEADER,canonical(recorded))
        for name,value in sorted(files.items()):
            archive.writestr(name,value)
    data=receipt.getvalue()
    if len(data)>MAX_ZIP:
        raise InputError("The compressed portable file set is larger than 47 MiB.")
    return data


def inventory(archive):
    files=archive.infolist()
    count=len(files)
    if count<2 or count>MAX_ITEMS+1:
        raise InputError("The packet file count is not a valid letterform delivery.")
    if sum(member.file_size for member in files)>MAX_EXPANDED:
        raise InputError("The expanded evidence bundle exceeds the local limit.")
    visited=set()
    for item in files:
        path=PurePosixPath(item.filename)
        if item.is_dir() or item.flag_bits&1 or item.filename!=str(path) or path.is_absolute() or ".." in path.parts or len(path.parts)>3:
            raise InputError("The packet must contain only plain relative files.")
        if item.filename in visited or "\\" in item.filename:
            raise InputError("One packet file name is ambiguous.")
        visited.add(item.filename)
    if HEADER not in visited:
        raise InputError("The package has no LetterBench face manifest.")
    return visited


def read_reference(archive,raw,visited,marks):
    stamp=mapping(raw,"Delivered evidence reference")
    named=stamp.get("file")
    if named not in visited or named==HEADER:
        raise InputError("A declared original or real font is absent from the archive.")
    data=archive.read(named)
    if digest(data)!=stamp.get("sha") or len(data)!=stamp.get("bytes"):
        raise InputError(f"Delivered bytes fail the digest check for {named}.")
    marks.add(named)
    return data


def compare_trace(archive,raw,visited,marks,replay):
    source=mapping(raw,"Source registered outline")
    claims=mapping(source.get("source"),"Source and support information")
    references={}
    for role in ORIGINAL_ROLES:
        label=claims.get(role)
        if label is None and role!="input_mask":
            raise InputError("The original, normalized pixels and support all need references.")
        references[role]=read_reference(archive,label,visited,marks) if label else None
    body=mapping(source.get("reading"),"Retained trace")
    sha=digest(canonical(body).encode())
    if sha!=source.get("reading_sha256"):
        raise InputError("The saved outline record has an altered digest.")
    if replay:
        restored=read_scan(references["original"],references["input_mask"])
        if restored.native!=references["native"] or restored.coverage!=references["coverage"]:
            raise InputError("Actual original bytes or support re-decode differently from the saved proof.")
        current=outlines.trace(restored.plane,body.get("settings"))
        if canonical(current)!=canonical(body):
            raise InputError("Repeating the ordinary registered outline changes its readout.")
    return {"source":source["source_id"],"reading":source["reading_id"],"sha":sha,"label":source["label"],
            "outlines":len(body.get("contours",[])),"state":"reproduced" if replay else "received bytes"}


def compare_settings(archive,header,visited,marks):
    declared=mapping(header.get("settings"),"Face construction settings")
    if digest(canonical(declared).encode())!=header.get("settings_sha"):
        raise InputError("The retained weights and source match list are altered.")
    one=read_reference(archive,header.get("actual_face"),visited,marks)
    present=fontio.face_info(one)
    if any(present["axis"][key]!=declared["axis"][key] for key in ("tag","min","default","max")):
        raise InputError("Delivered font axis does not match its record.")
    glyphs={row["codepoint"] for row in present["glyphs"]}
    allowed={row["codepoint"] for row in declared["glyphs"]}
    if glyphs!=allowed:
        raise InputError("The received retained face contains a different set of characters.")
    return present,one


def confirm_trial(header,one,received,replay):
    entry=header.get("trial")
    if entry is None:
        return None
    report=entry.get("report")
    if digest(canonical(report).encode())!=entry.get("sha"):
        raise InputError("The proof readout no longer matches its retained digest.")
    if not replay:
        return "retained proof digest confirmed"
    if entry.get("independent"):
        if received is None:
            raise InputError("A saved independent proof needs its received font too.")
        first=report["first"]
        glyph=first["design"]["codepoint"]
        actual=fontio.compare_rasters(one,received,glyph,report["actual_weight"],first["raster_pixels_per_em"])
    else:
        shape=report["design"]
        actual=fontio.raster_proof(one,shape["codepoint"],shape["actual_weight"],report["raster_pixels_per_em"])[0]
    if canonical(actual)!=canonical(report):
        raise InputError("The independent face proof no longer replays from the delivered font.")
    return "rendered stored proof again"


def verify(raw,replay=True):
    if not raw or len(raw)>MAX_ZIP:
        raise InputError("Choose a normal LetterBench proof ZIP under 47 MiB.")
    try:
        with ZipFile(BytesIO(raw)) as box:
            visited=inventory(box)
            header=protocol_json(box.read(HEADER),"LetterBench proof manifest",5*1024*1024)
            if header.get("schema")!=SCHEMA:
                raise InputError("This ZIP does not have a supported LetterBench delivery manifest.")
            consumed={HEADER}
            present,face=compare_settings(box,header,visited,consumed)
            masters=[compare_trace(box,x,visited,consumed,replay) for x in sequence(header.get("masters"),"Original evidence masters",2,80)]
            ids={item["reading"] for item in masters}
            required={value for glyph in header["settings"]["glyphs"] for value in glyph["masters"]}
            if required!=ids:
                raise InputError("The package omits actual master scans attached to the selected glyphs.")
            incoming=header.get("received")
            receipt=read_reference(box,incoming["font"],visited,consumed) if incoming else None
            received_sha=fontio.face_info(receipt)["sha256"] if receipt else None
            status=confirm_trial(header,face,receipt,replay)
            if visited!=consumed:
                raise InputError("The ZIP contains files not named in its project manifest.")
            return {"valid":True,"replayed_sources":replay,"receipt_archived":bool(incoming),"title":header["caption"],
                    "face":present,"masters":masters,"saved_trial":status,"received_font":received_sha,
                    "archive_sha256":digest(raw)}
    except (BadZipFile,IndexError,KeyError,RuntimeError,TypeError) as exc:
        raise InputError("The evidence package could not be reconstructed.") from exc


def match_csv(saved):
    columns=("glyph","light_contour","heavy_contour","role","points","max_shift_uem","light_reading","heavy_reading")
    return csv_table(columns,[(glyph["name"],row["light"],row["heavy"],row["role"],row["points"],row["max_shift"],*glyph["masters"])
                             for glyph in saved["doc"]["glyphs"] for row in glyph["matches"]])
