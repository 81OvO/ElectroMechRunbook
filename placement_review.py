"""Read-only reconciliation of the two raw placement tables for a revision."""
import csv
import hashlib
import io
import json
from pathlib import Path

from build_eda import require, strict


def index(rows, key):
    result = {}
    for row in rows:
        ref = row[key]
        require(ref and ref == ref.strip() and ref not in result, "位号空缺或重复")
        result[ref] = row
    return result


def review(root):
    """Return fitted centres for review only. Do not generate a machine job."""
    snapshot = json.loads((root/"reopen.json").read_bytes())
    require(strict(snapshot), "重开未通过严检")
    pcb = index(snapshot["pcb"], "ref")
    sch = index(snapshot["sch"], "ref")
    require(pcb and pcb.keys() == sch.keys(), "图板位号不一致")
    fitted = set()
    hashes = {}
    for ref, part in pcb.items():
        symbol = sch[ref]
        require(part["uid"] and part["uid"] == symbol["uid"] and
                type(part["bom"]) is bool and part["bom"] is symbol["bom"],
                "图板实装或关联不一致 " + ref)
        if part["bom"]:
            fitted.add(ref)

    def checked(name):
        raw = (root/"native"/name).read_bytes()
        hashes[name] = hashlib.sha256(raw).hexdigest()
        require(hashes[name] == snapshot["sha256"][name], "导出摘要变化 " + name)
        return raw

    def read(name):
        raw = checked(name)
        reader = csv.DictReader(io.StringIO(raw.decode("utf-16")), delimiter="\t", strict=True)
        keys = reader.fieldnames
        require(keys and len(set(keys)) == len(keys), "列名重复或缺失")
        rows = index(reader, "Designator")
        require(all(None not in row and None not in row.values() for row in rows.values()),
                "表格列数异常")
        return rows

    net = json.loads(checked("JLCEDA.net"))["components"]
    require(net.keys() == index(snapshot["pcb"], "uid").keys() ==
            index(snapshot["sch"], "uid").keys(), "图板或网表唯一标识不符")
    bom = read("bom.csv")
    mm = read("pnp.csv")
    mil = read("mil.csv")
    require(set(bom) == fitted and pcb.keys() == mm.keys() == mil.keys(), "实装或原始坐标位号不符")
    centres = {}
    for ref, part in pcb.items():
        symbol = sch[ref]
        footprint = symbol["footprint"]["name"]
        device = symbol["device"]["name"]
        props = net[part["uid"]]["props"]
        state = "yes" if ref in fitted else "no"
        require(props["Designator"] == ref and props["Unique ID"] == part["uid"] and
                props["Device"] == symbol["device"]["uuid"] and
                props["Footprint"] == symbol["footprint"]["uuid"] == part["footprint"]["uuid"] and
                props["Add into BOM"] == props["EMR_Fitted"] == state, "网表实装或关联不符 " + ref)
        if ref in fitted:
            item = bom[ref]
            require(item["Quantity"] == "1" and item["EMR_Fitted"] == item["Add into BOM"] == "yes"
                    and item["Manufacturer Part"] == props["Manufacturer Part"]
                    and item["Supplier Part"] == props["Supplier Part"] and item["Footprint"] == footprint,
                    "实装 BOM 不符 " + ref)
        face = {1: "T", 2: "B"}[part["layer"]]
        for row, unit, scale, tolerance in ((mm[ref], "mm", 1, .00051),
                                            (mil[ref], "mil", .0254, .00128)):
            require(row["Layer"] == face and row["Footprint"] == footprint and row["Device"] == device,
                    "贴装属性不符 " + ref)
            for axis, actual in zip(("Mid X", "Mid Y"), part["at"], strict=True):
                value = row[axis]
                require(value.endswith(unit) and
                        abs(float(value[:-len(unit)]) * scale - actual * .0254) <= tolerance,
                        "贴装中心不符 " + ref)
        if ref in fitted:
            centres[ref] = dict(layer=face, x=mm[ref]["Mid X"], y=mm[ref]["Mid Y"])
    return dict(release=False, scope="仅核实装中心和板面，未核角度、机台原点或工装",
                fitted=centres, excluded=sorted(pcb.keys()-fitted), sha256=hashes)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    try:
        print(json.dumps(review(parser.parse_args().root), ensure_ascii=False, indent=2))
    except (ValueError, OSError, TypeError, KeyError, csv.Error) as exc:
        parser.error(str(exc))
