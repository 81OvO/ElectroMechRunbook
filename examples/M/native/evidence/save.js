const a=__CLI__.args;
const initial=await eda.dmt_Project.getReadyState(a.project);
const ready=await eda.dmt_Project.waitForReady(a.project,15000);
if(ready!==true) throw Error("target project not ready");
const project=(await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
const pcbs=await eda.dmt_Pcb.getAllPcbsInfo();
if(!project||pcbs?.length!==1||pcbs[0].uuid!==a.pcb||pcbs[0].name!==a.title||pcbs[0].parentProjectUuid!==project)
  throw Error("PCB identity or project mismatch");
const tab=await eda.dmt_EditorControl.openDocument(a.pcb);
if(tab!==a.pcb+"@"+project||!(await eda.dmt_EditorControl.waitForDocumentReady(tab,15000)))throw Error("tab not ready");
const current=await eda.dmt_Pcb.getCurrentPcbInfo();
if(current?.parentProjectUuid!==project||current?.uuid!==a.pcb||current?.name!==a.title)throw Error("wrong active PCB");
const read=async()=>(await eda.pcb_PrimitiveComponent.getAll()).map(c=>{
  const pads=c.getState_Pads();
  return {
    ref:c.getState_Designator(),id:c.getState_PrimitiveId(),name:c.getState_Name(),
    mpn:c.getState_ManufacturerId(),supplier:c.getState_SupplierId(),bom:c.getState_AddIntoBom(),
    locked:c.getState_PrimitiveLock(),device:c.getState_Component()?.uuid,fp:c.getState_Footprint()?.uuid,
    pads:pads.map(p=>p.padNumber),padNets:pads.map(p=>({padNumber:p.padNumber,net:p.net})),
    position:[c.getState_Layer(),c.getState_X(),c.getState_Y(),c.getState_Rotation()],other:c.getState_OtherProperty()
  };
}).sort((x,y)=>x.ref.localeCompare(y.ref));
const parts=await read();
const ref=(list,name)=>list.find(p=>p.ref===name);
if(parts.map(c=>c.ref).join()!=="C1,J1,R1,R2,U1") throw Error("unexpected board contents");
const common={initial,project,ready,tab,current,parts,revision:a.revision,variant:a.variant,mode:"LUX-1"};

const boards=await eda.dmt_Board.getAllBoardsInfo();
let boardName;
if(a.action==="attach"){
 if(boards.length||parts.some(c=>c.bom!==(c.ref!=="J1"))||!ref(parts,'U1').locked)throw Error("initial seed");
 boardName=await eda.dmt_Board.createBoard(a.sch,a.pcb);
 if(!boardName||!await eda.dmt_Project.waitForReady(a.project,15000))throw Error("Board creation");
}else{
 if(boards.length!==1||boards[0].uuid!==a.board)throw Error("Board mismatch");
 boardName=boards[0].name;
}
const board=await eda.dmt_Board.getBoardInfo(boardName);
if(board?.schematic?.uuid!==a.sch||board?.pcb?.uuid!==a.pcb||board.parentProjectUuid!==project)throw Error("Wrong board");

const info=await eda.dmt_Schematic.getSchematicInfo(a.sch);
if(info?.uuid!==a.sch||info.parentProjectUuid!==project||info?.page?.length!==1||info.page[0].uuid!==a.page||info.page[0].parentSchematicUuid!==a.sch)throw Error("unexpected sheet tree");
const pageTab=await eda.dmt_EditorControl.openDocument(a.page);
if(pageTab!==a.page+'@'+project||!(await eda.dmt_EditorControl.waitForDocumentReady(pageTab,15000)))throw Error("wrong page or not ready "+pageTab);
const pageInfo=await eda.dmt_Schematic.getCurrentSchematicPageInfo();
if(pageInfo.uuid!==a.page||pageInfo.parentSchematicUuid!==a.sch)throw Error("unexpected sheet selection");
const settle=async()=>{
 const result=await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:12000});
 if(!result?.ok)throw Error("SCH consistency "+JSON.stringify(result));
 return result;
};
const stable=await settle();
const get=async()=>{
 const detail=[];
 for(const c of await eda.sch_PrimitiveComponent.getAll("part")){
  const id=c.getState_PrimitiveId();
  const pads=await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id);
  detail.push({ref:c.getState_Designator(),id,mpn:c.getState_ManufacturerId(),supplier:c.getState_SupplierId(),bom:c.getState_AddIntoBom(),
    pcb:c.getState_AddIntoPcb(),unique:c.getState_UniqueId(),sym:c.getState_Symbol(),fp:c.getState_Footprint(),
    other:c.getState_OtherProperty(),position:[c.getState_X(),c.getState_Y()],
    pins:pads.map(p=>typeof p.getState_PinNumber==="function"?{number:p.getState_PinNumber(),name:p.getState_PinName(),x:p.getState_X(),y:p.getState_Y(),angle:p.getState_Rotation(),noConnect:p.getState_NoConnected()}:p)});
 }
 return detail.sort((x,y)=>x.ref.localeCompare(y.ref));
};
const before=await get();
const wires=(await eda.sch_PrimitiveWire.getAll()).map(w=>({id:w.getState_PrimitiveId(),line:w.getState_Line(),net:w.getState_Net()}));

// Concatenate into the verified LUX-1 invocation. No open, activate or save here.
const manualGuard = (() => {
  const components=a.schematicIds;
  const keys = ["Designator", "Value"];
  const style = ["x", "y", "align", "fontSize", "keyVisible", "valueVisible", "rotation"];
  const identity = ["ref", "parentId", "id", "key", "value"];
  const sessions = new WeakMap();
  function requireManual(ok, reason) {
    if (!ok) throw Error("manual labels: " + reason);
  }
  async function scope() {
    const project = (await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
    const page = await eda.dmt_Schematic.getCurrentSchematicPageInfo();
    requireManual(typeof project === "string" && !!project && page?.uuid === a.page &&
      page.parentSchematicUuid === a.sch, "unexpected project/page");
    return project;
  }
  async function snapshot() {
    const project = await scope();
    const parts = await eda.sch_PrimitiveComponent.getAll("part");
    requireManual(Array.isArray(parts) && parts.length === 5, "component count");
    const rows = [], ids = new Set(Object.values(components));
    for (const [ref, parentId] of Object.entries(components)) {
      const found = parts.filter(c => c.getState_Designator() === ref);
      requireManual(found.length === 1 && found[0].getState_PrimitiveId() === parentId &&
        found[0].getState_UniqueId() === "lux-" + ref, ref + " component");
      const attrs = await eda.sch_PrimitiveAttribute.getAll(parentId);
      requireManual(Array.isArray(attrs), ref + " attributes");
      for (const key of keys) {
        const hits = attrs.filter(o => o.getState_Key() === key);
        const label = ref + "." + key;
        requireManual(hits.length === 1, label + " missing/duplicate");
        const o = hits[0], id = o.getState_PrimitiveId(), value = o.getState_Value();
        requireManual(o.getState_ParentPrimitiveId() === parentId && typeof id === "string" &&
          !!id && !ids.has(id) && typeof value === "string" && !!value &&
          (key !== "Designator" || value === ref), label + " identity");
        ids.add(id);
        const row = {ref, parentId, id, key, value, x:o.getState_X(), y:o.getState_Y(),
          align:o.getState_AlignMode(), fontSize:o.getState_FontSize(), keyVisible:o.getState_KeyVisible(),
          valueVisible:o.getState_ValueVisible(), rotation:o.getState_Rotation()};
        requireManual([row.x,row.y,row.fontSize,row.rotation].every(Number.isFinite) && row.fontSize > 0 &&
          (row.align === null || (Number.isInteger(row.align) && row.align >= 1 && row.align <= 9)) &&
          typeof row.keyVisible === "boolean" && typeof row.valueVisible === "boolean",
          label + " invalid style " + JSON.stringify(row));
        rows.push(Object.freeze(row));
      }
    }
    requireManual(await scope() === project, "project changed during snapshot");
    sessions.set(rows, project);
    return Object.freeze(rows);
  }
  async function preserve(target) {
    requireManual(sessions.has(target) && sessions.get(target) === await scope(), "stale or foreign snapshot");
    requireManual(target.every(row => row.valueVisible), "expected 10 visible values");
    const before = await snapshot(), edits = [];
    requireManual(sessions.get(before) === sessions.get(target), "changed project");
    // Validate the entire plan before changing a single attribute.
    for (const [i, row] of target.entries()) {
      const current = before[i], patch = {};
      requireManual(identity.every(k => current[k] === row[k]), row.ref + "." + row.key + " identity changed");
      for (const k of style) if (row[k] !== current[k]) {
        requireManual(k !== "align" || row.align !== null, "cannot write implicit alignment " + row.ref);
        patch[k === "align" ? "alignMode" : k] = row[k];
      }
      if (Object.keys(patch).length) edits.push({ref:row.ref, key:row.key, id:row.id, patch});
    }
    for (const edit of edits) {
      requireManual(await scope() === sessions.get(target), "changed project before write");
      await eda.sch_PrimitiveAttribute.modify(edit.id, {...edit.patch});
    }
    // modify() may leave earlier handles stale. Obtain every primitive anew.
    const after = await snapshot();
    requireManual(sessions.get(after) === sessions.get(target), "changed project after write");
    for (const [i, row] of target.entries()) {
      requireManual([...identity, ...style].every(k => row[k] === after[i][k]),
        "readback mismatch " + row.ref + "." + row.key + " " + JSON.stringify(after[i]));
    }
    return {before, edits, after};
  }
  return {snapshot, preserve};
})();

async function manualSnapshot() {
  return manualGuard.snapshot();
}

async function preserveManual(snapshot) {
  return manualGuard.preserve(snapshot);
}

const manualBefore=await manualSnapshot();
let guard=null,schSaved=null;
if(a.action==="edit"){
 if(a.hostPullups?.SCL!==4700||a.hostPullups?.SDA!==4700||a.fitted)throw Error("B requires two confirmed host pull-ups");
 for(const name of ["R1","R2"]){
   const c=ref(before,name);
   if(!c.bom||!ref(parts,name).bom)throw Error("unexpected assembly baseline");
   await eda.sch_PrimitiveComponent.modify(c.id,{addIntoBom:false,otherProperty:{EMR_Fitted:"no"}});
 }
 guard=await preserveManual(manualBefore);
 schSaved=await eda.sch_Document.save();
 if(schSaved!==true)throw Error("Schematic save");
}
if(["attach","persist"].includes(a.action)){
 schSaved=await eda.sch_Document.save();
 if(schSaved!==true)throw Error("schematic resave");
}
const settled=await settle();
const details=await get();
const manual=await manualSnapshot();
if(JSON.stringify(manual)!==JSON.stringify(manualBefore))throw Error("Visible label drift");
if(details.some(c=>c.bom!==(c.ref!=="J1"&&(!c.ref.startsWith("R")||a.fitted))))throw Error("Wrong SCH variant");
const files=[];
async function collect(key,f){
 if(!f?.size)throw Error("empty "+key);
 files.push({key,name:f.name,type:f.type,size:f.size,data:Array.from(new Uint8Array(await f.arrayBuffer()))});
}
if(a.action==="capture"){
 for(const key of ["JLCEDA","Protel2"])await collect(key,await eda.sch_ManufactureData.getNetlistFile("nets",key));
}
const schDrc=await eda.sch_Drc.check(true,false,true);
const schStrict=await eda.sch_Drc.check(true,false,false);
if(!await eda.dmt_EditorControl.activateDocument(tab))throw Error("activate PCB");
const active=await eda.dmt_Pcb.getCurrentPcbInfo();
if(active?.parentProjectUuid!==project||active.uuid!==a.pcb||active.parentBoardName!==boardName)throw Error("not active PCB");
const readSilk=async()=>{
 const out=[];
 for(const c of parts){
  const attrs=await eda.pcb_PrimitiveAttribute.getAll(c.id);
  const found=attrs.filter(o=>o.getState_Key()==="Designator");
  if(found.length!==1)throw Error("silk identity "+c.ref);
  const v=found[0];
  out.push({ref:c.ref,id:v.getState_PrimitiveId(),text:v.getState_Value(),visible:v.getState_ValueVisible(),
    x:v.getState_X(),y:v.getState_Y(),rotation:v.getState_Rotation(),align:v.getState_AlignMode(),
    height:v.getState_FontSize(),width:v.getState_LineWidth(),layer:v.getState_Layer(),locked:v.getState_PrimitiveLock()});
 }
 return out;
};
const readLines=async()=>(await eda.pcb_PrimitiveLine.getAll()).map(l=>({
 id:l.getState_PrimitiveId(),net:l.getState_Net(),layer:l.getState_Layer(),width:l.getState_LineWidth(),
 start:[l.getState_StartX(),l.getState_StartY()],end:[l.getState_EndX(),l.getState_EndY()],locked:l.getState_PrimitiveLock()}));
const readOutline=async()=>(await eda.pcb_PrimitivePolyline.getAll()).map(p=>({
 id:p.getState_PrimitiveId(),layer:p.getState_Layer(),net:p.getState_Net(),points:p.getState_Polygon().getSource(),width:p.getState_LineWidth(),locked:p.getState_PrimitiveLock()}));
const pcbBefore=await read();
const silkBefore=await readSilk();
const linesBefore=await readLines();
const outlineBefore=await readOutline();
const listBefore=await eda.pcb_Net.getNetlist("JLCEDA");
let imported=null,pcbSaved=null,paste=null,placement=null,postImportSilk=null;
if(a.action==="attach"||a.action==="import"){
 if(a.action==="import"&&["R1","R2"].some(name=>ref(pcbBefore,name).bom===a.fitted))throw Error("No pending assembly delta");
 imported=await eda.pcb_Document.importChanges(undefined,true);
 if(imported!==true)throw Error("import rejected");
 const applied=await read();
 if(applied.some(c=>c.bom!==ref(details,c.ref)?.bom)||!ref(applied,"U1").locked)throw Error("PCB import mismatch");
 postImportSilk=await readSilk();
}
const stage={...common,boardName,board,active,info,pageTab,pageInfo,stable,settled,before,details,wires,manualBefore,manual,guard,schSaved,pcbBefore,silkBefore,linesBefore,outlineBefore,listBefore,imported,postImportSilk,schDrc,schStrict};

let step="start";
try{
const plan=a.plan,move=a.action==="move",change=a.change;
const toMil=mm=>Number((mm/0.0254).toFixed(7)), xy=p=>p.map(toMil);
const near=(mil,mm)=>Math.abs(mil*0.0254-mm)<0.0015;
if(!a.fitted||plan.vias.length||!ref(pcbBefore,"U1").locked||ref(pcbBefore,"J1").locked)throw Error("Unexpected lock or board");
let border,adjustment=null;
const markIds={},created=[];
if(move){
 const ids=[...change.protected,...change.remove].sort();
 if(change.delta!==2.54||change.remove.length!==17||change.protected.length!==20||
   JSON.stringify(linesBefore.map(l=>l.id).sort())!==JSON.stringify(ids)||linesBefore.some(l=>l.locked||l.layer!==1)||
   !near(ref(pcbBefore,"J1").position[1],change.baseline[0])||!near(ref(pcbBefore,"J1").position[2],change.baseline[1])||
   outlineBefore.length!==1||!change.pinMark)throw Error("move baseline");
 if(!await eda.pcb_PrimitiveLine.delete(change.remove))throw Error("local removal");
 border=outlineBefore[0].id;
}else if(a.action!=="place"||linesBefore.length||outlineBefore.length)throw Error("place baseline");
for(const c of pcbBefore){
 const [mx,my,rotation]=plan.sites[c.ref];
 if(c.ref==="U1"||move&&c.ref!=="J1")continue;
 step="await eda.pcb_PrimitiveComponent.modify";
 await eda.pcb_PrimitiveComponent.modify(c.id,{x:toMil(mx),y:toMil(my),rotation});
}
step="const placed=";
 const placed=await read();
for(const c of placed){
 const [mx,my,angle]=plan.sites[c.ref],p=c.position;
 if(p[0]!==1||!near(p[1],mx)||!near(p[2],my)||Math.round(p[3]-angle)%360!==0||c.locked!==(c.ref==="U1"))throw Error("bad placement "+JSON.stringify(c));
}
for(const t of await readSilk()){
 if(move&&t.ref!=="J1")continue;
 const [x,y]=xy(plan.silks[t.ref]);
 step="await eda.pcb_PrimitiveAttribute.modify";
 await eda.pcb_PrimitiveAttribute.modify(t.id,{x,y,alignMode:5,fontSize:toMil(0.8),lineWidth:toMil(0.14),rotation:0,keyVisible:false,valueVisible:true});
}
if(!move){
 step="const poly=";
 const poly=eda.pcb_MathPolygon.createPolygon([...xy(plan.outline[0]),"L",...plan.outline.slice(1).flat().map(toMil)]);
 step="const frame=";
 const frame=await eda.pcb_PrimitivePolyline.create("",11,poly,5,false);
 if(!frame)throw Error("outline");
 border=frame.getState_PrimitiveId();
 const [x,y]=xy(plan.silks.NOTE);
 step="const note=";
 const note=await eda.pcb_PrimitiveString.create(3,x-20,y-15,"LUX","default",toMil(0.8),toMil(0.14),5,0,false,0,false,false);
 step="const id=note";
 const id=note.getState_PrimitiveId();
 adjustment={id,from:[note.getState_X(),note.getState_Y()],to:[x,y]};
 step="await eda.pcb_PrimitiveString.modify";
 await eda.pcb_PrimitiveString.modify(id,{x,y});
}
for(const mark of move?["JPIN1"]:["PIN1","JPIN1"]){
 const [x,y]=xy(plan.silks[mark]);
 step="pin number";
 const pin=move?await eda.pcb_PrimitiveString.modify(change.pinMark,{x,y}):
     await eda.pcb_PrimitiveString.create(3,x,y,"1","default",toMil(0.75),toMil(0.14),5,0,false,0,false,false);
 if(!pin)throw Error("index mark");
 markIds[mark]=pin.getState_PrimitiveId();
}
for(const trace of plan.tracks){
 if(trace.layer!==1||!["V33","GND","SCL","SDA"].includes(trace.net)||trace.width<0.3)throw Error("trace");
 for(let k=1;k<trace.points.length;k++){
  if(move&&(!trace.id.startsWith("J_")||(["J_G","J_V"].includes(trace.id)&&k===1)))continue;
  const [x,y]=xy(trace.points[k-1]),[u,v]=xy(trace.points[k]);
  if((x===u&&y===v)||(x!==u&&y!==v&&Math.abs(Math.abs(x-u)-Math.abs(y-v))>0.00001))throw Error("direction");
  step="const segment=";
 const segment=await eda.pcb_PrimitiveLine.create(trace.net,1,x,y,u,v,toMil(trace.width),false);
  if(!segment)throw Error("segment "+trace.id);
  created.push({id:segment.getState_PrimitiveId(),path:trace.id,leg:k});
 }
}
if(created.length!==(move?17:37))throw Error("segment count");
placement={placed,created,outline:border,adjustment,markIds,removed:change?.remove||[],protected:change?.protected||[]};

}catch(e){throw Error("during "+step+": "+e.message+" "+e.stack)}

if(["attach","place","import","move","persist"].includes(a.action)){
 pcbSaved=await eda.pcb_Document.save();
 if(pcbSaved!==true)throw Error("PCB save");
}
const after=await read();
const silk=await readSilk();
const lines=await readLines();
const outline=await readOutline();
const pcbList=await eda.pcb_Net.getNetlist("JLCEDA");
const detail=[];
for(const c of after){
 for(const pin of await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.id)){
  detail.push({ref:c.ref,id:pin.getState_PrimitiveId(),number:pin.getState_PadNumber(),layer:pin.getState_Layer(),
   center:[pin.getState_X(),pin.getState_Y()],net:pin.getState_Net(),shape:pin.getState_Pad(),
   rotation:pin.getState_Rotation(),expansion:pin.getState_SolderMaskAndPasteMaskExpansion()});
 }
}
const drc=await eda.pcb_Drc.check(true,false,true);
const pcbStrict=await eda.pcb_Drc.check(true,false,false);
const ratlines=await eda.pcb_Document.getRatlines({limit:500});
if(a.action==="capture"){
 const fields=['Designator','Manufacturer Part','Footprint','Name','Supplier Part','Add into BOM','EMR_Fitted','EMR_Revision'];
 const columns=['No.','Quantity',...fields].map((property,i)=>({property,group:property==='Designator'?'Yes':'No',orderWeight:20-i}));
 await collect("default",await eda.pcb_ManufactureData.getBomFile("default","csv"));
 await collect("bom",await eda.pcb_ManufactureData.getBomFile("bom","csv",undefined,undefined,['No.','Quantity'],fields,columns));
 await collect("pnp",await eda.pcb_ManufactureData.getPickAndPlaceFile("pnp.csv","csv","mm"));
 await collect("mil",await eda.pcb_ManufactureData.getPickAndPlaceFile("mil.csv","csv","mil"));
 await collect("gerber",await eda.pcb_ManufactureData.getGerberFile("gerber.zip",false,"mm",
   {integerNumber:4,decimalNumber:5},{metallicDrillingInformation:false,nonMetallicDrillingInformation:false,drillTable:false,flyingProbeTestingFile:false}));
}
const notes=(await eda.pcb_PrimitiveString.getAll()).map(t=>({id:t.getState_PrimitiveId(),layer:t.getState_Layer(),text:t.getState_Text(),x:t.getState_X(),y:t.getState_Y(),angle:t.getState_Rotation(),height:t.getState_FontSize(),width:t.getState_LineWidth(),align:t.getState_AlignMode(),locked:t.getState_PrimitiveLock()}));
const marks=(await eda.pcb_PrimitiveArc.getAll()).map(l=>({id:l.getState_PrimitiveId(),layer:l.getState_Layer(),width:l.getState_LineWidth(),start:[l.getState_StartX(),l.getState_StartY()],end:[l.getState_EndX(),l.getState_EndY()],angle:l.getState_ArcAngle(),locked:l.getState_PrimitiveLock()}));
const viaCount=(await eda.pcb_PrimitiveVia.getAll()).length;
return {...stage,pcbStrict,notes,marks,viaCount,pcbSaved,paste,placement,after,silk,lines,outline,pcbList,detail,drc,ratlines,files};
