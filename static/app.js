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
  s.plan=null;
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
    <div class="controls"><button id="reopen">Reopen trial</button><button id="bundle">Download evidence ZIP</button></div></div></aside></div>
    <section class="surface"><h2>Math assembly plans</h2>
    <p class="brief">Compose a tall delimiter from a returned math font's own vertical variants and assembly parts.</p>
    <div class="controls"><label>Math source return<select id="math-source">${s.received.map(x=>`<option value="${x.id}">${encode(x.title)}</option>`).join("")}</select></label>
    <label>Codepoint<input id="math-code" type="number" value="40" min="32"></label>
    <label>Weight<input id="math-weight" type="number" value="400" min="${span.min}" max="${span.max}"></label>
    <label>Target height (design units)<input id="math-target" type="number" value="3096" min="1"></label>
    <label>Max parts<input id="math-max" type="number" value="5" min="1" max="24"></label>
    <label>Plan title<input id="math-title" value="Tall delimiter assembly"></label>
    <button id="math-solve" class="primary">Solve and sign plan</button></div>
    <div class="controls"><label>Signed plans<select id="math-plan-id"><option value="">No plan chosen</option></select></label>
    <button id="math-open">Reopen plan</button>
    <label>Return to check<select id="math-return">${s.received.map(x=>`<option value="${x.id}">${encode(x.title)}</option>`).join("")}</select></label>
    <button id="math-check">Check returned font</button></div>
    <div id="math-detail"></div></section>`;
  await refreshMathPlans();
  $("glyph").addEventListener("change",act(drawFont));$("weight").addEventListener("input",act(drawFont));$("received").addEventListener("change",act(drawFont));
  $("read-weight").addEventListener("click",act(inspectWeight));$("samples").addEventListener("click",sampleDialog);
  $("save-proof").addEventListener("click",retainDialog);$("incoming").addEventListener("click",receiptDialog);
  $("compare-font").addEventListener("click",act(compareFont));$("reopen").addEventListener("click",act(reopenTrial));$("bundle").addEventListener("click",downloadBundle);
  $("math-solve").addEventListener("click",act(solveMath));$("math-open").addEventListener("click",act(openMath));
  $("math-check").addEventListener("click",act(checkMath));$("math-plan-id").addEventListener("change",act(openMath));
  await drawFont();
}

async function refreshMathPlans(){
  s.mathplans=(await request(face()+"/math-plans")).plans;
  $("math-plan-id").innerHTML=`<option value="">No plan chosen</option>`+
    s.mathplans.map(x=>`<option value="${x.id}">${encode(x.title)}</option>`).join("");
}

function mathRequest(){
  return {receipt:$("math-source").value,codepoint:Number($("math-code").value),weight:Number($("math-weight").value),
    target:Number($("math-target").value),max_parts:Number($("math-max").value),title:$("math-title").value};
}

async function solveMath(){
  if(!$("math-source").value){flash("Import the math font as a returned font first.",true);return;}
  const plan=await post(face()+"/math-plans",mathRequest());
  await refreshMathPlans();$("math-plan-id").value=plan.id;
  paintMath(plan);flash("Assembly plan signed and retained.");
}

async function openMath(){
  const chosen=$("math-plan-id").value;
  if(!chosen){flash("Choose a signed assembly plan.",true);return;}
  paintMath(await request(project()+"/math-plans/"+chosen));
}

function paintMath(plan){
  s.plan=plan;
  const d=plan.doc;
  const joints=d.joints.length?`<table><thead><tr><th>Joint</th><th>Between parts</th><th>Overlap</th><th>Min required</th><th>Max allowed</th><th>Seam band</th></tr></thead>
    <tbody>${d.joints.map(j=>`<tr><td>J${j.index}</td><td>${j.lower+1} – ${j.upper+1}</td><td>${j.overlap}</td><td>${j.min_overlap}</td><td>${j.max_overlap}</td><td>${j.seam.join(" – ")}</td></tr>`).join("")}</tbody></table>`:"<p>Single prefabricated variant; no joints.</p>";
  const verdicts=(plan.verdicts||[]).map(v=>{const x=v.doc;return `<article class="outline-row"><strong>${encode(x.returned_title)} · ${x.status}</strong>
    <small>${encode(x.summary)}</small></article>`;}).join("");
  $("math-detail").innerHTML=`<h3>${encode(plan.title)} · total ${d.total_height} units · weight ${d.weight}</h3>
    <p class="brief">${encode(d.tradeoff)}</p>
    <table><thead><tr><th>#</th><th>Part glyph</th><th>Role</th><th>Origin (design units)</th><th>Full advance</th></tr></thead>
    <tbody>${d.parts.map(p=>`<tr><td>${p.index+1}</td><td>${encode(p.glyph)}</td><td>${p.role}</td><td>${p.origin}</td><td>${p.full_advance}</td></tr>`).join("")}</tbody></table>
    ${joints}<h3>Return verdicts</h3>${verdicts||'<p class="brief">No returned font checked against this plan yet.</p>'}<div id="math-verdict"></div>`;
}

async function checkMath(){
  if(!s.plan){flash("Open a signed assembly plan first.",true);return;}
  const receipt=$("math-return").value;
  if(!receipt){flash("Choose a returned font to check.",true);return;}
  const verdict=await post(project()+"/math-plans/"+s.plan.id+"/return-check",{receipt});
  const preview=await post(project()+"/math-plans/"+s.plan.id+"/return-check",{receipt,format:"png"});
  await refreshMathPlans();$("math-plan-id").value=s.plan.id;
  paintMath(await request(project()+"/math-plans/"+s.plan.id));
  const joints=(verdict.joints||[]).map(j=>`<tr><td>J${j.index}</td><td>${j.between[0]+1} – ${j.between[1]+1}</td>
    <td>${encode(j.lower_part)} / ${encode(j.upper_part)}</td><td>${j.connected?"joins":"BREAK"}</td>
    <td>${j.lower_ink_x?j.lower_ink_x.join(" – "):"none"}</td><td>${j.upper_ink_x?j.upper_ink_x.join(" – "):"none"}</td></tr>`).join("");
  $("math-verdict").innerHTML=`<h3>${encode(verdict.returned_title)} · ${verdict.status}</h3><p class="brief">${encode(verdict.summary)}</p>
    ${verdict.missing_parts?.length?`<p class="bad">Missing parts: ${encode(verdict.missing_parts.join(", "))}</p>`:""}
    ${joints?`<table><thead><tr><th>Joint</th><th>Between parts</th><th>Ink pair</th><th>Contact</th><th>Lower ink x</th><th>Upper ink x</th></tr></thead><tbody>${joints}</tbody></table>`:""}
    ${preview instanceof Blob?`<img class="assembly-preview" alt="Returned font assembled at the signed positions" src="${URL.createObjectURL(preview)}">`:""}`;
  flash("Returned font checked against the signed plan.");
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
for(const button of all("[data-tab]"))button.addEventListener("click",act(async()=>{s.tab=button.dataset.tab;show();if(s.tab==="proof")await openFace(s.face?.id||s.project?.faces[0]?.id);}));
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
