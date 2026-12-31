"""Build two original geometry coupons. No CAD tools or installed packages needed."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo

BOARDS = ("reed", "quartz")
FAULTS = ("clean", "open", "short", "silk", "paste", "lock", "return")


def locks(board):
    ref, start, end = {
        "reed": ("LS7", [4, 6], [15, 6]),
        "quartz": ("IO34", [14, 4], [14, 21]),
    }[board]
    return {"refs": [ref], "tracks": [{"layer": 1, "start": start, "end": end}],
            "allow": [], "contacts": [{"ref": ref, "pin": "1", "max_mm": 0.1}]}


def xy(p):
    return "X%dY%d" % tuple(round(v * 1_000_000) for v in p)


def draw(a, b, tool=10):
    return [f"D{tool}*", xy(a) + "D02*", xy(b) + "D01*"]


def flash(p, tool):
    return [f"D{tool}*", xy(p) + "D03*"]


def frame(w, h, margin):
    a, b = w - margin, h - margin
    corners = [(margin, margin), (a, margin), (a, b), (margin, b), (margin, margin)]
    return ["D10*", xy(corners[0]) + "D02*", *(xy(p) + "D01*" for p in corners[1:])]


def build(root, board="reed", fault="clean"):
    """Write one independent directory into a new or empty destination."""
    if board not in BOARDS or fault not in FAULTS:
        raise ValueError((board, fault))
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise FileExistsError(root)

    four = board == "quartz"
    if four:
        width, height, mid, pitch = 24, 42, 21, 4
        refs, nets = ("IO34", "RX18", "CB53"), ("PHASE_B", "AGND")
        def point(s, t):
            return (14 - t, s)
    else:
        width, height, mid, pitch = 30, 17, 15, 3
        refs, nets = ("LS7", "PX2", "RN8"), ("REED_Q", "GND")
        def point(s, t):
            return (s, 6 + t)

    def write(name, lines):
        (root / name).write_bytes(("\n".join(lines) + "\n").encode("ascii"))

    def layer(ext, function, objects):
        # Quartz relies on attributes alone. Reed also has conventional suffixes.
        name = f"plot-{ext.lower()}.gbr" if four else f"sensor.{ext}"
        write(name, ["%FSLAX46Y46*%", "%MOMM*%", f"%TF.FileFunction,{function}*%",
                     "%ADD10C,0.25*%", "%ADD11C,1.00*%", "%ADD12C,0.80*%",
                     "%ADD13C,1.15*%", "%ADD14C,0.90*%", "%ADD15C,1.20*%",
                     "%LPD*%", "G01*", *objects, "M02*"])

    # Local longitudinal coordinates. Two fitted devices straddle a layer
    # transition. The optional shunt shares both traces on one side.
    positions = (4 + (1 if fault == "lock" else 0), 2 * mid - 4, mid + (6 if four else -5))
    sides = ("Top", "Bottom", "Bottom" if four else "Top")
    vias = (point(mid, 0), point(mid, 5 if fault == "return" else 1.6))
    # Pad order defines electrical pin numbers. Add a separately routed
    # timing link to the four-layer design, with a diagonal dogleg on L1.
    parts = [(ref, side, i != 2, [(net, point(s, j * pitch)) for j, net in enumerate(nets)])
             for i, (ref, side, s) in enumerate(zip(refs, sides, positions))]
    if four:
        parts[0][3].append(("QSYNC", (6, positions[0])))
        parts.append(("PN16", "Top", True, [("QSYNC", (4, 17)), ("AGND", (8, 17))]))
    terminals = {}
    bom = ["Designator,DNP,Value,Footprint"]
    pnp = ["Designator,X,Y,Side,Rotation"]
    pads = ["Ref,Pin,Net,X,Y,Side,Type"]
    netlist = ["PROTEL NETLIST 2.0"]
    for ref, side, fitted, pins in parts:
        footprint = f"LINK-{len(pins)}-{pitch}"
        bom.append(f"{ref},{int(not fitted)},Coupler,{footprint}")
        netlist.extend(["[", "DESIGNATOR", ref, "FOOTPRINT", footprint, "PARTTYPE",
                        "Coupler", "Add into BOM", "yes" if fitted else "no", "*", "]"])
        if fitted:
            x, y = (sum(values) / len(pins) for values in zip(*(p for net, p in pins)))
            angle = 270 if ref == "PN16" else (90 if four else 0)
            pnp.append(f"{ref},{x},{y},{side},{angle}")
        for pin, (net, (x, y)) in enumerate(pins, 1):
            pads.append(f"{ref},{pin},{net},{x},{y},{side},SMD")
            terminals.setdefault(net, []).append(f"{ref}-{pin}")
    for net, names in terminals.items():
        netlist.extend(["(", net, *names, ")"])
    for j, net in enumerate(nets):
        x, y = vias[j]
        pads.append(f"V{j+1},1,{net},{x},{y},Through,VIA")
    write("BOM.csv", bom)
    write("PnP.csv", pnp)
    write("Protel2.net", netlist)
    if not four:
        write("pads.csv", pads)
    write("PTH.drl", ["M48", "METRIC,TZ", "T01C0.300", "%", "G90", "T01",
                      *(f"X{x:.3f}Y{y:.3f}" for x, y in vias), "M30"])
    layer("GKO", "Profile,NP", frame(width, height, 0))
    if four:
        for n in (2, 3):
            layer(f"G{n}", f"Copper,L{n},Inr", [f"%TO.N,{nets[1]}*%", "G36*",
                  *frame(width, height, 1), "G37*", "%TD*%", "%LPC*%",
                  *flash(vias[0], 15), "%LPD*%"])

    for i, (side, prefix, face) in enumerate((("Top", "GT", "Top"), ("Bottom", "GB", "Bot"))):
        copper, mask, paste = [], [], []
        for ref, location, fitted, pins in parts:
            if location != side:
                continue
            for pin, (net, p) in enumerate(pins, 1):
                copper.extend([f"%TO.N,{net}*%", f"%TO.P,{ref},{pin}*%", *flash(p, 11), "%TD*%"])
                mask.extend(flash(p, 13))
                if fitted or (fault == "paste" and pin == 1):
                    paste.extend(flash(p, 14))
        if four and not i:
            path = [(6, positions[0]), (6, 9), (4, 11), (4, 17)]
            copper.append("%TO.N,QSYNC*%")
            for a, b in zip(path, path[1:]):
                copper.extend(draw(a, b))
            copper.extend(["%TD*%", "%TO.N,AGND*%", *draw((8, 17), (10, 17)), "%TD*%"])
        for j, net in enumerate(nets):
            start = point(positions[i], j * pitch)
            end = point(mid, j * pitch)
            copper.extend([f"%TO.N,{net}*%", *flash(vias[j], 12)])
            if not i and not j and fault == "open":
                copper.extend(draw(start, point(6, 0)) + draw(point(8, 0), end))
            else:
                copper.extend(draw(start, end))
            if j:
                copper.extend(draw(end, vias[j]))
            copper.append("%TD*%")
        if not i and fault == "short":
            copper.extend(draw(point(7, 0), point(7, pitch)))
        silk = draw(point(3, -2), point(6, -2))
        if fault == "silk" and i == int(four):
            silk.extend(draw(point(positions[i] - 1, 0), point(positions[i] + 1, 0)))
        number = 1 if not i else (4 if four else 2)
        layer(prefix + "L", f"Copper,L{number},{face}", copper)
        layer(prefix + "S", f"Soldermask,{face}", mask)
        layer(prefix + "P", f"Paste,{face}", paste)
        layer(prefix + "O", f"Legend,{face}", silk)
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new output directory")
    out = parser.parse_args().out
    out.mkdir(parents=True)
    for board in BOARDS:
        base = out / board
        base.mkdir()
        (base / "locks.json").write_bytes((json.dumps(locks(board), indent=2) + "\n").encode())
        for fault in FAULTS:
            directory = build(base / fault, board, fault)
            with ZipFile(base / (fault + ".zip"), "x") as archive:
                for file in sorted(directory.iterdir()):
                    archive.writestr(ZipInfo(file.name), file.read_bytes())


if __name__ == "__main__":
    main()
