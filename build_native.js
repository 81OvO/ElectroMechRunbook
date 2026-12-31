// Async body for lceda-pro invoke. All user data stays in JSON.
const a=__CLI__.args, plan=a.plan, build=a.action==="build", edit=a.action==="revise";
const must=(ok,key)=>{if(!ok)throw Error(key);return ok};
const id=o=>o.getState_PrimitiveId(), mil=x=>x/0.0254;
const files={}, library={}, sch=[], pcb=[], routes={};
const collect=async(key,file)=>{
  must(file?.size,"empty "+key);
  files[key]=Array.from(new Uint8Array(await file.arrayBuffer()));
};
must(await eda.dmt_Project.waitForReady(a.project,15000),"project timeout");
const project=(await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const boards=await eda.dmt_Board.getAllBoardsInfo();
must(project && boards.length===1,"expected one board");
const board=await eda.dmt_Board.getBoardInfo(boards[0].name);
const info=await eda.dmt_Schematic.getSchematicInfo(board.schematic.uuid);
must(board.parentProjectUuid===project && info.page.length===1,"expected one sheet");
async function tab(uuid){
  const t=await eda.dmt_EditorControl.openDocument(uuid);
  must(t===uuid+"@"+project && await eda.dmt_EditorControl.waitForDocumentReady(t,15000),"wrong document");
}
await tab(info.page[0].uuid);
const devices=new Map();
const props=(c,i)=>({designator:c.ref,uniqueId:"emr"+(i+1),addIntoBom:true,
                     otherProperty:{EMR_Fitted:"yes"}});
if(build){
  must((plan.frame ?? "blank")==="blank","unsupported frame");
  for(const [i,c] of plan.parts.entries()){
    if(!devices.has(c.lcsc)){
      const d=must(await eda.lib_Device.getByLcscIds(c.lcsc),"no library "+c.lcsc);
      must(d.uuid && d.libraryUuid && d.symbolUuid && d.footprintUuid &&
           d.otherProperty["Supplier Part"]===c.lcsc,"incomplete library "+c.lcsc);
      devices.set(c.lcsc,d);
      library[c.lcsc]={device:d.uuid,library:d.libraryUuid,symbol:d.symbolUuid,
                       footprint:d.footprintUuid,model:d.name,value:d.otherProperty.Value};
    }
    const x=180+250*(i%4),y=200+180*Math.floor(i/4);
    const part=must(await eda.sch_PrimitiveComponent.create(devices.get(c.lcsc),x,y),c.ref);
    must(await eda.sch_PrimitiveComponent.modify(id(part),props(c,i)),"set "+c.ref);
    const pins=await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id(part));
    must(pins.length===Object.keys(c.nets).length,"pin count "+c.ref);
    must(new Set(pins.map(p=>String(p.getState_PinNumber()))).size===pins.length,"duplicate pin "+c.ref);
    for(const p of pins){
      const angle=p.getState_Rotation()*Math.PI/180, x=p.getState_X(), y=p.getState_Y();
      const pin=String(p.getState_PinNumber());
      must(Object.hasOwn(c.nets,pin),"unknown pin "+c.ref+"."+pin);
      const net=c.nets[pin];
      if(c.terminals)must(c.terminals[pin].name===String(p.getState_PinName()) &&
        c.terminals[pin].net===net,"terminal mismatch "+c.ref+"."+pin);
      must(await eda.sch_PrimitiveWire.create([x,y,x+40*Math.round(Math.cos(angle)),y+40*Math.round(Math.sin(angle))],net),"wire "+net);
    }
  }
}
const dnp={addIntoBom:false,otherProperty:{EMR_Fitted:"no"}};
for(const p of await eda.sch_PrimitiveComponent.getAll("part")){
  const ref=p.getState_Designator();
  if(edit && plan.dnp.includes(ref))must(await eda.sch_PrimitiveComponent.modify(id(p),dnp),"DNP schematic "+ref);
}
if(build||edit)must(await eda.sch_Document.save(),"sheet save");
must((await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:15000}))?.ok,"sheet sync");
for(const p of await eda.sch_PrimitiveComponent.getAll("part"))
  sch.push({ref:p.getState_Designator(),device:p.getState_Component(),symbol:p.getState_Symbol(),
            footprint:p.getState_Footprint(),bom:p.getState_AddIntoBom(),uid:p.getState_UniqueId()});
const schDrc=await eda.sch_Drc.check(true,false,true);
const schStrict=await eda.sch_Drc.check(true,false,false);
if(build && (schStrict!==true || schDrc.length))
  throw Error("schematic review before import "+JSON.stringify({schDrc,schStrict}));
for(const k of ["JLCEDA","Protel2"])
  await collect(k+".net",await eda.sch_ManufactureData.getNetlistFile("nets",k));
await tab(board.pcb.uuid);
must((await eda.dmt_Pcb.getCurrentPcbInfo()).uuid===board.pcb.uuid,"PCB not active");
if(build){
  if(plan.layers!==2)must(await eda.pcb_Layer.setTheNumberOfCopperLayers(plan.layers),"layer count");
  const [w,h]=plan.size.map(mil),r=mil(plan.radius);
  const poly=eda.pcb_MathPolygon.createPolygon(["R",0,h,w,h,0,r]);
  must(await eda.pcb_PrimitivePolyline.create("",11,poly,6,false),"outline");
  for(const [x,y,d] of plan.holes.map(row=>row.map(mil)))
    must(await eda.pcb_PrimitivePad.create(12,"",x,y,0,["ELLIPSE",d,d],"",["ROUND",d],0,0,0,false,0),"hole");
  // Explicit terminal tables allow deterministic placement and pin assignment
  // even where the editor's bulk ECO import cannot complete headlessly.
  const direct=plan.parts.every(c=>c.terminals);
  if(!direct)must(await eda.pcb_Document.importChanges(undefined,true),"import schematic");
  const synced=direct?[]:await eda.pcb_PrimitiveComponent.getAll();
  for(const [i,c] of plan.parts.entries()){
    const [x,y]=c.at.map(mil);
    const comp=must(direct?await eda.pcb_PrimitiveComponent.create(devices.get(c.lcsc),c.layer,x,y,c.angle)
                          :synced.find(p=>p.getState_Designator()===c.ref),c.ref);
    must(await eda.pcb_PrimitiveComponent.modify(id(comp),direct?props(c,i):{layer:c.layer,x,y,rotation:c.angle}),"place "+c.ref);
    if(direct){
      const pads=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id(comp));
      must(pads.length===Object.keys(c.nets).length,"pad count "+c.ref);
      for(const pad of pads){
        const key=String(pad.getState_PadNumber());
        must(Object.hasOwn(c.nets,key),"unknown pad "+key);
        must(await eda.pcb_PrimitivePad.modify(id(pad),{net:c.nets[key]}),"pad net "+c.ref+"."+key);
      }
    }
    for(const v of await eda.pcb_PrimitiveAttribute.getAll(id(comp)))
      if(v.getState_ValueVisible()||v.getState_KeyVisible())
        must(await eda.pcb_PrimitiveAttribute.modify(id(v),{valueVisible:false,keyVisible:false}),"attribute");
    if(plan.locks.refs.includes(c.ref))must(await eda.pcb_PrimitiveComponent.modify(id(comp),{primitiveLock:true}),"lock");
  }
  // Reconcile editor-only channel properties after the footprint/pad bindings
  // are in place. Do not accept the import return flag as proof of agreement.
  if(direct)must(await eda.pcb_Document.importChanges(undefined,true),"synchronize schematic");
  for(const v of plan.vias)
    must(await eda.pcb_PrimitiveVia.create(v.net,...v.at.map(mil),mil(v.hole),mil(v.diameter)),"via");
  for(const line of plan.tracks){
    const obj=await eda.pcb_PrimitiveLine.create(line.net,line.layer,...line.start.map(mil),...line.end.map(mil),
                                              mil(line.width),plan.locks.tracks.includes(line.id));
    routes[line.id]=id(must(obj,"trace "+line.id));
  }
  for(const p of plan.pours){
    const m=mil(p.inset);
    const cut=mil(p.cornerCut ?? 0);
    // Only remove the lower-left and upper-right squares from the pour.
    const path=eda.pcb_MathPolygon.createPolygon(cut ?
      [m,cut,"L",m,h-m,w-cut,h-m,w-cut,h-cut,w-m,h-cut,w-m,m,cut,m,cut,cut,m,cut] :
      [m,m,"L",m,h-m,w-m,h-m,w-m,m,m,m]);
    must(await eda.pcb_PrimitivePour.create(p.net,p.layer,path,"solid",false,p.name,0,mil(p.width),false),"plane");
  }
}
if(a.action==="sync"){
  must(await eda.pcb_Document.importChanges(undefined,true),"sync channels after frame removal");
  must(await eda.pcb_Document.save(),"save channel updates");
}
if(edit){
  const parts=await eda.pcb_PrimitiveComponent.getAll();
  for(const ref of [...Object.keys(plan.move),...plan.dnp]){
    const p=must(parts.find(p=>p.getState_Designator()===ref),"unknown "+ref);
    must(!p.getState_PrimitiveLock(),"locked "+ref);
    if(plan.move[ref]){
      const [x,y]=plan.move[ref].map(mil);
      must(await eda.pcb_PrimitiveComponent.modify(id(p),{x,y}),"move "+ref);
    }
    if(plan.dnp.includes(ref)){
      must(p.getState_Layer()===1,"DNP top only");
      must(await eda.pcb_PrimitiveComponent.modify(id(p),dnp),"remove "+ref);
    }
  }
  const lines=await eda.pcb_PrimitiveLine.getAll();
  for(const [key,l] of Object.entries(plan.reroute)){
    const p=must(lines.find(x=>id(x)===key),"line "+key);
    must(!p.getState_PrimitiveLock(),"locked line");
    const [startX,startY,endX,endY]=l.flat().map(mil);
    must(await eda.pcb_PrimitiveLine.modify(key,{startX,startY,endX,endY}),"reroute");
  }
}
let rebuilt=null;
if(build||edit){
  rebuilt=build && !plan.pours.length ? [] :
    (await eda.pcb_PrimitivePour.rebuildAllCopperRegions()).map(id);
  must(await eda.pcb_Document.save(),"PCB save");
}
for(const p of await eda.pcb_PrimitiveComponent.getAll()){
  const pads=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id(p));
  pcb.push({ref:p.getState_Designator(),id:id(p),uid:p.getState_UniqueId(),device:p.getState_Component(),footprint:p.getState_Footprint(),
            bom:p.getState_AddIntoBom(),at:[p.getState_X(),p.getState_Y()],layer:p.getState_Layer(),locked:p.getState_PrimitiveLock(),
            pins:pads.map(q=>[q.getState_PadNumber(),q.getState_Net(),q.getState_X(),q.getState_Y(),q.getState_SolderMaskAndPasteMaskExpansion()])});
}
const layers=await eda.pcb_Layer.getAllLayers();
const lines=(await eda.pcb_PrimitiveLine.getAll()).map(p=>({id:id(p),locked:p.getState_PrimitiveLock(),
  net:p.getState_Net(),layer:p.getState_Layer(),start:[p.getState_StartX(),p.getState_StartY()],end:[p.getState_EndX(),p.getState_EndY()],width:p.getState_LineWidth()}));
const regions=(await eda.pcb_PrimitivePoured.getAll()).map(p=>[id(p),p.getState_Layer(),p.getState_PourFills().length]);
if((build||edit)&&await eda.pcb_Document.getCalculatingRatlineStatus()==="active")await eda.pcb_Document.startCalculatingRatline();
const drc=await eda.pcb_Drc.check(true,false,true);
const pcbStrict=await eda.pcb_Drc.check(true,false,false);
const ratlines=await eda.pcb_Document.getRatlines({limit:500});
{
  const f=["Designator","Manufacturer Part","Footprint","Name","Supplier Part","Add into BOM","EMR_Fitted","Value"];
  const columns=["No.","Quantity",...f].map((property,i)=>({property,group:property==="Designator"?"Yes":"No",orderWeight:20-i}));
  await collect("default.csv",await eda.pcb_ManufactureData.getBomFile("default","csv"));
  await collect("bom.csv",await eda.pcb_ManufactureData.getBomFile("bom","csv",undefined,undefined,["No.","Quantity"],f,columns));
  await collect("pnp.csv",await eda.pcb_ManufactureData.getPickAndPlaceFile("pnp.csv","csv","mm"));
  await collect("mil.csv",await eda.pcb_ManufactureData.getPickAndPlaceFile("mil.csv","csv","mil"));
  await collect("gerber.zip",await eda.pcb_ManufactureData.getGerberFile("gerber.zip",false,"mm",
    {integerNumber:4,decimalNumber:5},{metallicDrillingInformation:true,nonMetallicDrillingInformation:true,drillTable:true,flyingProbeTestingFile:true}));
}
return {library,sch,pcb,lines,routes,rebuilt,regions,layers,schDrc,schStrict,drc,pcbStrict,ratlines,files};
