"""Durable source scans, audited outline readings, retained font files and incoming face receipts."""

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import uuid4

from . import fontio,outlines
from .imaging import restore_plane,read_scan
from .template import canonical,digest,glyph_name
from .values import InputError,boolean,integer,mapping,now_iso,record_id,text_value


SPACE_LIMIT=140
MAX_REVISIONS=35
DB_SCHEMA="""
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS project(
 id TEXT PRIMARY KEY, title TEXT NOT NULL, synthetic INTEGER NOT NULL, stamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS original(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), glyph TEXT NOT NULL,
 label TEXT NOT NULL, filename TEXT NOT NULL, kind TEXT NOT NULL, details TEXT NOT NULL,
 original TEXT NOT NULL, native TEXT NOT NULL, coverage TEXT NOT NULL, input_mask TEXT, stamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trace(
 id TEXT PRIMARY KEY, original TEXT NOT NULL REFERENCES original(id),
 revision INTEGER NOT NULL, body TEXT NOT NULL, sha TEXT NOT NULL, stamp TEXT NOT NULL,
 UNIQUE(original,revision)
);
CREATE TABLE IF NOT EXISTS retained(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), title TEXT NOT NULL,
 doc TEXT NOT NULL, doc_sha TEXT NOT NULL, font TEXT NOT NULL, stamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS received(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), retained TEXT NOT NULL REFERENCES retained(id),
 title TEXT NOT NULL, filename TEXT NOT NULL, font TEXT NOT NULL, info TEXT NOT NULL, author_note TEXT NOT NULL,
 stamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trial(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES project(id), retained TEXT NOT NULL REFERENCES retained(id),
 receipt TEXT REFERENCES received(id), title TEXT NOT NULL,
 doc TEXT NOT NULL, doc_sha TEXT NOT NULL, stamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS source_case ON original(project,stamp);
CREATE INDEX IF NOT EXISTS retained_case ON retained(project,stamp);
CREATE INDEX IF NOT EXISTS received_case ON received(project,retained,stamp);
"""


class Missing(InputError):
    pass


class Conflict(InputError):
    pass


def converted(row,*objects):
    data=dict(row)
    for key in objects:
        data[key]=json.loads(data[key])
    return data


def note_text(value):
    return text_value(value or "","Private receipt note",250,required=False)


class Workbench:
    def __init__(self,path):
        self.path=Path(path)
        self.blobs=self.path/"source"
        self.blobs.mkdir(parents=True,exist_ok=True)
        self.database=self.path/"letter.sqlite3"
        with self.session() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(DB_SCHEMA)

    @contextmanager
    def session(self,write=False):
        with sqlite3.connect(self.database,timeout=24) as conn:
            conn.row_factory=sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            if write:
                conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            finally:
                if conn.in_transaction and not write:
                    conn.rollback()

    def stash(self,raw):
        if raw is None:
            return None
        key=digest(raw)
        target=self.blobs/key
        if not target.is_file():
            with NamedTemporaryFile(dir=self.blobs,delete=False) as tmp:
                local=Path(tmp.name)
                tmp.write(raw)
            try:
                local.replace(target)
            finally:
                local.unlink(missing_ok=True)
        return key

    def blob(self,key):
        if key is None:
            return None
        if len(key)!=64 or any(value not in "0123456789abcdef" for value in key):
            raise InputError("The archived file name is invalid.")
        try:
            raw=(self.blobs/key).read_bytes()
        except FileNotFoundError as exc:
            raise Missing("A retained source file is absent.") from exc
        if digest(raw)!=key:
            raise Conflict("A retained source file has altered bytes.")
        return raw

    def project_row(self,conn,project):
        key=record_id(project,"project")
        row=conn.execute("SELECT * FROM project WHERE id=?",(key,)).fetchone()
        if row is None:
            raise Missing("Choose a local letterform project.")
        return dict(row)

    def create_project(self,title,synthetic):
        if not boolean(synthetic,"Program-generated teaching sample"):
            raise InputError("This local bench is for program-made typography originals.")
        key=uuid4().hex
        cleaned=text_value(title,"Letterform project title",90)
        with self.session(True) as conn:
            conn.execute("INSERT INTO project VALUES (?,?,?,?)",(key,cleaned,1,now_iso()))
            return self.project_row(conn,key)

    def catalogue(self):
        with self.session() as conn:
            rows=conn.execute("""SELECT p.*,count(o.id) AS originals FROM project p
                LEFT JOIN original o ON p.id=o.project GROUP BY p.id ORDER BY p.stamp DESC,p.id DESC""")
            return {"projects":[dict(row) for row in rows]}

    def case(self,project):
        with self.session() as conn:
            row=self.project_row(conn,project)
            metas=conn.execute("""SELECT o.*,count(t.id) AS readings,max(t.revision) AS latest
              FROM original o LEFT JOIN trace t ON t.original=o.id WHERE o.project=?
              GROUP BY o.id ORDER BY o.glyph,o.kind,o.stamp,o.id""",(project,))
            row["originals"]=[converted(item,"details") for item in metas]
            row["faces"]=[{"id":item["id"],"title":item["title"],"font":item["font"],"stamp":item["stamp"]}
                          for item in conn.execute("SELECT id,title,font,stamp FROM retained WHERE project=? ORDER BY stamp DESC,id DESC",(project,))]
            return row

    def original_row(self,conn,project,key):
        record_id(project,"project")
        record_id(key,"original scan")
        row=conn.execute("SELECT * FROM original WHERE project=? AND id=?",(project,key)).fetchone()
        if row is None:
            raise Missing("Select an original in the current font project.")
        return converted(row,"details")

    def source(self,project,key):
        with self.session() as conn:
            return self.original_row(conn,project,key)

    def add_scan(self,project,glyph,title,role,name,raw,mask):
        glyph=glyph_name(glyph)
        label=text_value(title,"Original paper label",90)
        filename=text_value(Path(name).name,"Original filename",140)
        if role not in {"light","heavy","witness"}:
            raise InputError("Record the original as light, heavy or independent witness.")
        scan=read_scan(raw,mask)
        ids=[self.stash(data) for data in (scan.source,scan.native,scan.coverage,scan.input_mask)]
        key=uuid4().hex
        with self.session(True) as conn:
            self.project_row(conn,project)
            count=conn.execute("SELECT count(*) FROM original WHERE project=?",(project,)).fetchone()[0]
            if count>=SPACE_LIMIT:
                raise InputError("Create another local project for more source scans.")
            conn.execute("INSERT INTO original VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (key,project,glyph,label,filename,role,canonical(scan.metadata()),*ids,now_iso()))
            return self.original_row(conn,project,key)

    def plane(self,source):
        return restore_plane(self.blob(source["native"]),self.blob(source["coverage"]))

    def source_registration(self,project,key):
        with self.session() as conn:
            source=self.original_row(conn,project,key)
            saved=conn.execute("SELECT id,revision,sha,stamp FROM trace WHERE original=? ORDER BY revision DESC",(key,))
            return {"source":source,"readings":[dict(row) for row in saved]}

    def trace_row(self,conn,project,key):
        record_id(key,"retained reading")
        item=conn.execute("""SELECT t.* FROM trace t JOIN original o ON t.original=o.id
                             WHERE o.project=? AND t.id=?""",(project,key)).fetchone()
        if item is None:
            raise Missing("Choose a retained ink reading from this project.")
        row=converted(item,"body")
        if digest(canonical(row["body"]).encode())!=row["sha"]:
            raise Conflict("The saved source reading metadata has changed.")
        row["original"]=self.original_row(conn,project,row["original"])
        row["glyph"]=row["original"]["glyph"]
        return row

    def evidence(self,project,key):
        with self.session() as conn:
            return self.trace_row(conn,project,key)

    def actual_read(self,project,capture,doc):
        options=mapping(doc,"Paper scan outline reading")
        source=self.source(project,capture)
        report=outlines.trace(self.plane(source),options.get("settings"))
        key=uuid4().hex
        old=integer(options.get("previous",0),"Prior source reading revision",0,MAX_REVISIONS)
        rendered=canonical(report)
        with self.session(True) as conn:
            latest=conn.execute("SELECT coalesce(max(revision),0) FROM trace WHERE original=?",(capture,)).fetchone()[0]
            if latest!=old:
                raise Conflict("This original was edited since its reading was opened.")
            if latest==MAX_REVISIONS:
                raise InputError("This original has reached its saved reading limit.")
            conn.execute("INSERT INTO trace VALUES (?,?,?,?,?,?)",(key,capture,latest+1,rendered,digest(rendered.encode()),now_iso()))
            return self.trace_row(conn,project,key)

    def compiled_variant(self,project,doc):
        def sources(first,last):
            return self.evidence(project,first),self.evidence(project,last)
        return fontio.compile_face(doc,sources)

    def face_row(self,conn,project,key):
        record_id(key,"retained typeface")
        row=conn.execute("SELECT * FROM retained WHERE project=? AND id=?",(project,key)).fetchone()
        if row is None:
            raise Missing("Choose a retained family from this project.")
        saved=converted(row,"doc")
        if digest(canonical(saved["doc"]).encode())!=saved["doc_sha"]:
            raise Conflict("Retained font settings have changed.")
        return saved

    def face(self,project,key):
        with self.session() as conn:
            return self.face_row(conn,project,key)

    def keep_face(self,project,doc):
        self.case(project)
        title=text_value(doc.get("title"),"Retained face title",90)
        coverage,raw=self.compiled_variant(project,doc)
        full=canonical(coverage)
        font=self.stash(raw)
        key=uuid4().hex
        with self.session(True) as conn:
            conn.execute("INSERT INTO retained VALUES (?,?,?,?,?,?,?)",
                         (key,project,title,full,digest(full.encode()),font,now_iso()))
            return self.face_row(conn,project,key)

    def receipt_row(self,conn,project,issue):
        key=record_id(issue,"received face")
        row=conn.execute("SELECT * FROM received WHERE project=? AND id=?",(project,key)).fetchone()
        if row is None:
            raise Missing("Choose a retained independent received font.")
        return converted(row,"info")

    def receipt(self,project,key):
        with self.session() as conn:
            return self.receipt_row(conn,project,key)

    def receipts(self,project,saved):
        with self.session() as conn:
            self.face_row(conn,project,saved)
            return [converted(row,"info") for row in conn.execute(
                "SELECT * FROM received WHERE project=? AND retained=? ORDER BY stamp DESC,id DESC",(project,saved))]

    def receive(self,project,face,title,filename,raw,note):
        title=text_value(title,"Incoming font label",90)
        filename=text_value(Path(filename).name,"Incoming filename",140)
        info=fontio.face_info(raw)
        saved=self.face(project,face)
        font=self.stash(raw)
        if font==saved["font"]:
            raise InputError("The file is a copy of the retained font. Use an independently prepared return face.")
        key=uuid4().hex
        with self.session(True) as conn:
            conn.execute("INSERT INTO received VALUES (?,?,?,?,?,?,?,?,?)",
                (key,project,face,title,filename,font,canonical(info),note_text(note),now_iso()))
            return self.receipt_row(conn,project,key)

    def trial_row(self,conn,project,key):
        value=record_id(key,"retained proof trial")
        row=conn.execute("SELECT * FROM trial WHERE project=? AND id=?",(project,value)).fetchone()
        if row is None:
            raise Missing("Choose a saved proof trial.")
        trial=converted(row,"doc")
        if digest(canonical(trial["doc"]).encode())!=trial["doc_sha"]:
            raise Conflict("Saved proof metadata has changed.")
        return trial

    def recheck(self,project,key):
        with self.session() as conn:
            return self.trial_row(conn,project,key)

    def keep_trial(self,project,face,doc):
        current=mapping(doc,"Actual proof trial")
        first=self.face(project,face)
        returned=self.receipt(project,current.get("receipt")) if current.get("receipt") else None
        if returned and returned["retained"]!=face:
            raise InputError("Choose a return attached to this retained typeface.")
        glyph=current.get("codepoint")
        weight=current.get("weight")
        pixels=current.get("pixels",150)
        raw=self.blob(first["font"])
        if returned:
            verdict=fontio.compare_rasters(raw,self.blob(returned["font"]),glyph,weight,pixels)
        else:
            verdict=fontio.raster_proof(raw,glyph,weight,pixels)[0]
        caption=text_value(current.get("title"),"Proof trial caption",90)
        report=canonical(verdict)
        key=uuid4().hex
        with self.session(True) as conn:
            conn.execute("INSERT INTO trial VALUES (?,?,?,?,?,?,?,?)",
                         (key,project,face,returned["id"] if returned else None,caption,report,digest(report.encode()),now_iso()))
            return self.trial_row(conn,project,key)

    def trials(self,project,face):
        with self.session() as conn:
            self.face_row(conn,project,face)
            return [dict(row) for row in conn.execute(
                "SELECT id,title,doc_sha,receipt,stamp FROM trial WHERE project=? AND retained=? ORDER BY stamp DESC,id DESC",
                (project,face))]
