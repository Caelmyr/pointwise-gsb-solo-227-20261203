"use strict";

const $=id=>document.getElementById(id);
const all=(q,parent=document)=>[...parent.querySelectorAll(q)];
const one=(q,parent=document)=>parent.querySelector(q);
const encode=value=>String(value??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const rows=obj=>"<pre>"+encode(JSON.stringify(obj,null,2))+"</pre>";
const s={tab:"studio",project:null,list:[],source:null,reading:null,view:"native",face:null,received:[],proofs:[],font:null,format:null};
const project=()=>"/api/letters/"+s.project.id;
const source=()=>project()+"/originals/"+s.source.source.id;
const reading=()=>project()+"/readings/"+s.reading.id;
const face=()=>project()+"/faces/"+s.face.id;
const selectedGlyph=()=>$("glyph")?.selectedOptions[0];
const upload=(path,data)=>request(path,{method:"POST",body:data});
const post=(path,data)=>request(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
let notice;
let renderSequence=0;

async function request(path,options){
  const res=await fetch(path,options);
  if(!res.ok){
    let detail;
    try{detail=(await res.json()).error;}catch{}
    throw new Error(detail||"The requested operation failed ("+res.status+").");
  }
  return res.headers.get("content-type")?.includes("json")?res.json():res.blob();
}
function flash(text,bad=false){
  clearTimeout(notice);
  const pane=$("notice");
  pane.textContent=text;
  pane.classList.toggle("bad",bad);
  pane.hidden=false;
  notice=setTimeout(()=>pane.hidden=true,bad?8500:3200);
}
function act(task){
  return async event=>{
    if(event.type==="submit")event.preventDefault();
    const button=event.submitter;
    if(button?.disabled)return;
    if(button)button.disabled=true;
    try{await task(event);}
    catch(error){flash(error.message,true);}
    finally{if(button)button.disabled=false;}
  };
}
function json(raw,field){
  try{return JSON.parse(raw);}catch{throw new Error("Enter valid JSON for "+field+".");}
}
function modal(title,html,handler){
  $("dialog-heading").textContent=title;
  $("dialog-body").innerHTML=html;
  if(!$("modal").open)$("modal").showModal();
  if(handler)one("form",$("dialog-body")).addEventListener("submit",act(handler));
}
const close=()=>$("modal").close();
const decodeForm=e=>Object.fromEntries(new FormData(e.currentTarget));

function show(){
  $("start").hidden=!!s.project||s.tab!=="studio";
  $("studio").hidden=!s.project||s.tab!=="studio";
  $("proof").hidden=s.tab!=="proof";
  $("strip").hidden=s.tab!=="strip";
  $("exchange").hidden=s.tab!=="exchange";
  for(const b of all("[data-tab]")){
    if(b.dataset.tab===s.tab)b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");
  }
}

async function catalog(){
  s.list=(await request("/api/projects")).projects;
  $("project").innerHTML=s.list.map(item=>`<option value="${item.id}" ${item.id===s.project?.id?"selected":""}>${encode(item.title)}</option>`).join("");
}

async function openProject(key,original){
  s.project=await request("/api/letters/"+key);
  s.reading=null;s.source=null;s.face=null;s.received=[];s.proofs=[];
  localStorage.setItem("letterbench.project",key);
  await catalog();
  if(original||s.project.originals[0])await openSource(original||s.project.originals[0].id);
  else paint();
  if(s.tab==="proof")await openFace(s.project.faces[0]?.id);
}

async function openSource(key,uid){
  s.source=await request(project()+"/originals/"+key);
  const read=uid||s.source.readings[0]?.id;
  s.reading=read?await request(project()+"/readings/"+read):null;
  s.view=s.reading?"outline":"native";
  $("point").textContent="Tap an original pixel to read its colour.";
  paint();
}

function paint(){
  show();
  if(!s.project)return;
  $("current-title").textContent=s.project.title;
  const items=Object.groupBy(s.project.originals,x=>x.glyph);
  $("sources").innerHTML=Object.entries(items).map(([name,records])=>`<h3>${encode(name)}</h3>
    ${records.map(item=>`<button data-source="${item.id}" aria-pressed="${s.source?.source.id===item.id}">
      ${encode(item.label)}<small>${encode(item.kind)} · ${item.readings} readings</small></button>`).join("")}`).join("");
  const original=s.source?.source;
  $("source-name").textContent=original?.label||"Original plate";
  $("source-meta").textContent=original?`${original.details.width} × ${original.details.height} native pixels · ${(100*original.details.support_count/original.details.pixel_count).toFixed(1)}% observed`:"";
  $("empty-source").hidden=!!original;$("image").hidden=!original;
  for(const key of ["trace","diagnostics","compare","register"])$(key).disabled=!original;
  for(const b of all("[data-view]")){
    b.disabled=!original||(b.dataset.view==="ink"||b.dataset.view==="outline")&&!s.reading;
    b.setAttribute("aria-pressed",String(s.view===b.dataset.view));
  }
  if(original){
    let url;
    if(s.view==="ink"||s.view==="outline")url=reading()+"/"+s.view+".png";
    else url=source()+"/image/"+s.view;
    if($("image").getAttribute("src")!==url)$("image").src=url;
    $("source-actions").innerHTML=`<a href="${source()}/image/original">Original file</a>
      <a href="${source()}/image/coverage" download="source-support.png">Support PNG</a>
      ${s.reading?`<a href="${reading()}/coordinates.csv">Outline points</a>`:""}`;
  }
  if(!s.reading){$("outlines").innerHTML="<p>Read this original to retain its observed contours.</p>";return;}
  const body=s.reading.body;
  $("outlines").innerHTML=`<label>Saved reading <select id="rev">${s.source.readings.map(item=>`<option value="${item.id}" ${item.id===s.reading.id?"selected":""}>Revision ${item.revision}</option>`).join("")}</select></label>
    <p class="brief">${body.contours.length} closed contours · ${body.missing} unobserved cells in crop</p>`+
    body.contours.map(x=>`<article class="outline-row"><strong>Outline ${x.contour} · ${encode(x.role)}</strong>
      <small>${x.font.length} points from original · centre ${encode(x.source_center.join(", "))}</small></article>`).join("")+
    body.problems.map(x=>`<p class="bad">${encode(x.state)} ${encode((x.original||x.source_bounds||[]).join(", "))}</p>`).join("");
  $("rev").addEventListener("change",act(e=>openSource(original.id,e.target.value)));
}

function defaults(){
  const src=s.source.source.details;
  return s.reading?.body.settings||{crop:[12,12,src.width-12,src.height-12],native_anchor:[12,src.height-22],font_anchor:[0,0],
    pixels_per_em:580,ink_below:89,max_chroma:37,minimum_component:15,simplify:.64};
}

function traceDialog(){
  modal("Read original ink contours",`<form><label>Native crop and ruler settings<textarea name="config" required>${encode(JSON.stringify(defaults(),null,2))}</textarea></label>
    <button class="primary">Read and retain outline</button></form>`,async e=>{
    const settings=json(decodeForm(e).config,"the native crop and ruler");
    const original=s.source.source.id;
    const record=await post(source()+"/readings",{settings,previous:s.source.readings[0]?.revision||0});
    close();await openProject(s.project.id,original);await openSource(original,record.id);flash("Original outline retained.");
  });
}
function importDialog(){
  modal("Import an original paper plate",`<form><label>Original scan<input name="original" type="file" required accept="image/*"></label>
    <label>Independent observation mask<input name="support" type="file" accept="image/png"></label>
    <label>Glyph name<input name="glyph" required placeholder="frame"></label><label>Printed original title<input name="title" required></label>
    <label>Master role<select name="role"><option>light</option><option>heavy</option><option>witness</option></select></label>
    <label><input style="display:inline" name="synthetic" type="checkbox" value="true" required> Program-generated specimen</label>
    <button class="primary">Store original</button></form>`,async e=>{
    const change=await upload(project()+"/originals",new FormData(e.currentTarget));
    close();await openProject(s.project.id,change.id);flash("Original bytes and observation support retained.");
  });
}
function newDialog(){
  modal("Start a type specimen project",`<form><label>Project title<input name="title" required maxlength="90"></label>
    <label><input style="display:inline" type="checkbox" name="synthetic" value="yes" required> Use program-generated material</label>
    <button class="primary">Create project</button></form>`,async e=>{
    const fields=decodeForm(e);
    const made=await post("/api/projects",{title:fields.title,synthetic:fields.synthetic==="yes"});
    close();s.tab="studio";await openProject(made.id);
  });
}

async function compileDialog(){
  if(!s.project){flash("Open a project with original readings first.",true);return;}
  const eligible=s.project.originals.filter(p=>p.readings>0);
  const groups=Object.entries(Object.groupBy(eligible,p=>p.glyph));
  const suggested=[];
  const available=[];
  for(const original of eligible){
    const now=await request(project()+"/originals/"+original.id);
    available.push({id:now.readings[0].id,raster:original.label,role:original.kind,glyph:original.glyph});
  }
  for(const [name,items] of groups){
    const first=available.find(x=>x.role==="light"&&x.glyph===name),last=available.find(x=>x.role==="heavy"&&x.glyph===name);
    if(first&&last)suggested.push({name,codepoint:57601+suggested.length,advance:1000,vertices:12,light:first.id,heavy:last.id});
  }
  const initial={title:"New retained typeface",family:"Teaching sample face",axis:{min:100,max:1000},glyphs:suggested};
  modal("Compile a real variable font",`<form><label>Face from retained originals<textarea name="config" required>${encode(JSON.stringify(initial,null,2))}</textarea></label>
    <details><summary>Available original reading IDs</summary>${rows(available)}</details>
    <div class="controls"><button class="primary" value="retain">Compile and retain</button><button value="preview">Inspect draft</button></div>
    <div id="compiled-preview"></div></form>`,async e=>{
    const doc=json(decodeForm(e).config,"font settings");
    if(e.submitter?.value==="preview"){
      const draft=await post(project()+"/face-draft",doc);$("compiled-preview").innerHTML=rows(draft.face);return;
    }
    const output=await post(project()+"/faces",doc);close();
    s.tab="proof";s.project=await request(project());await openFace(output.id);flash("A real OpenType variable TTF was compiled.");
  });
}

async function openFace(key){
  renderSequence++;
  show();
  if(!s.project||!key){
    $("compile").disabled=!s.project;
    $("face").innerHTML="";
    $("work-proof").innerHTML='<p class="brief">Read originals and compile a typeface before opening a proof.</p>';return;
  }
  $("compile").disabled=false;
  s.face=await request(project()+"/faces/"+key);
  s.received=(await request(face()+"/returned")).received;
  s.proofs=(await request(face()+"/proofs")).proofs;
  $("face").innerHTML=s.project.faces.map(entry=>`<option value="${entry.id}" ${entry.id===key?"selected":""}>${encode(entry.title)}</option>`).join("");
  let span=s.face.doc.axis;
  $("work-proof").innerHTML=`<div class="fontgrid"><article class="surface"><h2>${encode(s.face.title)}</h2>
    <div class="controls"><label>Glyph<select id="glyph">${s.face.doc.glyphs.map(row=>`<option value="${row.codepoint}">${encode(row.name)} · U+${row.codepoint.toString(16).toUpperCase()}</option>`).join("")}</select></label>
    <label>Weight<input id="weight" type="range" min="${span.min}" max="${span.max}" value="${span.min}">
      <output id="weight-display">${span.min}</output></label>
    <label>Rendered file<select id="received"><option value="">Retained font</option>${s.received.map(x=>`<option value="${x.id}">${encode(x.title)}</option>`).join("")}</select></label></div>
    <canvas id="font-native" width="640" height="216" aria-label="Live browser rendering of the actual OpenType font"></canvas>
    <p id="sample-preview" role="status"></p><div class="controls"><button id="read-weight" class="primary">Inspect actual weight</button>
    <button id="samples">Sampled proof sheet</button><button id="save-proof">Retain this trial</button></div><div id="render-detail"></div>
    </article><aside class="surface"><h2>Actual face and repeats</h2>
    <div class="controls"><a class="button" href="${face()}/file.ttf">Download TTF</a><a class="button" href="${face()}/matches.csv">Contour CSV</a>
    <button id="incoming">Import returned font</button><button id="compare-font">Compare at this weight</button></div>
    <div id="archive-actions"><p class="brief">${encode(s.face.doc.family)} · ${s.face.doc.glyphs.length} glyphs · wght ${span.min}–${span.max}</p>
    <label>Saved trials<select id="proof-id"><option value="">No trial chosen</option>${s.proofs.map(x=>`<option value="${x.id}" data-receipt="${x.receipt||""}">${encode(x.title)}</option>`).join("")}</select></label>
    <div class="controls"><button id="reopen">Reopen trial</button><button id="bundle">Download evidence ZIP</button></div></div></aside></div>`;
  $("glyph").addEventListener("change",act(drawFont));$("weight").addEventListener("input",act(drawFont));$("received").addEventListener("change",act(drawFont));
  $("read-weight").addEventListener("click",act(inspectWeight));$("samples").addEventListener("click",sampleDialog);
  $("save-proof").addEventListener("click",retainDialog);$("incoming").addEventListener("click",receiptDialog);
  $("compare-font").addEventListener("click",act(compareFont));$("reopen").addEventListener("click",act(reopenTrial));$("bundle").addEventListener("click",downloadBundle);
  await drawFont();
}

function currentProof(){
  return {codepoint:Number($("glyph").value),weight:Number($("weight").value),receipt:$("received").value||undefined,pixels:150};
}

async function drawFont(){
  const prior=++renderSequence;
  const current=currentProof();
  $("weight-display").textContent=current.weight;
  const native=current.receipt?project()+"/received/"+current.receipt+"/file.ttf":face()+"/file.ttf";
  if(s.font?.native!==native){
    if(s.font)document.fonts.delete(s.font.loaded);
    const tag="native-letterbench-"+(current.receipt||s.face.id);
    const offered=await new FontFace(tag,`url(${native})`,{weight:`${s.face.doc.axis.min} ${s.face.doc.axis.max}`}).load();
    if(prior!==renderSequence)return;
    document.fonts.add(offered);s.font={loaded:offered,native,tag};
  }
  if(prior!==renderSequence)return;
  const canvas=$("font-native");
  const context=canvas.getContext("2d");
  context.clearRect(0,0,canvas.width,canvas.height);
  context.fillStyle="#f7f6e7";context.fillRect(0,0,canvas.width,canvas.height);
  context.strokeStyle="#b4c2a7";context.beginPath();context.moveTo(0,167);context.lineTo(canvas.width,167);context.stroke();
  context.fillStyle="#294a38";context.font=`${current.weight} 152px ${s.font.tag}`;
  context.fillText(String.fromCodePoint(current.codepoint),58,167);
  $("sample-preview").textContent=`Browser loaded real ${current.receipt?"returned":"retained"} TTF at weight ${current.weight}.`;
}

async function inspectWeight(){
  const report=await post(face()+"/proof",currentProof());
  $("render-detail").innerHTML=rows({weight:report.design.actual_weight,outlines:report.design.contours.length,raster_components:report.components,
    pixel_box:report.render_bbox,face:report.design.face_sha256});
}
function sampleDialog(){
  modal("Sample the actual weight axis",`<form><label>Proof weights as JSON list (optional)<input name="weights" placeholder="[100, 325, 550, 775, 1000]"></label>
    <div class="controls"><button class="primary" value="json">Read samples</button><button value="pdf">Download PDF</button></div>
    <div id="proof-samples"></div></form>`,async e=>{
    const raw=decodeForm(e).weights;
    const format=e.submitter?.value||"json";
    const report=await post(face()+"/proof-sheet",{...currentProof(),weights:raw?json(raw,"proof weights"):null,format});
    if(format==="pdf"){const a=document.createElement("a");a.href=URL.createObjectURL(report);a.download="specimen-weights.pdf";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);}
    else $("proof-samples").innerHTML=rows(report.rows);
  });
}
function receiptDialog(){
  modal("Import an independently returned font",`<form><label>Independent TTF<input type="file" name="font" accept=".ttf" required></label>
    <label>Return label<input name="title" required></label><label>Notes<input name="note"></label><button class="primary">Retain received font</button></form>`,async e=>{
    const actual=await upload(face()+"/returned",new FormData(e.currentTarget));
    close();await openFace(s.face.id);$("received").value=actual.id;await drawFont();
    flash("Actual returned font retained against the saved issue.");
  });
}
function retainDialog(){
  modal("Retain an actual weight trial",`<form><label>Proof caption<input name="title" required></label>
    <button class="primary">Save this trial</button></form>`,async e=>{
    const title=decodeForm(e).title;
    const value=await post(face()+"/proofs",{...currentProof(),title});
    close();await openFace(s.face.id);$("proof-id").value=value.id;flash("Native proof trial retained.");
  });
}
async function compareFont(){
  if(!$("received").value){flash("Choose a returned font first.",true);return;}
  const out=await post(face()+"/compare",currentProof());
  $("render-detail").innerHTML=rows({actual_weight:out.actual_weight,checks:out.checks});
}
async function reopenTrial(){
  const chosen=$("proof-id").value;
  if(!chosen){flash("Choose a saved trial.",true);return;}
  const trial=await request(project()+"/proofs/"+chosen);
  $("render-detail").innerHTML=rows({caption:trial.title,source_trial:trial.id,report:trial.doc});
}
function downloadBundle(){
  const selected=$("proof-id").selectedOptions[0];
  const data=new URLSearchParams();
  if(selected.value)data.set("proof",selected.value);
  const receipt=selected.dataset.receipt||$("received").value;
  if(receipt)data.set("receipt",receipt);
  const link=document.createElement("a");
  link.href=face()+"/delivery.zip?"+data;
  link.click();
}

// --- Strip ruler alignment proof (出片校样) ---
const st={ready:false,pid:null,fid:null,oid:null};
const stripApi=()=>"/api/letters/"+st.pid;
const stripOrderApi=()=>stripApi()+"/strip-orders/"+st.oid;
const stripNum=v=>(v===null||v===undefined)?"—":Number(v).toLocaleString("en-US",{maximumFractionDigits:3});

async function stripOpenTab(){
  if(!st.ready){
    const list=(await request("/api/projects")).projects;
    $("strip-project").innerHTML=list.map(p=>`<option value="${p.id}">${encode(p.title)}</option>`).join("");
    const saved=localStorage.getItem("letterbench.project");
    if(list.some(p=>p.id===saved))$("strip-project").value=saved;
    const ticket=await request("/api/strip-teaching-ticket");
    $("strip-ticket").value=JSON.stringify(ticket,null,2);
    $("strip-priority").value=ticket.old_priority||"R1";
    st.ready=true;
  }
  await stripLoadProject();
}

async function stripLoadProject(){
  st.pid=$("strip-project").value;
  const project=await request(stripApi());
  $("strip-face").innerHTML=project.faces.map(f=>`<option value="${f.id}">${encode(f.title)}</option>`).join("");
  st.fid=$("strip-face").value||null;
  await stripLoadOrders();
  await stripLoadReceipts();
}

async function stripLoadOrders(){
  const data=await request(stripApi()+"/strip-orders");
  const orders=data.orders.filter(o=>o.face===st.fid);
  $("strip-order").innerHTML=orders.map(o=>`<option value="${o.id}">${encode(o.title)} · ${o.release_sha?"release retained":"measured"} · ${encode((o.stamp||"").slice(0,19))}</option>`).join("")
    ||`<option value="">No order yet — create one</option>`;
  if(orders.length)st.oid=$("strip-order").value;
}

async function stripLoadReceipts(){
  if(!st.fid){$("strip-receipt").innerHTML="";return;}
  const data=await request(stripApi()+"/faces/"+st.fid+"/returned");
  $("strip-receipt").innerHTML=`<option value="">Retained saved font (no return selected)</option>`+
    data.received.map(r=>`<option value="${r.id}">${encode(r.title)} · ${encode(r.filename)}</option>`).join("");
}

function stripFindingsHtml(report){
  if(!report.findings||!report.findings.length)
    return `<div class="finding">Ruler evidence, specified original characters and promised rows are all present.</div>`;
  const meta={ruler_evidence_missing:["block","Ruler original evidence missing"],
    ruler_evidence_witness_incomplete:["","Ruler witness incomplete"],
    required_glyph_missing:["block","Specified original characters missing"],
    row_out_of_ruler:["fail","Promised row actually off the ruler"]};
  return report.findings.map(f=>{
    const [cls,title]=meta[f.code]||["",f.code];
    let detail=f.detail||"";
    if(f.code==="required_glyph_missing")
      detail=`Missing ${f.characters||(f.codepoints||[]).map(c=>"U+"+Number(c).toString(16).toUpperCase()).join(" ")} on rows ${(f.rows||[]).join(", ")}`;
    if(f.code==="row_out_of_ruler")
      detail=`${f.station} / ${f.row_id}: measured ${f.measured_total} design units vs target ${f.target_advance}; deviation ${f.deviation_design}`;
    return `<div class="finding ${cls}"><strong>${encode(title)}</strong> — ${encode(detail)}</div>`;
  }).join("");
}

function stripTable(report,station,title){
  const data=report.stations[station];
  const pt=data.pair_table||{};
  const pairs=(pt.pairs||[]).map(p=>`${encode(p.left)}|${encode(p.right)}=${p.adjustment}${p.present_in_table===false?" (absent)":""}`).join(", ")||"none";
  const tableSize=pt.pair_count!=null?` · ${pt.pair_count} pair(s) in the font table`:"";
  const trs=data.rows.map(r=>{
    const cls=r.within_tolerance===true?"strip-pass":r.within_tolerance===false?"strip-fail":"";
    const verdict=r.within_tolerance===true?"PASS":r.within_tolerance===false?"OFF-RULER":"NOT JUDGED";
    return `<tr>
      <td>${encode(r.row_id)}<br><small>${encode(r.text)} · paper row ${r.native_row}</small></td>
      <td>${(r.codes||[]).map(c=>"U+"+Number(c).toString(16).toUpperCase()).join("<br>")}</td>
      <td class="num">${stripNum(r.base_total_advance)}</td>
      <td class="num">${r.pair_adjustment_total??"—"}</td>
      <td class="num">${r.context_adjustment_total??"—"}</td>
      <td class="num"><strong>${stripNum(r.total_advance)}</strong></td>
      <td class="num">${stripNum(r.start_design_x)} → ${stripNum(r.target_end_design_x)}<br>actual ${stripNum(r.actual_end_design_x)}</td>
      <td class="num ${cls}">${r.deviation_design===null||r.deviation_design===undefined?"—":(r.deviation_design>0?"+":"")+r.deviation_design} / ±${report.tolerance_design}<br>${verdict}</td>
      <td>${r.harfbuzz_total_advance!=null?`HB ${r.harfbuzz_total_advance} ${r.harfbuzz_agrees?"✓":"✗"}`:""}</td>
    </tr>`;
  }).join("");
  return `<h3 style="margin:14px 0 4px">${title}</h3>
    <p class="brief">${encode(data.method)}<br>Shared pair table (${encode(pt.source)}${tableSize}); relevant pairs: ${pairs}</p>
    <table class="strip-table"><thead><tr><th>Row</th><th>Codes</th><th>Base advance</th><th>Pair Δ</th><th>Context Δ</th><th>Final advance</th><th>Start → target / actual end (design u)</th><th>Deviation / verdict</th><th>HarfBuzz</th></tr></thead><tbody>${trs}</tbody></table>`;
}

function stripPlanHtml(report){
  const plan=report.plan||report.recommended_plan;
  if(!plan)return "";
  const pairs=(plan.pairs||[]).map(p=>`<code>${encode(p.left)}→${encode(p.right)}: ${p.adjustment}</code>`).join(" ");
  const rules=(plan.context_rules||[]).map(r=>`<code>${encode(r.row_id)} ${(r.sequence||[]).join("-")} +${r.delta_x_advance}</code>`).join(" ");
  return `<div class="strip-plan"><h3>Common-font positioning plan</h3>
    <p><strong>Old-station directly committed row:</strong> ${encode(plan.policy_row)} ｜ <strong>shared pair values:</strong> ${pairs||"—"}</p>
    <p><strong>New-station font-level context rules:</strong> ${rules||"none — the pair layer already reaches every row"}</p>
    <p class="brief">${encode(plan.rationale||"")}</p></div>`;
}

function stripRender(payload){
  const report=payload.report,order=payload.order,check=payload.check;
  st.oid=order.id;
  $("strip-findings").innerHTML=stripFindingsHtml(report);
  const v=report.verdict||{};
  const chips=`<span class="strip-chip ${v.new_all_rows_within_tolerance?"ok":"no"}">NEW station all rows on ruler: ${v.new_all_rows_within_tolerance?"YES":"NO"}</span>
    <span class="strip-chip ${(v.old_passing_rows||[]).length?"ok":"no"}">OLD direct output row(s): ${encode((v.old_passing_rows||[]).join(", ")||"none")}</span>
    <span class="strip-chip ${(v.old_failing_rows||[]).length?"no":"ok"}">OLD row(s) needing separate handling: ${encode((v.old_failing_rows||[]).join(", ")||"none")}</span>
    <span class="strip-chip">font ${encode((report.font.sha256||"").slice(0,12))} · ${encode(report.font.name||"")}</span>`;
  $("strip-report").innerHTML=`<div style="margin:10px 0">${chips}</div>${stripPlanHtml(report)}`+
    stripTable(report,"old_pair","Old station — one shared adjacent-pair table (legacy kern, context-free)")+
    stripTable(report,"new_context","New station — current-font context positioning (GPOS)");
  const img=$("strip-image");
  img.hidden=false;
  img.src=`${stripOrderApi()}/proof.png?check=${check.id}&t=${Date.now()}`;
  $("strip-png").href=`${stripOrderApi()}/proof.png?check=${check.id}`;
  $("strip-csv").href=`${stripOrderApi()}/report.csv?check=${check.id}`;
  const dl=$("strip-download");
  if(order.release_sha){dl.hidden=false;dl.href=`${stripOrderApi()}/release.ttf`;}else dl.hidden=true;
  $("strip-meta").textContent=`Order ${order.id.slice(0,8)} · ${order.checks.length} retained readbacks · release ${order.release_sha?order.release_sha.slice(0,12):"not finalized"} · latest check ${check.kind} ${check.id.slice(0,8)}`;
  $("strip-order").value=order.id;
  const checkSel=$("strip-check");
  checkSel.innerHTML=(order.checks||[]).map(c=>`<option value="${c.id}" ${c.id===check.id?"selected":""}>${encode(c.kind)} · ${encode((c.stamp||"").replace("T"," ").slice(0,19))} · ${encode((c.source_label||"").slice(0,42))}</option>`).join("");
  checkSel.value=check.id;
}

$("strip-project").addEventListener("change",act(stripLoadProject));
$("strip-face").addEventListener("change",act(async()=>{st.fid=$("strip-face").value;await stripLoadOrders();await stripLoadReceipts();}));
$("strip-create").addEventListener("click",act(async()=>{
  if(!st.fid)throw new Error("Choose a saved face first.");
  const ticket=json($("strip-ticket").value,"ticket JSON");
  const payload=await post(stripApi()+"/strip-orders",{face:st.fid,ticket});
  await stripLoadOrders();stripRender(payload);
  flash("Strip order retained; the saved font was read under both station methods.");
}));
$("strip-finalize").addEventListener("click",act(async()=>{
  if(!$("strip-order").value)throw new Error("Create an order first.");
  const payload=await post(stripOrderApi()+"/finalize",{old_priority:$("strip-priority").value});
  await stripLoadOrders();await stripLoadReceipts();stripRender(payload);
  flash("Release TTF finalized from this saved font and re-measured on both stations.");
}));
$("strip-reopen").addEventListener("click",act(async()=>{
  if(!$("strip-order").value)throw new Error("Choose a saved order.");
  const payload=await request(stripOrderApi()+"/latest");
  stripRender(payload);flash("Order reopened with its latest retained readback.");
}));
$("strip-view-check").addEventListener("click",act(async()=>{
  const cid=$("strip-check").value;
  if(!st.oid||!cid)throw new Error("Choose a retained readback.");
  const payload=await request(stripOrderApi()+"/checks/"+cid);
  stripRender(payload);flash("Opened the selected retained station readback.");
}));
$("strip-recheck-receipt").addEventListener("click",act(async()=>{
  if(!$("strip-order").value)throw new Error("Choose an order first.");
  const rid=$("strip-receipt").value;
  if(!rid)throw new Error("Import or choose an independently returned TTF first.");
  const payload=await post(stripOrderApi()+"/check",{source:"receipt",receipt:rid});
  stripRender(payload);flash("The returned TTF was re-checked under the old and new positioning methods.");
}));
$("strip-import-form").addEventListener("submit",act(async e=>{
  e.preventDefault();
  if(!$("strip-order").value)throw new Error("Create an order first.");
  const file=$("strip-return-file").files[0];
  if(!file)throw new Error("Choose the independently delivered TTF.");
  const fd=new FormData();
  fd.append("font",file);
  fd.append("title",$("strip-return-title").value||("Return "+file.name));
  const receipt=await upload(stripApi()+"/faces/"+st.fid+"/returned",fd);
  await stripLoadReceipts();$("strip-receipt").value=receipt.id;
  const payload=await post(stripOrderApi()+"/check",{source:"receipt",receipt:receipt.id});
  stripRender(payload);flash("Returned font retained via Import returned font; the order was rechecked.");
}));

function compareDialog(){
  modal("Compare two retained original readings",`<form><label>First reading ID<input name="first" value="${s.reading?.id||""}" required></label>
    <label>Independent reading ID<input name="second" required></label><button class="primary">Compare original outlines</button>
    <div id="compare-out"></div></form>`,async e=>{$("compare-out").innerHTML=rows(await post(project()+"/compare-originals",decodeForm(e)));});
}
async function diagnosticsDialog(){
  const tools=(await request("/api/diagnostics")).tools;
  modal("Original plate optics",`<form><label>Tool<select name="tool">${tools.map(x=>`<option value="${x.key}">${encode(x.label)}</option>`).join("")}</select></label>
    <label>Independent original (for paired tools)<select name="second"><option value="">None</option>
    ${s.project.originals.filter(x=>x.id!==s.source.source.id).map(x=>`<option value="${x.id}">${encode(x.label)}</option>`).join("")}</select></label>
    <label>Optional native parameters<textarea name="parameters">{}</textarea></label><button class="primary">Run optical check</button>
    <div id="optics-out"></div></form>`,async e=>{
    const value=decodeForm(e);value.parameters=json(value.parameters,"optical parameters");
    $("optics-out").innerHTML=rows(await post(source()+"/diagnostics",value));
  });
}
function registerDialog(){
  const {width,height}=s.source.source.details;
  const example={width,height,corners:[[0,0],[width-1,0],[width-1,height-1],[0,height-1]],paper_point:[80,88],native_point:[80,88]};
  modal("Register original paper and check independent marker",`<form><label>Four corners and held-out point JSON<textarea name="geometry">${encode(JSON.stringify(example,null,2))}</textarea></label>
    <button class="primary">Check registration</button><div id="registered"></div></form>`,async e=>{
    $("registered").innerHTML=rows(await post(source()+"/register",json(decodeForm(e).geometry,"registration")));
  });
}

$("demo").addEventListener("click",act(async()=>{const made=await post("/api/demo",{});await openProject(made.id);}));
$("new").addEventListener("click",newDialog);
$("import").addEventListener("click",importDialog);
$("trace").addEventListener("click",traceDialog);
$("compile").addEventListener("click",act(compileDialog));
$("compare").addEventListener("click",compareDialog);
$("diagnostics").addEventListener("click",act(diagnosticsDialog));
$("register").addEventListener("click",registerDialog);
$("project").addEventListener("change",act(e=>openProject(e.target.value)));
$("face").addEventListener("change",act(e=>openFace(e.target.value)));
$("sources").addEventListener("click",act(async e=>{const item=e.target.closest("[data-source]");if(item)await openSource(item.dataset.source);}));
for(const button of all("[data-view]"))button.addEventListener("click",()=>{s.view=button.dataset.view;paint();});
for(const button of all("[data-tab]"))button.addEventListener("click",act(async()=>{s.tab=button.dataset.tab;show();if(s.tab==="proof")await openFace(s.face?.id||s.project?.faces[0]?.id);if(s.tab==="strip")await stripOpenTab();}));
$("image").addEventListener("click",act(async e=>{
  if(s.view==="ink"){flash("Open the full original to use the native pixel probe.");return;}
  const bounds=e.currentTarget.getBoundingClientRect();
  const meta=s.source.source.details;
  const x=Math.min(meta.width-1,Math.floor((e.clientX-bounds.left)*meta.width/bounds.width));
  const y=Math.min(meta.height-1,Math.floor((e.clientY-bounds.top)*meta.height/bounds.height));
  const result=await request(source()+`/point?x=${x}&y=${y}`);
  $("point").textContent=`Original (${x}, ${y}) · ${result.supported?"RGB "+result.rgb.join(" / "):"no source support"}`;
}));
$("exchange-form").addEventListener("submit",act(async e=>{
  const read=await upload("/api/exchange/replay",new FormData(e.currentTarget));
  $("exchange-output").innerHTML=`<section class="surface result"><h2>${encode(read.title)} · verified</h2>${rows(read)}</section>`;
}));
(async()=>{
  try{
    await catalog();
    const key=localStorage.getItem("letterbench.project");
    const chosen=s.list.find(x=>x.id===key);
    if(chosen)await openProject(chosen.id);else show();
  }catch(err){show();flash(err.message,true);}
})();
