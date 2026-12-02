"""Review then atomically retain a declared multi-master image intake bundle."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from uuid import uuid4
from zipfile import BadZipFile,ZipFile

from . import outlines
from .imaging import MAX_FILE,read_scan
from .store import Conflict,SPACE_LIMIT
from .template import canonical,digest,glyph_name,protocol_json
from .values import InputError,boolean,mapping,member,now_iso,sequence,text_value


ZIP_LIMIT=33*1024*1024
EXPANDED=55*1024*1024
IMAGES=12
PIXELS=22_000_000
HEADER="masters.json"
TAG="letterbench.original-intake.v1"


def valid_name(raw,name):
    text=text_value(raw,name,148)
    path=PurePosixPath(text)
    if text==HEADER or text!=str(path) or path.is_absolute() or ".." in path.parts or len(path.parts)>3 or "\\" in text:
        raise InputError("Name originals and support files with relative file paths in the intake ZIP.")
    return text


@dataclass(frozen=True)
class Declaration:
    name:str
    glyph:str
    role:str
    file:str
    support:str|None
    settings:dict|None

    @classmethod
    def load(cls,raw):
        entry=mapping(raw,"Declared source master")
        glyph=glyph_name(entry.get("glyph"))
        title=text_value(entry.get("title"),"Original scan label",90)
        role=member(entry.get("role"),{"light","heavy","witness"},"Printed role")
        file=valid_name(entry.get("file"),"Original image member")
        support=valid_name(entry["support"],"Support file member") if entry.get("support") is not None else None
        if file==support:
            raise InputError("The original print and its independent mask must not be the same file.")
        if not boolean(entry.get("synthetic",False),"Program-generated original declaration"):
            raise InputError("Intake uses only program-generated learning originals.")
        settings=entry["trace"] if entry.get("trace") is not None else None
        if settings is not None:
            mapping(settings,"Trace settings")
        return cls(title,glyph,role,file,support,settings)

    def files(self):
        return {self.file,self.support}-{None}


def room_members(archive):
    entries=archive.infolist()
    names=[row.filename for row in entries]
    if len(entries)>IMAGES*2+1 or HEADER not in names or len(set(names))!=len(names):
        raise InputError("The intake archive has too many files, duplicate names or no declaration.")
    if sum(item.file_size for item in entries)>EXPANDED:
        raise InputError("The expanded intake files exceed 55 MiB.")
    for entry in entries:
        if entry.is_dir() or entry.flag_bits&1:
            raise InputError("Only unencrypted files can be delivered in a master-intake archive.")
        if entry.filename==HEADER and entry.file_size>200_000:
            raise InputError("Use a small master intake declaration.")
        if entry.filename!=HEADER:
            valid_name(entry.filename,"Declared file")
            if entry.file_size>MAX_FILE:
                raise InputError("A file in the bundle exceeds ordinary source intake.")
    return set(names)


def actual_rows(archive,declaration):
    total=0
    known=set()
    rows=[]
    for item in declaration:
        data=archive.read(item.file)
        support=archive.read(item.support) if item.support else None
        sha=digest(data)
        if (item.glyph,item.role,sha) in known:
            raise InputError("The exact same original was submitted twice for this glyph and printed role.")
        known.add((item.glyph,item.role,sha))
        native=read_scan(data,support)
        total+=native.plane.support.size
        if total>PIXELS:
            raise InputError("Together the decoded learning originals exceed 22 million pixels.")
        report=outlines.trace(native.plane,item.settings) if item.settings else None
        rows.append((item,native,report))
    return rows


def parse(raw,project):
    if not raw or len(raw)>ZIP_LIMIT:
        raise InputError("Choose a normal source intake under 33 MiB.")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            names=room_members(archive)
            document=protocol_json(archive.read(HEADER),"Master intake declaration",200_000)
            if document.get("schema")!=TAG or document.get("project")!=project:
                raise InputError("The declaration belongs to a different local type project.")
            entries=[Declaration.load(item) for item in sequence(document.get("originals"),"Original master plates",1,IMAGES)]
            supplied=set()
            for item in entries:
                if item.files()&supplied:
                    raise InputError("Use each actual uploaded image or mask in one original role.")
                supplied.update(item.files())
            if supplied!=names-{HEADER}:
                raise InputError("The declaration and actual archive files do not agree.")
            return actual_rows(archive,entries)
    except (BadZipFile,KeyError,RuntimeError,UnicodeError,TypeError) as exc:
        raise InputError("The actual multi-plate source intake could not be read.") from exc


def eligibility(conn,project,originals):
    retained=conn.execute("SELECT id,glyph,kind,original FROM original WHERE project=?",(project,)).fetchall()
    by_image={(have["glyph"],have["kind"],have["original"]):have["id"] for have in retained}
    unavailable=[]
    for entry,scan,read in originals:
        key=(entry.glyph,entry.role,digest(scan.source))
        if key in by_image:
            unavailable.append({"source":entry.file,"local":by_image[key]})
    return {"already_in_project":unavailable,"can_fit_all":len(retained)+len(originals)<=SPACE_LIMIT,
            "would_contain":len(retained)+len(originals)}


def preview(store,project,raw):
    store.case(project)
    materials=parse(raw,project)
    with store.session() as conn:
        inventory=eligibility(conn,project,materials)
    members=[]
    for slot,scan,read in materials:
        members.append({"title":slot.name,"submitted":slot.file,"glyph":slot.glyph,"role":slot.role,
                        "metadata":scan.metadata(),"read":read is not None,
                        "reported_outlines":len(read["contours"]) if read else None})
    return {"bundle_sha256":digest(raw),"inventory":inventory,"originals":members,
            "ready":inventory["can_fit_all"] and not inventory["already_in_project"]}


def save(store,project,raw,hash_code):
    if hash_code!=digest(raw):
        raise Conflict("Commit exactly the archive that was reviewed.")
    materials=parse(raw,project)
    result=[]
    with store.session(True) as conn:
        store.project_row(conn,project)
        checks=eligibility(conn,project,materials)
        if not checks["can_fit_all"] or checks["already_in_project"]:
            raise Conflict("The selected originals now exceed capacity or duplicate an actual retained plate.")
        for row,scan,read in materials:
            key=uuid4().hex
            stamp=now_iso()
            file_refs=[store.stash(data) for data in (scan.source,scan.native,scan.coverage,scan.input_mask)]
            conn.execute("INSERT INTO original VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (key,project,row.glyph,row.name,PurePosixPath(row.file).name,row.role,
                          canonical(scan.metadata()),*file_refs,stamp))
            record=None
            if read is not None:
                rendered=canonical(read)
                record=uuid4().hex
                conn.execute("INSERT INTO trace VALUES (?,?,?,?,?,?)",
                             (record,key,1,rendered,digest(rendered.encode()),stamp))
            result.append({"source":key,"glyph":row.glyph,"name":row.name,"reading":record})
    return {"bundle_sha256":hash_code,"retained":result}


def example(project):
    return {"schema":TAG,"project":project,"originals":[
        {"glyph":"practice","title":"Distinct practice light original","role":"light",
         "file":"paper/light.png","support":None,"trace":None,"synthetic":True}]}
