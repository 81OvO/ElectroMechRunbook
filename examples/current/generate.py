"""Rebuild both synthetic coupons in memory. Running this script checks the shipped bytes."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo


def _plot(side, pads, holes, tracks):
    def dot(x, y):
        return f"X{x*100000}Y{y*100000}"

    rows = [f"G04 Layer: {side}*", "%FSLAX45Y45*%", "%MOMM*%",
            "%ADD10R,0.2X0.2*%", "%ADD11C,0.1*%", "%ADD12C,0.4*%", "D10*"]
    rows.extend(dot(x, y) + "D03*" for x, y in pads)
    rows += ["G04 Via Start*", "D12*"]
    rows.extend(dot(x, 2) + "D03*" for x in holes)
    rows += ["G04 Via End*", "D11*"]
    for start, end, y in tracks:
        rows += [dot(start, y) + "D02*", dot(end, y) + "D01*"]
    return "\n".join(rows + ["M02*", ""])


def artwork(count, broken=False):
    """Two rails, rectangular 0.2 mm pads and plated 0.2 mm bores. No EDA input."""
    end = 4
    xs = list(range(1, count + 1))
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        def emit(name, text):
            info = ZipInfo(name)
            info.create_system = 0
            z.writestr(info, text.encode("ascii"))

        emit("top.GTL", _plot("TOP", [(0,0), (end,0), (0,2)], xs, [(0,end,0), (0,3,2)]))
        emit("bottom.GBL", _plot("BOTTOM", [(end,2)], xs, [] if broken else [(1,end,2)]))
        for kind in ("PTH_Through", "PTH_Through_Via"):
            points = "".join(f"X{x}.00000Y2.00000\n" for x in xs)
            emit(f"Drill_{kind}.DRL", f";Layer: {kind}\n;TYPE=PLATED\nM48\nMETRIC,LZ,0000.00000\n"
                 f"T01C0.20000\n%\nG05\nG90\nT01\n{points}M30\n")
    return buf.getvalue()


def _json(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def samples():
    """Produce byte-identical ZIP, manifest and current-v1 input triples."""
    for n, name in ((3, "three"), (2, "two")):
        raw = artwork(n)
        yield f"synthetic-{n}.zip", raw
        identity = dict(board="ParallelCoupon", revision=f"SYNTHETIC-{n}",
                        archive_sha256=sha256(raw).hexdigest())
        manifest = _json(dict(schema="current-fixture-v1", **identity, via_count=n, units="mm"))
        yield name + ".json", manifest
        rows = [dict(id=f"v{i}", xy_mm=[i+1,2], span=[1,2]) for i in range(n)]
        sidecar = dict(schema="current-v1", **identity, proof_sha256=sha256(manifest).hexdigest(),
                       units=dict(length="mm", current="mA", voltage="uV",
                                  resistance="uohm", temperature="degC"),
                       loop="rail", supply=dict(net="PLAIN", pads=["J.1","J.2"]),
                       bundle=dict(path="return", at="J.3", bus_layers=[2],
                                   assume_equipotential=True, vias=rows),
                       temperature_degC=40, resistance_source="合成孔束算例的给定工作温度与阻值",
                       limit_source="合成孔束算例的给定限值", load_mA=2000, budget_uV=20000,
                       common_uohm={"supply": 2000, "return": 2000, "contacts": 2000},
                       via_uohm={row["id"]: 2000 for row in rows}, limit_each_mA=1400, drop_one=True)
        sidecar["return"] = dict(net="VIA_RAIL", pads=["J.3","J.4"])
        yield ("pass" if n == 3 else "two-open") + ".json", _json(sidecar)
        if n == 2:
            yield "unequal.json", _json(dict(sidecar, via_uohm={"v0": 1000, "v1": 4000}))
            yield "unknown.json", _json(dict(sidecar, via_uohm={"v0": 2000}))
            yield "invalid.json", _json(dict(sidecar, via_uohm={"v0": 0, "v1": 2000}))


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    for name, data in samples():
        if (root / name).read_bytes() != data:
            raise SystemExit("合成样例与重建结果不符，" + name)
        print(sha256(data).hexdigest(), name)
