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
5. **Math assembly plans** compose a tall delimiter from a returned math font's own MATH data. Choose the imported math return, a codepoint, plan weight, exact target height in design units and a slot limit, then **Solve and sign plan**. The planner prefers an exact prefabricated vertical variant, otherwise stacks the font's bottom-up assembly parts at integer origins, repeating only extenders, with every joint overlap between `MinConnectorOverlap` and the smaller adjacent connector length; it uses the fewest slots and then the roomiest thinnest joint, and records the tradeoff. Unreachable targets are not signed. **Check returned font** renders any retained return at the signed positions and plan weight, verifies each used part is present and every joint's ink actually connects, and stores an accepted/broken/pending verdict with the plan. **Reopen plan** lists the signed layout and its verdicts.
6. **Download evidence ZIP** delivers the inputs, TTF and chosen proof/return. On **Exchange**, **Replay delivery** reconstructs original readings and re-renders the retained proof. Restoring a separate project also works through the local exchange API.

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
| Retain immutable proof and reopen | Font proof → Retain this trial, Reopen trial. Trial bound to its exact compiled face and return. |
| Math delimiter assembly plan | Font proof → Math assembly plans. Exact-height layout from the font's own MATH variants/parts under a slot limit, signed with its overlap tradeoff, or refused when the target cannot be reached. |
| Returned-font joint verdict | Font proof → Math assembly plans → Check returned font. Actual ink connectivity at the signed positions and plan weight; accepted, broken (named joints) or pending (missing parts), stored with the plan. |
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
