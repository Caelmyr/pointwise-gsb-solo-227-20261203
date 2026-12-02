# LetterBench

Register synthetic paper scans of a custom typeface, read real ink and counters from the original image, and compile a downloadable variable TrueType font. The workbench preserves the input scans, coverage masks, measurements, compiled face, and received font independently.

## Launch

```sh
./start.sh
curl -fsS http://127.0.0.1:20630/healthz
```

Open [LetterBench](http://127.0.0.1:20630/). Compose binds to the local loopback. `./start.sh stop` stops the app and retains the `letterbench227_font_archive` volume. The authored demonstration is generated from original shapes and does not use a commercial or existing user typeface.

## Ordinary use

1. Select **Open synthetic specimen family**. In **Originals**, choose **Light original frame** for a traced ink outline and its counter. The sidebar shows the retained version, original outline positions and coverage. **Original** returns to the native paper. Click a pixel to obtain its original colour or an unobserved result.
2. To use a new specimen, create a project and use **Import original** for distinct light and heavy originals. Select **Read contours** to mark the crop and ruler. The settings use `crop=[left,top,right,bottom]`, a `native_anchor` in original px, a corresponding `font_anchor` in design units, and `pixels_per_em`. RGB and minimum component limits distinguish ink from separately printed guides. **Compare masters** and the coordinate CSV show which outlines are available. **Register plate** independently checks paper geometry.
3. Open **Font proof** and choose a saved face or **Compile font**. Start with the suggestions for the two masters and give the glyph a codepoint, advance and equal vertex count. If contour order differs, the optional `order` is a list of heavy outline indices in light-outline order. **Inspect draft** displays the metadata; **Compile and retain** saves and downloads a real TTF with `fvar` and `gvar`. Move **Weight** to render that binary in the browser. **Inspect actual weight** reads the native outlines and renders a fresh specimen at that selected coordinate. **Sampled proof sheet** exports a PDF.
4. **Import returned font** attaches genuinely separate TTF bytes to the current saved face. Select the return in **Rendered file**, set a proof weight, and **Compare at this weight** or **Retain this trial**. **Reopen trial** shows the exact retained source binding. The normal comparison describes the selected sample points.
5. **Download evidence ZIP** delivers the inputs, TTF and chosen proof/return. On **Exchange**, **Replay delivery** reconstructs original readings and re-renders the retained proof. Restoring a separate project also works through the local exchange API.

## Strip output proof (出片校样, gsb_solo_227_2 teaching order)

The **Strip proof** tab turns the saved two-pattern family (frame `U+E101` = A, stairs `U+E102` = B, both 1000-unit advances at `wght=100`) into a whole-string ruler check. The teaching ruler maps 100 original units to 1000 design units (×10): the common fixed first point is original column 55 (design x 550); row 1 (original row 166, string `ABA`) ends at column 340 (target advance 2850); row 2 (original row 337, string `BAB`) ends at column 370 (target advance 3150); tolerance is ±2 design units. Measurement runs from the true first pen origin to the final actual advance; ink bounding width is reference only.

The two station models are computed from the selected binary:

- **Old station (`old_pair`)** reads only the legacy shared adjacent-pair `kern` table: the same ordered pair always gets the same adjustment, with no word/row context. `ABA` and `BAB` contain the same pair multiset (`AB`+`BA`), so their old-station totals are forced equal; the two targets differ by 300 units and the ±2 windows cannot both be met. The finalized common release therefore commits **R1 `ABA` to the old station** with symmetric `frame|stairs=-75`, `stairs|frame=-75` (old total 2850, deviation 0); **R2 `BAB` measures 2850 on the old station (deviation −300) and needs one documented strip-level compensation**, not a font change.
- **New station (`new_context`)** evaluates the font's GPOS context positioning (built-in interpreter; optional `uharfbuzz`/HarfBuzz oracle when installed). The release adds the same pair layer to GPOS plus one ChainContext rule adding +300 to the final B only in the `BAB` context: new totals are exactly **2850 (R1)** and **3150 (R2)**, both deviation 0, and the built-in engine matches HarfBuzz on all eight A/B strings.

The release TTF adds only `kern` and `GPOS`; cmap, `fvar`/`gvar`, `hmtx` advances and instanced glyf coordinates are unchanged. Each order persists its ticket, plan, and every check (`retained` / `release` / `receipt` / `upload`) with the original ruler values and both stations' real numbers; missing ruler evidence (`ruler_evidence_missing`), missing specified characters (`required_glyph_missing`) and out-of-ruler rows (`row_out_of_ruler`) are separate findings. Recycling follows the existing **Import returned font** entry: import the independently delivered TTF on Font proof (or the strip tab's import form, which uses the same `/faces/<face>/returned` route), then **Recheck returned TTF on both stations** / reopen the order's receipt readback.

Reproduce the complete order and write `deliverables/LetterBench-TeachingStrip-Release.ttf`, `strip-order-record.json`, `strip-proof-card.png`, `strip-readback.csv` and the Chinese `STRIP_PROOF_REPORT.md`:

```sh
python3 scripts/strip_order_run.py --data .data --out deliverables
```

## Normal capabilities

| Capability | Ordinary entry and output |
| --- | --- |
| Native original intake | Originals → Import original with optional grayscale coverage mask. Actual bytes and per-pixel RGB stay available. |
| Registered outline extraction | Originals → Read contours. Supported paper crop, actual ink outlines and counters, raw native witnesses. |
| Scan alignment | Originals → Register plate. Rectification or held-out residual through local source registration. |
| Native source and contrast checks | Originals → Optical tools. Tone, exposed edge, missing regions, paired scan differences or profile along the original. |
| Compare independently registered masters | Originals → Compare masters. Distinct source counts, role and vertex changes and source position differences. |
| Compile a real outline face | Font proof → Compile font. Calibrated compatible paths with manually chosen correspondence, a true variable TTF and source-to-contour CSV. |
| Proof the actual binary | Font proof → Weight and Inspect actual weight. Chromium canvas view and independent FreeType/TrueType values. |
| Print a set of weight samples | Font proof → Sampled proof sheet. Native images and metrics in chosen coordinates, optional PDF. |
| Independently receive a new binary | Font proof → Import returned font; compare actual independently read shapes for the recorded coordinate. |
| Whole-string strip ruler proof | **Strip proof · 出片校样** tab: bind a paper-ruler ticket (scale, fixed first column, per-row terminal columns and strings) to a saved face; read the **actual TTF** under the old station's single shared adjacent-pair `kern` table and the new station's current-font context GPOS positioning; solve one common release font (pair table + font-level context rules only — outlines, PUA codes and 1000-unit advances stay fixed); retain the order and every readback; reopen an Import-returned TTF on both methods. Routes: `/api/letters/<project>/strip-orders[...]`, `/api/strip-teaching-ticket`; `scripts/strip_order_run.py` reproduces the teaching order and writes `deliverables/`. |
| Retain immutable proof and reopen | Font proof → Retain this trial, Reopen trial. Trial bound to its exact compiled face and return. |
| Exchange and replay exact media | Download evidence ZIP / Exchange. Original file and coverage restoration, font integrity and real proof replay. |

Additional local evidence operations include original outline stations and shape measurements, multi-master intake preview and atomic commit, retained native landmarks, master ruler comparison, gvar coverage inventory, actual SVG outlines, specimen layout, pair proof PDFs and edition comparisons. Each uses the same ordinary original or font records; the corresponding routes are in `letterbench/web.py`.

The normal compiler handles one `wght` axis, original polygon contours and a host TrueType renderer. It verifies selected test weights. The sample reader expects one 8-bit PNG/JPEG/TIFF/WebP of at most 14 MiB and 9 million pixels, or a 6 MiB TTF for returns. File types, ZIP sizes and original crop measurements are checked by the matching handlers. The supplied original square teaching marks are deliberately simple and are not representative of arbitrary font complexity.

## Local API smoke

```sh
base=http://127.0.0.1:20630
curl -fsS -X POST "$base/api/demo" |
  python3 -c 'import json,sys; x=json.load(sys.stdin); print(x["id"],x["faces"][0]["id"])'
```

Open `GET /api/letters/<project>/faces/<face>/file.ttf` from those IDs to retrieve the real demonstration font. `POST /api/letters/<project>/faces/<face>/proof` with `{"codepoint":57601,"weight":400,"pixels":150}` samples the existing proof.
