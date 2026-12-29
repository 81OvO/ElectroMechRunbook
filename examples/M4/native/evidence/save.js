// Substituted at preparation time. The capture script contains no document writes.
const a = __CLI__.args;
const expect = (test, text) => { if (!test) throw Error(text); };
const refs = rows => rows.map(row=>row.ref).sort().join(",");
const byRef = (x, y) => x.ref.localeCompare(y.ref);
const initial = await eda.dmt_Project.getReadyState(a.project);
const ready = await eda.dmt_Project.waitForReady(a.project,15000);
expect(ready && a.action==="save" && ["M4","M6"].includes(a.title),"target readiness");
const project = (await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const boards = await eda.dmt_Board.getAllBoardsInfo();
expect(project && pcbs?.length===1 && pcbs[0].uuid===a.pcb && pcbs[0].name===a.title &&
  pcbs[0].parentProjectUuid===project && boards?.length===1 && boards[0].uuid===a.board &&
  boards[0].name===a.title,"wrong project or board");
const boardName = boards[0].name;
const board = await eda.dmt_Board.getBoardInfo(boardName);
const info = await eda.dmt_Schematic.getSchematicInfo(a.sch);
expect(board?.schematic?.uuid===a.sch && board?.pcb?.uuid===a.pcb && board.parentProjectUuid===project &&
  info?.parentProjectUuid===project && info.page?.length===1 && info.page[0].uuid===a.page &&
  info.page[0].parentSchematicUuid===a.sch, "unbound board");
const select = async uuid => {
  const id = await eda.dmt_EditorControl.openDocument(uuid);
  expect(id===uuid+"@"+project && await eda.dmt_EditorControl.waitForDocumentReady(id,15000),"wrong document");
  return id;
};
const pcbHere = async () => {
  const item = await eda.dmt_Pcb.getCurrentPcbInfo();
  expect(item?.parentProjectUuid===project && item.uuid===a.pcb && item.parentBoardName===boardName &&
    item.name===a.title,"wrong active PCB");
  return item;
};
const pageHere = async () => {
  const item = await eda.dmt_Schematic.getCurrentSchematicPageInfo();
  expect(item?.uuid===a.page && item.parentSchematicUuid===a.sch &&
    (await eda.dmt_Project.getCurrentProjectInfo())?.uuid===project,"wrong active sheet");
  return item;
};
const tab = await select(a.pcb);
const current = await pcbHere();
const pageTab = await select(a.page);
const pageInfo = await pageHere();
const settle = async () => {
  const r = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:15000});
  expect(r?.ok,"SCH consistency "+JSON.stringify(r));
  return r;
};
const stable = await settle();
let schSaved = null, pcbSaved = null, imported = null;
const files = [];
async function collect(key,f) {
  expect(f?.size>0,"missing export "+key);
  files.push({key,name:f.name,type:f.type,size:f.size,data:Array.from(new Uint8Array(await f.arrayBuffer()))});
}
const sheetParts = await eda.sch_PrimitiveComponent.getAll("part");
const isBoundary = ref => /^XISO[0-9]{3}$/.test(ref);
expect(refs(sheetParts.map(c=>({ref:c.getState_Designator()})).filter(c=>!isBoundary(c.ref)))===a.refs,"sheet bill");
await pageHere();
schSaved=await eda.sch_Document.save();
expect(schSaved===true,"SCH save");
const settled = await settle();
const details = [], boundaries=[];
for (const c of await eda.sch_PrimitiveComponent.getAll("part")) {
  const id=c.getState_PrimitiveId();
  const pins=await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id);
  const group=isBoundary(c.getState_Designator())?boundaries:details;
  group.push({ref:c.getState_Designator(),id,mpn:c.getState_ManufacturerId(),supplier:c.getState_SupplierId(),
    bom:c.getState_AddIntoBom(),pcb:c.getState_AddIntoPcb(),unique:c.getState_UniqueId(),sym:c.getState_Symbol(),
    fp:c.getState_Footprint(),other:c.getState_OtherProperty(),position:[c.getState_X(),c.getState_Y()],
    pins:pins.map(p=>({number:p.getState_PinNumber(),name:p.getState_PinName(),x:p.getState_X(),y:p.getState_Y(),
       angle:p.getState_Rotation(),noConnect:p.getState_NoConnected()}))});
}
details.sort(byRef);
boundaries.sort(byRef);
const isolation = (await eda.sch_PrimitiveComponent.getAll("netport")).map(c=>({
  id:c.getState_PrimitiveId(),name:c.getState_Name(),net:c.getState_Net(),kind:c.getState_ComponentType(),
  x:c.getState_X(),y:c.getState_Y(),bom:c.getState_AddIntoBom(),pcb:c.getState_AddIntoPcb()}))
  .sort((x,y)=>x.id.localeCompare(y.id));
const wires = (await eda.sch_PrimitiveWire.getAll()).map(w=>({
  id:w.getState_PrimitiveId(),line:w.getState_Line(),net:w.getState_Net()}));
const schDrc = await eda.sch_Drc.check(true,false,true);
const schStrict = await eda.sch_Drc.check(true,false,false);
const sheetNetlist = await eda.sch_Netlist.getNetlist("JLCEDA");
if (a.action==="capture") {
  await pageHere();
  for(const k of ["JLCEDA","Protel2"]) await collect(k,await eda.sch_ManufactureData.getNetlistFile("nets",k));
}
expect(await eda.dmt_EditorControl.activateDocument(tab),"PCB activation");
const active=await pcbHere();
const pcbParts=await eda.pcb_PrimitiveComponent.getAll();
expect(refs(pcbParts.map(c=>({ref:c.getState_Designator()})))===a.refs,"PCB bill");
await pcbHere();
imported=await eda.pcb_Document.importChanges(undefined,true);
if(imported!==true) return {failure:"netlist sync",schSaved,pcbSaved,imported,details,boundaries,isolation,wires,schDrc,schStrict,sheetNetlist,files:[]};
await pcbHere();
pcbSaved=await eda.pcb_Document.save();
expect(pcbSaved===true,"PCB save");
const after=[], detail=[], silk=[], orientation=[];
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const id=c.getState_PrimitiveId(), ref=c.getState_Designator(), pads=c.getState_Pads();
  after.push({id,ref,name:c.getState_Name(),mpn:c.getState_ManufacturerId(),supplier:c.getState_SupplierId(),
    bom:c.getState_AddIntoBom(),locked:c.getState_PrimitiveLock(),device:c.getState_Component()?.uuid,
    fp:c.getState_Footprint()?.uuid,pads:pads.map(p=>p.padNumber),padNets:pads.map(p=>({padNumber:p.padNumber,net:p.net})),
    position:[c.getState_Layer(),c.getState_X(),c.getState_Y(),c.getState_Rotation()],other:c.getState_OtherProperty()});
  for (const pin of await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id)) {
    detail.push({ref,id:pin.getState_PrimitiveId(),number:pin.getState_PadNumber(),layer:pin.getState_Layer(),
      center:[pin.getState_X(),pin.getState_Y()],net:pin.getState_Net(),shape:pin.getState_Pad(),
      rotation:pin.getState_Rotation(),expansion:pin.getState_SolderMaskAndPasteMaskExpansion()});
  }
  const properties=await eda.pcb_PrimitiveAttribute.getAll(id);
  for (const a of properties.filter(o=>o.getState_Key()==="EMR_BallOne")) {
    orientation.push({ref,id:a.getState_PrimitiveId(),text:a.getState_Value(),visible:a.getState_ValueVisible(),
      x:a.getState_X(),y:a.getState_Y(),rotation:a.getState_Rotation(),align:a.getState_AlignMode(),
      height:a.getState_FontSize(),width:a.getState_LineWidth(),layer:a.getState_Layer()});
  }
  const attrs=properties.filter(o=>o.getState_Key()==="Designator");
  expect(attrs.length===1,"designator "+ref);
  const v=attrs[0];
  silk.push({ref,id:v.getState_PrimitiveId(),text:v.getState_Value(),visible:v.getState_ValueVisible(),
    x:v.getState_X(),y:v.getState_Y(),rotation:v.getState_Rotation(),align:v.getState_AlignMode(),
    height:v.getState_FontSize(),width:v.getState_LineWidth(),layer:v.getState_Layer(),locked:v.getState_PrimitiveLock()});
}
after.sort(byRef);
silk.sort(byRef);
const pcbList = await eda.pcb_Net.getNetlist("JLCEDA");
const lines = (await eda.pcb_PrimitiveLine.getAll()).map(l=>({
  id:l.getState_PrimitiveId(),net:l.getState_Net(),layer:l.getState_Layer(),width:l.getState_LineWidth(),
  start:[l.getState_StartX(),l.getState_StartY()],end:[l.getState_EndX(),l.getState_EndY()],locked:l.getState_PrimitiveLock()}));
const outline = (await eda.pcb_PrimitivePolyline.getAll()).map(p=>({
  id:p.getState_PrimitiveId(),layer:p.getState_Layer(),net:p.getState_Net(),points:p.getState_Polygon().getSource(),
  width:p.getState_LineWidth(),locked:p.getState_PrimitiveLock()}));
const all = await eda.pcb_Layer.getAllLayers();
const layers=all.filter(l=>l.type==="SIGNAL" && l.layerStatus===1);
const signalStates=all.filter(l=>l.type==="SIGNAL").map(l=>[l.id,l.layerStatus]);
const stackup = await eda.pcb_Layer.getStackup();
const copper = (await eda.pcb_PrimitiveFill.getAll()).map(f=>({
  id:f.getState_PrimitiveId(),net:f.getState_Net(),layer:f.getState_Layer(),
  points:f.getState_ComplexPolygon().getSource(),fillMode:f.getState_FillMode(),
  width:f.getState_LineWidth(),locked:f.getState_PrimitiveLock()}));
const vias=[];
for (const v of await eda.pcb_PrimitiveVia.getAll()) {
  const adjacent=(await v.getAdjacentPrimitives()).map(t=>({
    id:t.getState_PrimitiveId(),net:t.getState_Net(),layer:t.getState_Layer()}));
  vias.push({id:v.getState_PrimitiveId(),net:v.getState_Net(),x:v.getState_X(),y:v.getState_Y(),
    holeDiameter:v.getState_HoleDiameter(),diameter:v.getState_Diameter(),viaType:v.getState_ViaType(),
    blind:v.getState_DesignRuleBlindViaName(),locked:v.getState_PrimitiveLock(),adjacent});
}
const marks = (await eda.pcb_PrimitiveArc.getAll()).map(t=>t.getState_PrimitiveId());
const notes = (await eda.pcb_PrimitiveString.getAll()).map(t=>t.getState_PrimitiveId());
const drc = await eda.pcb_Drc.check(true,false,true);
const pcbStrict = await eda.pcb_Drc.check(true,false,false);
const ratlines = await eda.pcb_Document.getRatlines({limit:500});
if (a.action==="capture") {
  await pcbHere();
  const fields=["Designator","Manufacturer Part","Footprint","Name","Supplier Part","Add into BOM","EMR_Fitted","EMR_Revision","Value"];
  const columns=["No.","Quantity",...fields].map((property,i)=>({property,group:property==="Designator"?"Yes":"No",orderWeight:20-i}));
  await collect("default",await eda.pcb_ManufactureData.getBomFile("default","csv"));
  await collect("bom",await eda.pcb_ManufactureData.getBomFile("bom","csv",undefined,undefined,["No.","Quantity"],fields,columns));
  await collect("pnp",await eda.pcb_ManufactureData.getPickAndPlaceFile("pnp.csv","csv","mm"));
  await collect("mil",await eda.pcb_ManufactureData.getPickAndPlaceFile("mil.csv","csv","mil"));
  await collect("gerber",await eda.pcb_ManufactureData.getGerberFile("gerber.zip",false,"mm",
    {integerNumber:4,decimalNumber:5},{metallicDrillingInformation:true,nonMetallicDrillingInformation:true,
      drillTable:true,flyingProbeTestingFile:true}));
}
await pcbHere();
return {initial,ready,project,tab,current,boardName,board,info,pageTab,pageInfo,active,stable,settled,
  schSaved,pcbSaved,imported,details,boundaries,isolation,wires,schDrc,schStrict,sheetNetlist,after,detail,silk,orientation,pcbList,lines,outline,layers,signalStates,
  stackup,copper,vias,viaCount:vias.length,marks,notes,drc,pcbStrict,ratlines,files,plan_sha256:a.plan_sha256,revision:a.title};
