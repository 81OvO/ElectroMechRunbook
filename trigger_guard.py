"""Read-only change guard for the closed Trigger A revision chain."""
from math import dist
from guard import _fields, _numbers, _require, _hashes
from exports import _files, _json, _Mismatch
from trigger import LOCKS, DNP, PARENTS, receipt, verify

MOVE = {"LINE/D4.2:0","LINE/J4.1:0","LINE/J4.3:0","VIA/D4.2","VIA/J4.1","VIA/J4.3",
        "STRING/D4","STRING/J4", *(f"LINE/SOUTH:{i}" for i in range(4))}
HAND = {"LINE/HAND_1:0","LINE/HAND_1:1"}


def validate(request):
    _fields(request, "parent target move fixture_j4_mm")
    _require(request["parent"] in ("AP","AM") and PARENTS.get(request["target"]) == request["parent"],
             "四层改版必须为直接父子版")
    _require(isinstance(request["move"],dict) and _numbers(request["fixture_j4_mm"],2)
             and all(isinstance(k,str) and _numbers(v,2) for k,v in request["move"].items()),
             "位移与治具坐标须为毫米数对")


def model(root, project, case):
    try:
        files, proof, digest = _files(root.parent)
    except _Mismatch as exc:
        raise ValueError(str(exc)) from exc
    _require(proof["case"]==case and receipt(case)["project"] == _hashes(project),
             "原生工程与登记版本不符")
    check = verify(files,proof,digest)
    _require(check["对账判定"]=="通过" and check["严格判定"]=="通过", "原生图板或同版实导不符")
    rb = _json(files["readback.json"])
    return dict(version=case, layers=check["layers"], proof=proof, rb=rb, check=check,
                plan=_json(files["plan.json"]))


def compare(models, request, details, summary, fail):
    a,b = models["baseline"],models["candidate"]
    old,new = a["rb"],b["rb"]
    p,q = a["plan"],b["plan"]
    moving = a["version"] == "AP"
    expected = {"J4":[3,0],"D4":[3,0]} if moving else {}
    if b["proof"]["parent_project"] != a["proof"]["reopen"]["project"]:
        fail("TRIGGER_PARENT","原件来源不是登记父版")
    if b["check"]["判定"]!="通过":
        fail("TRIGGER_ASSEMBLY","候选实装或禁印未通过", issues=b["check"]["issues"])
    if request["move"].keys() & LOCKS:
        fail("LOCK_CONFLICT", "请求移动第一路锁定件", refs=sorted(request["move"].keys() & LOCKS))
    if request["move"] != expected:
        fail("MOVE_SCOPE", "位移请求超出约定", expected=expected, request=request["move"])
    for field in ("board","active","info","pageInfo"):
        if old[field]["uuid"] != new[field]["uuid"]:
            fail("TRIGGER_ID","板组、板、图或页标识变化",field=field)
    states = [{v["ref"]:v for v in rb["after"]} for rb in (old,new)]
    moved, removed, changed = {}, [], []
    for ref,x in states[0].items():
        y = states[1][ref]
        delta = [round((y["position"][i]-x["position"][i])*.0254,5) for i in (1,2)]
        if any(delta):
            moved[ref]=delta
        if x["bom"] and not y["bom"]:
            removed.append(ref)
        if x["id"]!=y["id"] or x["locked"] is not y["locked"] or x.get("mpn")!=y.get("mpn") or x["position"][3]!=y["position"][3] or x["padNets"]!=y["padNets"]:
            changed.append(ref)
        if ref in LOCKS and (x!=y or not x["locked"]):
            fail("LOCK_DRIFT","锁定器件变化",ref=ref)
    if moved!=expected or set(removed)!=(set() if moving else DNP) or changed:
        fail("TRIGGER_COMPONENTS","器件移动、撤装、标识或网络变化超出约定",moved=moved,removed=removed,changed=changed)
    position = q["pads"]["J4.2"]["center"]
    fixture = request["fixture_j4_mm"]
    offset = dist(position,fixture)
    if offset > 1e-9:
        fail("FIXTURE_MISALIGN", "治具中心与 J4.2 不符，旧治具禁用",
             fixture_mm=fixture, target_mm=position, offset_mm=offset)
    locked = {k for k,obj in p["objects"].items() if obj["lock"]}
    if not HAND <= locked:
        fail("HAND_UNLOCKED","第一路手调段未全锁")
    def native(rb):
        return {r["id"]:r for group in ("lines","vias","notes","outline") for r in rb[group]}
    before,after = native(old),native(new)
    def same(k):
        uid=old["mapping"].get(k)
        return uid and uid==new["mapping"].get(k) and before.get(uid)==after.get(uid) and p["objects"][k]==q["objects"][k]
    delta = sorted(k for k in p["objects"].keys()|q["objects"].keys() if not same(k))
    disturbed = sorted(locked.intersection(delta))
    if disturbed:
        fail("HAND_OR_LOCK_DRIFT","锁定图元或手调段发生变化",objects=disturbed)
    if set(delta)!=(MOVE if moving else set()):
        fail("TRIGGER_SCOPE","改动超出接口、保护件和局部线孔范围",objects=delta)
    if old["planeEnd"]["borders"]!=new["planeEnd"]["borders"] or (
            not moving and old["planeEnd"]!=new["planeEnd"]):
        fail("TRIGGER_PLANE","铺铜边界或减装版地铜变化")
    details.update(moved=moved,removed=removed,changed_objects=delta,locked=sorted(locked),disturbed=disturbed,
                   manual={k:old["mapping"][k] for k in sorted(HAND)},fixture_offset_mm=offset)
    summary.update(locked_count=len(LOCKS)+len(locked),manual_count=len(HAND),
                   unauthorized_locked_changes=len(disturbed),
                   warning="J4 已东移 3 mm，禁用原治具。仅核中心登记，夹具与探针未实测。")

