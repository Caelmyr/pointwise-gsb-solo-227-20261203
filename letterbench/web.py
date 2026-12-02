"""Local LetterBench browser application and stable ordinary source workflow."""

from io import BytesIO
import json
import os
from pathlib import Path

from flask import Flask,Response,jsonify,request,send_file

from . import bulk,calibration,demo,editions,exchange,family_report,fontio,markpage,mastersheet,optics,outlines,perimeter,proof_queue,proofs,receipt_page,restore,rulersheet,specimen,strip,svgproof
from .imaging import MAX_FILE,frame_preview,patch_diagnostic,png
from .store import Conflict,Missing,Workbench
from .template import canonical
from .values import InputError,mapping,member


ROOT=Path(__file__).resolve().parents[1]
PROJECT="/api/letters/<project>"
SOURCE=PROJECT+"/originals/<source>"
READING=PROJECT+"/readings/<key>"
FACE=PROJECT+"/faces/<key>"
RECEIPT=PROJECT+"/received/<key>"
TRIAL=PROJECT+"/proofs/<key>"


def body():
    return mapping(request.get_json(silent=True),"JSON request")


def incoming(field,maximum,optional=False):
    uploaded=request.files.get(field)
    if uploaded is None or not uploaded.filename:
        if optional:
            return None,None
        raise InputError(f"Choose a {field.replace('_',' ')} file.")
    content=uploaded.stream.read(maximum+1)
    if not 1<=len(content)<=maximum:
        raise InputError("Choose a nonempty file within its normal byte limit.")
    return Path(uploaded.filename).name,content


def send(raw,mime,name=None):
    if name is not None:
        return send_file(BytesIO(raw),mimetype=mime,download_name=name,as_attachment=True,max_age=0)
    return Response(raw,mimetype=mime)


def selected(store,project,face,receipt):
    issued=store.face(project,face)
    if receipt is None:
        return issued,None
    returned=store.receipt(project,receipt)
    if returned["retained"]!=face:
        raise InputError("Choose a face received for this exact saved family.")
    return issued,returned


def create_app(path=None):
    app=Flask(__name__,static_folder=str(ROOT/"static"),static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"]=exchange.MAX_ZIP+1024*1024
    storage=Workbench(path or os.environ.get("LETTERBENCH_DATA",str(ROOT/".data")))
    app.config["LETTERBENCH_STORE"]=storage
    with storage.session(True) as conn:
        markpage.install(conn)
        specimen.install(conn)
        proof_queue.install(conn)
        strip.install(conn)

    @app.errorhandler(InputError)
    def error(exc):
        return jsonify(error=str(exc)),404 if isinstance(exc,Missing) else 409 if isinstance(exc,Conflict) else 400

    @app.errorhandler(413)
    def larger(_):
        return jsonify(error="The upload is larger than this local workbench supports."),413

    @app.after_request
    def allow_local(response):
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="same-origin"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"]="no-store"
        return response

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/healthz")
    def healthy():
        with storage.session() as conn:
            conn.execute("SELECT 1").fetchone()
        return {"service":"letterbench","state":"ok"}

    @app.get("/api/projects")
    def rooms():
        return storage.catalogue()

    @app.post("/api/projects")
    def create():
        doc=body()
        return storage.create_project(doc.get("title"),doc.get("synthetic",False)),201

    @app.post("/api/demo")
    def teaching_sample():
        return demo.seed(storage),201

    @app.get("/api/originals/example")
    def normal_sample():
        return demo.start_settings()

    @app.get(PROJECT)
    def case(project):
        return storage.case(project)

    @app.post(PROJECT+"/originals")
    def add_source(project):
        key,raw=incoming("original",MAX_FILE)
        _,mask=incoming("support",MAX_FILE,optional=True)
        if request.form.get("synthetic")!="true":
            raise InputError("Declare this original a program-generated type specimen.")
        return storage.add_scan(project,request.form.get("glyph"),request.form.get("title"),
                                request.form.get("role"),key,raw,mask),201

    @app.get(PROJECT+"/batch-example")
    def batch_example(project):
        storage.case(project)
        return bulk.example(project)

    @app.post(PROJECT+"/batch-preview")
    def batch_preview(project):
        name,raw=incoming("bundle",bulk.ZIP_LIMIT)
        return bulk.preview(storage,project,raw)

    @app.post(PROJECT+"/batch-commit")
    def batch_commit(project):
        _,raw=incoming("bundle",bulk.ZIP_LIMIT)
        return bulk.save(storage,project,raw,request.form.get("sha256")),201

    @app.get(SOURCE)
    def inspect_original(project,source):
        return storage.source_registration(project,source)

    @app.get(SOURCE+"/image/<mode>")
    def actual_original(project,source,mode):
        info=storage.source(project,source)
        if mode=="observed":
            return send(frame_preview(storage.plane(info),True),"image/png")
        slot=member(mode,{"original","native","coverage","input_mask"},"Original image type")
        raw=storage.blob(info[slot])
        if raw is None:
            raise Missing("No separately imported acquisition mask was supplied.")
        mime=info["details"]["mime"] if slot=="original" else "image/png"
        return send(raw,mime,info["filename"] if slot=="original" else None)

    @app.get(SOURCE+"/point")
    def native_point(project,source):
        return storage.plane(storage.source(project,source)).point([request.args.get("x"),request.args.get("y")])

    @app.post(SOURCE+"/patch")
    def patch(project,source):
        return patch_diagnostic(storage.plane(storage.source(project,source)),body().get("crop"))

    @app.post(SOURCE+"/register")
    def register_source(project,source):
        raw=body()
        plate=storage.plane(storage.source(project,source))
        return send(png(optics.flatten(plate,raw)),"image/png") if raw.get("view")=="png" else optics.independent_anchor(plate,raw)

    @app.post(SOURCE+"/ruler-calibration")
    def calibrate_original(project,source):
        args=body()
        plate=storage.plane(storage.source(project,source))
        report=calibration.actual_calibration(plate,args)
        if args.get("format")=="csv":
            return send(calibration.matrix_csv(report),"text/csv","native-ruler-fit.csv")
        if args.get("format")=="png":
            return send(calibration.field_image(plate,report),"image/png","actual-ruler-check.png")
        return report

    @app.post(SOURCE+"/crop")
    def proof_crop(project,source):
        raw=body()
        original=storage.source(project,source)
        reading=storage.evidence(project,raw.get("reading")) if raw.get("reading") else None
        if reading and reading["original"]["id"]!=source:
            raise InputError("Choose a reading from this exact original.")
        plate=storage.plane(original)
        if raw.get("format")=="png":
            panel,report=proofs.original_crop_image(plate,original,raw,reading)
            return send(proofs.as_png(panel),"image/png")
        return proofs.field_result(plate,raw,reading)

    @app.post(SOURCE+"/readings")
    def trace_original(project,source):
        return storage.actual_read(project,source,body()),201

    @app.get(READING)
    def reading(project,key):
        return storage.evidence(project,key)

    @app.get(READING+"/geometry")
    def raw_geometry(project,key):
        return perimeter.full_review(storage.evidence(project,key))

    @app.post(READING+"/stations")
    def path_stations(project,key):
        request_body=body()
        review=storage.evidence(project,key)
        plate=storage.plane(review["original"])
        recorded=perimeter.station_report(plate,review,request_body)
        if request_body.get("format")=="csv":
            return send(perimeter.native_station_csv(recorded),"text/csv","outline-native-stations.csv")
        if request_body.get("format")=="png":
            data=perimeter.visible_overview(plate,recorded)
            return send(data,"image/png","outline-station-map.png")
        return recorded

    @app.get(READING+"/mask-audit")
    def original_mask_audit(project,key):
        item=storage.evidence(project,key)
        result=mastersheet.edge_overlay(storage.plane(item["original"]),item["body"]["settings"])
        art=result.pop("png")
        return send(art,"image/png","original-ink-mask.png") if request.args.get("format")=="png" else result

    @app.post(PROJECT+"/contact-proof")
    def contact_proof(project):
        options=body()
        report,images=mastersheet.contact_pages(storage,project,options)
        kind=member(options.get("format","json"),{"json","pdf","csv"},"Contact proof format")
        if kind=="pdf":
            return send(proofs.image_pdf(images,report["title"]),"application/pdf","original-masters-contact.pdf")
        if kind=="csv":
            return send(mastersheet.contact_csv(report),"text/csv","original-masters-contact.csv")
        return report

    @app.get(SOURCE+"/landmarks")
    def list_markers(project,source):
        return markpage.original_cards(storage,project,source)

    @app.post(SOURCE+"/landmarks")
    def retain_markers(project,source):
        return markpage.retain_marks(storage,project,source,body()),201

    @app.get(PROJECT+"/landmarks/<key>")
    def read_markers(project,key):
        found=markpage.open_marks(storage,project,key)
        shown=request.args.get("format","json")
        if shown=="csv":
            return send(markpage.mark_csv(found),"text/csv","printed-anchor-points.csv")
        if shown=="png":
            plate=storage.plane(storage.source(project,found["original"]))
            return send(markpage.overview_image(plate,found),"image/png","printed-anchor-points.png")
        return found

    @app.post(PROJECT+"/compare-landmarks")
    def compare_native_markers(project):
        args=body()
        first=markpage.open_marks(storage,project,args.get("first"))
        last=markpage.open_marks(storage,project,args.get("second"))
        return markpage.cross_compare(first,last,args)

    @app.get(READING+"/<kind>")
    def original_evidence(project,key,kind):
        data=storage.evidence(project,key)
        image=storage.plane(data["original"])
        report=data["body"]
        if kind=="outline.png":
            return send(outlines.outline_overlay(image,report),"image/png")
        if kind=="ink.png":
            return send(outlines.isolate(image,report["settings"]),"image/png")
        if kind=="coordinates.csv":
            return send(outlines.contour_rows(report),"text/csv","outline-coordinates.csv")
        raise Missing("Choose the original trace overlay, ink plane or point table.")

    @app.post(PROJECT+"/compare-originals")
    def compare_originals(project):
        raw=body()
        a,b=[storage.evidence(project,raw.get(role)) for role in ("first","second")]
        result=proofs.delta_readings(a,b)
        if raw.get("format")=="csv":
            return send(proofs.delta_csv(result),"text/csv","original-comparison.csv")
        return result

    @app.get("/api/diagnostics")
    def diagnostics():
        return {"tools":optics.specification()}

    @app.post(SOURCE+"/diagnostics")
    def measure_optics(project,source):
        raw=body()
        result,images=optics.run(storage,project,source,raw)
        return send(optics.diagnostic_image(images),"image/png") if raw.get("format")=="png" else result

    @app.post(PROJECT+"/face-draft")
    def draft_font(project):
        doc,raw=storage.compiled_variant(project,body())
        return {"metadata":doc,"face":fontio.face_info(raw)}

    @app.post(PROJECT+"/faces")
    def retain_font(project):
        return storage.keep_face(project,body()),201

    @app.get(FACE)
    def retained_font(project,key):
        return storage.face(project,key)

    @app.get(FACE+"/file.ttf")
    def download_font(project,key):
        saved=storage.face(project,key)
        return send(storage.blob(saved["font"]),"font/ttf","original-typeface.ttf")

    @app.get(FACE+"/face-info")
    def actual_font_info(project,key):
        file=storage.blob(storage.face(project,key)["font"])
        return fontio.face_info(file)

    @app.get(FACE+"/coverage")
    def actual_face_coverage(project,key):
        raw=storage.blob(storage.face(project,key)["font"])
        result=family_report.variable_coverage(raw)
        if request.args.get("format")=="csv":
            return send(family_report.table_csv(result),"text/csv","font-coverage.csv")
        return result

    @app.post(FACE+"/master-ruler")
    def actual_original_rulers(project,key):
        args=body()
        report,pages=rulersheet.suggested_page(storage,project,key,args)
        if args.get("format")=="drift":
            return rulersheet.registration_drift(report)
        if args.get("format")=="drift-csv":
            drift=rulersheet.registration_drift(report)
            return send(rulersheet.drift_csv(drift),"text/csv","master-bearing-drift.csv")
        if args.get("format")=="csv":
            return send(rulersheet.measure_csv(report),"text/csv","master-scale-bearing.csv")
        if args.get("format")=="pdf":
            return send(proofs.image_pdf(pages,"Original master ruler record"),"application/pdf","original-master-rulers.pdf")
        if args.get("format")=="png":
            if len(pages)!=1:
                raise InputError("Select one encoded glyph for the individual PNG report.")
            return send(proofs.as_png(pages[0]),"image/png","original-master-rulers.png")
        return report

    @app.post(FACE+"/sample-metrics")
    def font_sample_metrics(project,key):
        info=body()
        one,two=selected(storage,project,key,info.get("receipt"))
        result=family_report.actual_metrics(storage.blob((two or one)["font"]),info)
        if info.get("format")=="csv":
            return send(family_report.metrics_csv(result),"text/csv","sampled-glyph-metrics.csv")
        if info.get("format") in ("width","height","advance"):
            measure={"width":"w","height":"h","advance":"advance"}[info["format"]]
            return send(family_report.trend_map(result,measure),"image/png","sampled-metric-map.png")
        return result

    @app.post(PROJECT+"/editions")
    def compare_versions(project):
        doc=body()
        answer=editions.version_comparison(storage,project,doc)
        if doc.get("format")=="csv":
            return send(editions.edition_csv(answer),"text/csv","face-edition-bindings.csv")
        if doc.get("format")=="proofs":
            return send(editions.proof_changes_csv(answer),"text/csv","face-edition-sampled-pixels.csv")
        return answer

    @app.post(FACE+"/outline-vector")
    def actual_outline_svg(project,key):
        args=body()
        original,received=selected(storage,project,key,args.get("receipt"))
        proof=storage.blob(original["font"])
        other=storage.blob(received["font"]) if received else None
        if args.get("format")=="csv":
            return send(svgproof.true_point_csv(other or proof,args),"text/csv","true-curve-points.csv")
        return send(svgproof.outline_svg(proof,args,other),"image/svg+xml","instanced-glyph.svg")

    @app.post(FACE+"/specimen")
    def preview_specimen(project,key):
        config=body()
        original,receipt=selected(storage,project,key,config.get("receipt"))
        raw=storage.blob((receipt or original)["font"])
        result,image=specimen.make(raw,config)
        if config.get("format")=="pdf":
            return send(proofs.image_pdf([image],result["title"]),"application/pdf","type-specimen.pdf")
        if config.get("format")=="csv":
            return send(specimen.rows_csv(result),"text/csv","type-specimen-layout.csv")
        return result

    @app.get(FACE+"/specimens")
    def saved_specimens(project,key):
        return specimen.saved_for(storage,project,key)

    @app.post(FACE+"/specimens")
    def save_specimen(project,key):
        return specimen.keep(storage,project,key,body()),201

    @app.get(PROJECT+"/specimens/<key>")
    def open_specimen(project,key):
        item=specimen.open_saved(storage,project,key)
        if request.args.get("format")=="png":
            return send(storage.blob(item["image"]),"image/png","specimen-proof.png")
        return item

    @app.get(FACE+"/matches.csv")
    def mapping_table(project,key):
        return send(exchange.match_csv(storage.face(project,key)),"text/csv","master-contour-matches.csv")

    @app.post(FACE+"/glyph")
    def actual_glyph(project,key):
        raw=body()
        first,returned=selected(storage,project,key,raw.get("receipt"))
        target=returned or first
        binary=storage.blob(target["font"])
        return fontio.glyph_at(binary,raw.get("codepoint"),raw.get("weight"))

    @app.post(FACE+"/proof")
    def proof_face(project,key):
        raw=body()
        one,two=selected(storage,project,key,raw.get("receipt"))
        binary=storage.blob((two or one)["font"])
        result,image=fontio.raster_proof(binary,raw.get("codepoint"),raw.get("weight"),raw.get("pixels",150))
        return send(proofs.as_png(image),"image/png") if raw.get("format")=="png" else result

    @app.post(FACE+"/proof-point")
    def face_pixel(project,key):
        raw=body()
        one,two=selected(storage,project,key,raw.get("receipt"))
        return proofs.sampled_pixels(storage.blob((two or one)["font"]),raw)

    @app.post(FACE+"/proof-sheet")
    def proof_card(project,key):
        raw=body()
        one,two=selected(storage,project,key,raw.get("receipt"))
        result,panel=proofs.sampled_sheet(storage.blob((two or one)["font"]),raw)
        value=member(raw.get("format","json"),{"json","csv","png","pdf"},"Proof sheet format")
        if value=="csv":
            return send(proofs.proof_csv(result),"text/csv","sampled-proof.csv")
        if value=="png":
            return send(proofs.as_png(panel),"image/png","sampled-proof.png")
        if value=="pdf":
            return send(proofs.image_pdf([panel],result["title"]),"application/pdf","sampled-proof.pdf")
        return result

    @app.get(FACE+"/returned")
    def received_fonts(project,key):
        return {"received":storage.receipts(project,key)}

    @app.post(FACE+"/returned")
    def register_new_font(project,key):
        label,raw=incoming("font",fontio.MAX_FONT)
        return storage.receive(project,key,request.form.get("title"),label,raw,request.form.get("note")),201

    @app.get(RECEIPT)
    def received_font(project,key):
        return storage.receipt(project,key)

    @app.get(RECEIPT+"/file.ttf")
    def real_received_download(project,key):
        capture=storage.receipt(project,key)
        return send(storage.blob(capture["font"]),"font/ttf",capture["filename"])

    @app.post(FACE+"/compare")
    def compare_receipt(project,key):
        raw=body()
        one,two=selected(storage,project,key,raw.get("receipt"))
        if two is None:
            raise InputError("Select an independent received typeface.")
        originals=[storage.blob(item["font"]) for item in (one,two)]
        if raw.get("format") in ("overlay","overlay-json"):
            result,picture=proofs.overlay_samples(*originals,raw)
            return send(png(picture),"image/png") if raw["format"]=="overlay" else result
        return fontio.compare_rasters(*originals,raw.get("codepoint"),raw.get("weight"),raw.get("pixels",150))

    @app.post(FACE+"/return-proof")
    def paired_receipt_page(project,key):
        args=body()
        source,returned=selected(storage,project,key,args.get("receipt"))
        if returned is None:
            raise InputError("Choose a genuine independently received font.")
        first=storage.blob(source["font"])
        actual=storage.blob(returned["font"])
        report,pages=receipt_page.paired_cards(first,actual,args)
        if args.get("format")=="pdf":
            return send(proofs.image_pdf(pages,report["title"]),"application/pdf","received-font-proof.pdf")
        if args.get("format")=="csv":
            return send(receipt_page.pair_csv(report),"text/csv","received-font-proof.csv")
        return report

    @app.get(FACE+"/proof-targets")
    def list_proof_targets(project,key):
        return proof_queue.list_face(storage,project,key)

    @app.post(FACE+"/proof-targets")
    def save_proof_targets(project,key):
        return proof_queue.create(storage,project,key,body()),201

    @app.get(PROJECT+"/proof-targets/<key>")
    def read_proof_targets(project,key):
        return proof_queue.load(storage,project,key)

    @app.post(PROJECT+"/proof-targets/<key>/replay")
    def replay_proof_targets(project,key):
        args=body()
        report=proof_queue.compare(storage,project,key,args.get("receipt"))
        if args.get("format")=="csv":
            return send(proof_queue.result_csv(report),"text/csv","comparison-proof-targets.csv")
        return report

    @app.get(FACE+"/proofs")
    def ordinary_proofs(project,key):
        return {"proofs":storage.trials(project,key)}

    @app.post(FACE+"/proofs")
    def keep_proof(project,key):
        stored=storage.keep_trial(project,key,body())
        return stored,201

    # --- 出片校样 / strip ruler alignment proof (two station positioning models) ---
    @app.get("/api/strip-teaching-ticket")
    def strip_teaching_ticket():
        return strip.teaching_ticket()

    STRIP_ORDERS=PROJECT+"/strip-orders"
    STRIP_ORDER=STRIP_ORDERS+"/<order>"

    @app.get(STRIP_ORDERS)
    def strip_order_list(project):
        return strip.list_orders(storage,project)

    @app.post(STRIP_ORDERS)
    def strip_order_create(project):
        doc=body()
        if not doc.get("face"):
            raise InputError("Choose a saved face to bind this strip proof order.")
        return strip.create_order(storage,project,doc["face"],doc),201

    @app.get(STRIP_ORDER)
    def strip_order_open(project,order):
        return strip.open_order(storage,project,order)

    @app.get(STRIP_ORDER+"/latest")
    def strip_order_latest(project,order):
        return strip.open_check(storage,project,order)

    @app.get(STRIP_ORDER+"/checks/<check>")
    def strip_order_check_open(project,order,check):
        return strip.open_check(storage,project,order,check)

    @app.post(STRIP_ORDER+"/check")
    def strip_order_check(project,order):
        return strip.run_check(storage,project,order,body())

    @app.post(STRIP_ORDER+"/check-upload")
    def strip_order_upload_check(project,order):
        label,raw=incoming("font",fontio.MAX_FONT)
        return strip.run_upload_check(storage,project,order,label,raw,request.form.get("note","")),201

    @app.post(STRIP_ORDER+"/finalize")
    def strip_order_finalize(project,order):
        return strip.finalize_release(storage,project,order,body()),201

    @app.get(STRIP_ORDER+"/release.ttf")
    def strip_order_release(project,order):
        raw,sha=strip.release_file(storage,project,order)
        return send(raw,"font/ttf","letterbench-strip-release.ttf")

    @app.get(STRIP_ORDER+"/proof.png")
    def strip_order_png(project,order):
        found,raw=strip.latest_report(storage,project,order,request.args.get("check") or None)
        return send(strip.proof_image(found["order"]["ticket"],found["report"],raw),"image/png")

    @app.get(STRIP_ORDER+"/report.csv")
    def strip_order_csv(project,order):
        found,_=strip.latest_report(storage,project,order,request.args.get("check") or None)
        return send(strip.check_csv(found["report"]),"text/csv","strip-station-readback.csv")

    @app.post(PROJECT+"/strip-measure")
    def strip_measure_swap(project):
        """Ad-hoc swap of a same-kind real TTF and/or ruler ticket, without retaining an order."""
        label,raw=incoming("font",fontio.MAX_FONT)
        ticket_text=request.form.get("ticket")
        ticket=strip.normalize_ticket(json.loads(ticket_text)) if ticket_text else strip.teaching_ticket()
        return strip.measure(raw,ticket,font_label=label)

    @app.get(TRIAL)
    def reopen_proof(project,key):
        return storage.recheck(project,key)

    @app.get(FACE+"/delivery.zip")
    def package(project,key):
        return send(exchange.archive_zip(storage,project,key,{"receipt":request.args.get("receipt"),"trial":request.args.get("proof")}),
                    "application/zip","letterbench-originals.zip")

    @app.post("/api/exchange/replay")
    def archive_receipt():
        _,file=incoming("packet",exchange.MAX_ZIP)
        option=member(request.form.get("mode","replay"),{"replay","receipt"},"Exchange check")
        return exchange.verify(file,option=="replay")

    @app.post("/api/exchange/restore")
    def restore_packet():
        _,file=incoming("packet",exchange.MAX_ZIP)
        return restore.local_restore(storage,file,request.form.get("title")),201

    return app


def main():
    create_app().run(host="0.0.0.0",port=int(os.environ.get("LETTERBENCH_INTERNAL_PORT","8080")),threaded=True)


if __name__=="__main__":
    main()
