"""在临时 B 副本上注入可追溯的合成故障，用真实 inspect 命令检查拒收和恢复。"""

import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"
CASES = ("placement", "paste", "silk", "mixed", "copper", "near", "strict", "ratline")
DRC = {"code": "SYNTHETIC_DRC", "message": "模拟严格报项，仅用于复现"}
WIRE = {"net": "SCL", "message": "模拟未连接，仅用于复现"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(folder):
    return {p.relative_to(folder): digest(p) for p in folder.rglob("*") if p.is_file()}


def once(data, old, new):
    require(data.count(old) == 1, f"示例格式变化，找不到唯一的 {old!r}")
    return data.replace(old, new)


def change_plot(data, case):
    """仅针对随包照度样例的公制 4.5 格式。保持其余图层逐字节不变。"""
    require(b"%FSLAX45Y45*%" in data and b"%MOMM*%" in data, "Gerber 单位或格点变化")
    if case == "paste":
        with ZipFile(EXAMPLES / "M/native/gerber.zip") as full:
            name, = [n for n in full.namelist() if n.endswith(".GTP")]
            source = full.read(name)
        # 仅在 B 故障副本追加 M 的 R1/R2 四次闪光。保留 B 的导出头、
        # D10 至 D12 光圈及原始绘制指令，整层混批另由 CAM_MIX 拒绝。
        tool = b"R,0.9X0.8*%\n"
        windows = (b"G01X625000Y750000D03*\nG01X455000Y750000D03*\n"
                   b"G01X1175000Y750000D03*\nG01X1345000Y750000D03*\n")
        require(b"%ADD11" + tool in source and source.count(b"G54D11*\n" + windows + b"G54D12*") == 1,
                "M 的上拉电阻膏窗或光圈已变化")
        require(b"%ADD13" not in data and all(row not in data for row in windows.splitlines()),
                "B 的 D13 已占用或原始残膏对照不再成立")
        data = once(data, b"G75*", b"%ADD13" + tool + b"G75*")
        return once(data, b"G04 Pad End*", b"G54D13*\n" + windows + b"G04 Pad End*")
    if case == "silk":
        # 在 U1 第 1 脚画一笔 0.14 mm 顶丝印，同时穿过阻焊和膏窗。
        require(b"%ADD10C,0.14*%" in data, "丝印笔宽变化")
        end = b"G04 Text End*"
        return once(data, end, b"G54D10*\nG01X690000Y1100000D02*\nG01X728000Y1100000D01*\n" + end)
    require(b"%ADD14C,0.35*%" in data, "铜线宽度变化")
    if case == "copper":
        # 删除 J1.1 的末段，同时桥接 J1.2 和 J1.3。仅数铜岛会漏掉此例。
        data = once(data, b"G01X646000Y320000D01*\n", b"")
        segment = b"G01X900000Y320000D02*\nG01X1154000Y320000D01*\n"
    else:
        # 与原竖线偏离一个绘图格点，即 0.00001 mm。
        require(b"G01X836500Y1005000D01*" in data, "参考竖线缺失")
        segment = b"G01X836501Y1100000D02*\nG01X836501Y1005000D01*\n"
    end = b"G04 Track End*"
    return once(data, end, b"G54D14*\n" + segment + end)


def change_archive(path, case):
    suffix = {"paste": ".GTP", "silk": ".GTO", "copper": ".GTL", "near": ".GTL"}[case]
    output = io.BytesIO()
    with ZipFile(path) as source, ZipFile(output, "w") as target:
        name, = [n for n in source.namelist() if n.endswith(suffix)]
        for item in source.infolist():
            data = source.read(item)
            if item.filename == name:
                edited = change_plot(data, case)
                require(edited != data, f"案例未改变 {name}")
                data = edited
            target.writestr(item, data)
    path.write_bytes(output.getvalue())


def save(path, obj):
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def inject(folder, case):
    native = folder / "native"
    if case == "mixed":
        # 单独验证来源绑定。其余案例同步模拟摘要，考查数据本身。
        shutil.copyfile(EXAMPLES / "A/native/gerber.zip", native / "gerber.zip")
        return

    log = native / "readback.json"
    receipt = native / "proof.json"
    rb = json.loads(log.read_bytes())
    proof = json.loads(receipt.read_bytes())
    if case in ("strict", "ratline"):
        fields = ({"pcbStrict": False, "drc": [DRC]} if case == "strict" else
                  {"ratlines": {"items": [WIRE], "hasMore": False, "total": 1}})
        rb.update(fields)
        proof["reopen"].update(fields)
    else:
        if case == "placement":
            changed = native / "pnp.csv"
            text = changed.read_bytes().decode("utf-16")
            # 改动 U1 的 Mid X，保留 Ref X、单位、引号、换行、BOM 和其余列。
            row, = [s for s in text.splitlines() if s.startswith('"U1"\t')]
            fields = row.split("\t")
            require(text.splitlines()[0].split("\t")[3] == "Mid X" and fields[3] == '"9mm"',
                    "示例坐标表格式变化")
            fields[3] = '"10mm"'
            changed.write_bytes(b"\xff\xfe" + once(text, row, "\t".join(fields)).encode("utf-16le"))
        else:
            changed = native / "gerber.zip"
            change_archive(changed, case)
        row, = [f for f in rb["files"] if f["key"] == changed.stem]
        row.update(size=changed.stat().st_size, sha256=digest(changed), prefix=changed.read_bytes()[:8].hex())
        proof["files"][changed.name] = row["sha256"]
    save(log, rb)
    proof["files"]["readback.json"] = digest(log)
    spec = folder / "inspect.json"
    manifest = json.loads(spec.read_bytes())
    require(manifest["proof_sha256"] == digest(receipt), "原始样例索引与证据不符")
    save(receipt, proof)
    manifest["proof_sha256"] = digest(receipt)
    save(spec, manifest)


def inspect(folder, expected):
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "emr.py", "inspect", str(folder / "inspect.json"), "--full"],
        cwd=ROOT, capture_output=True, timeout=90, encoding="utf-8")
    require(not proc.stderr, f"inspect 写入错误流，{proc.stderr[:500]}")
    reply = json.loads(proc.stdout)
    require(proc.returncode == expected and reply.get("命令") == "inspect",
            f"inspect 预期退出 {expected}，实际 {proc.returncode}，{proc.stdout[:400]}")
    require(reply["status"] in (("fail",) if expected else ("pass", "warn")),
            f"inspect 判定异常，{reply['status']}")
    require(not reply.get("errors"), f"检查内部出错，{reply.get('errors')}")
    return proc.returncode, reply["stages"]


def check_clean(stages):
    # 恢复时也核对工艺和连通，防止单独一个“通过”掩盖少跑了某项。
    expected = {
        "intake": {"save_count": 0, "reopen_count": 0, "ratlines": 0,
                   "save_sch_count": 0, "reopen_sch_count": 0, "save_ratlines": 0},
        "metal": {"multi": 4, "connected": 4, "opens": 0, "shorts": 0, "overlaps": 0},
        "assembly": {"paste_windows": 6, "dnp_refs": 2, "dnp_paste_windows": 0,
                     "silk_mask_windows": 0, "silk_paste_windows": 0},
    }
    for stage, counts in expected.items():
        for key, value in counts.items():
            require(stages[stage]["summary"][key] == value, f"B 对照样例不符，{stage}.{key}")


def check_failure(stages, case):
    stage = {"silk": "assembly", "paste": "assembly", "near": "metal",
             "copper": "metal"}.get(case, "intake")
    report = stages[stage]
    require(report["status"] == "fail", f"{stage} 未拦截 {case}")
    codes = {item["code"] for item in report["findings"]}
    msg = json.dumps(report["findings"], ensure_ascii=False)
    expected = {
        "placement": {"INTAKE_PNP"}, "mixed": {"INTAKE_DIGEST", "INTAKE_EXPORT", "INTAKE_CAM"},
        "strict": {"PCB_STRICT"}, "ratline": {"RATLINES"},
        "paste": {"DNP_PASTE"}, "silk": {"silk_mask", "silk_paste"},
        "copper": {"open", "short"}, "near": {"METAL_TRACK_NEAR", "extra_track"},
    }[case]
    require(expected <= codes, f"{case} 拒绝原因不符，{msg[:500]}")
    intake_codes = {i["code"] for i in stages["intake"]["findings"]}
    require(intake_codes == (expected if stage == "intake" else set()),
            f"{case} 输入核验结果与预期有差异，{sorted(intake_codes)}")

    if case == "placement":
        require("U1" in msg and "Mid X" in msg, "未指出 U1 贴装坐标不符")
        evidence = {"reason": report["findings"][0]["message"]}
    elif case == "mixed":
        require("gerber.zip" in msg, f"未定位到 gerber.zip 混包，{msg[:300]}")
        evidence = {"reasons": [f["message"] for f in report["findings"]]}
    elif case in ("strict", "ratline"):
        original = report["raw_drc"]
        key, value = ("drc", [DRC]) if case == "strict" else (
            "ratlines", {"items": [WIRE], "hasMore": False, "total": 1})
        require(original["reopen"][key] == value and original["save"][key] != value,
                "首存和重开原报缺失或混用")
        require(stages["metal"]["summary"]["connected"] == 4 and
                stages["assembly"]["summary"]["paste_windows"] == 6, "未继续几何核验")
        evidence = {key: original["reopen"][key]}
    else:
        targets = {
            "paste": {"dnp_paste_refs": 2, "dnp_paste_windows": 4, "paste_windows": 10},
            "silk": {"silk_mask_windows": 1, "silk_paste_windows": 1},
            "copper": {"opens": 1, "shorts": 1, "raw_tracks": 37},
            "near": {"near_overlaps": 1, "raw_tracks": 38},
        }[case]
        evidence = {k: report["summary"][k] for k in targets}
        require(evidence == targets, f"{case} 未命中指定缺陷，实测 {evidence}")
        if case == "paste":
            windows = {f["ref"]: f["windows"] for f in report["findings"] if f["code"] == "DNP_PASTE"}
            require(windows == {"R1": 2, "R2": 2}, f"残膏定位不符，{windows}")
            evidence["windows_by_ref"] = windows
        elif case == "silk":
            areas = {f["code"]: f["area_mm2"] for f in report["findings"] if f.get("pads") == ["U1.1"]}
            require(areas.keys() == expected and min(areas.values()) > 0, "丝印未落在 U1 第 1 脚")
            evidence["overlap_mm2"] = areas
        elif case == "copper":
            opened, = [f["net"] for f in report["findings"] if f["code"] == "open"]
            shorted, = [f["nets"] for f in report["findings"] if f["code"] == "short"]
            require(opened == "SCL" and set(shorted) == {"V33", "GND"}, "断短位置不符")
            evidence.update(open_net=opened, shorted_nets=shorted)
        else:
            sample, = [f["sample"] for f in report["findings"] if f["code"] == "METAL_TRACK_NEAR"]
            offset = round(sample["max_offset_mm"], 8)
            require(offset == 0.00001, "近重叠间距不符")
            evidence["max_offset_mm"] = offset
    return {"stage": stage, "codes": sorted(codes), "evidence": evidence}


def exercise(case, original):
    with tempfile.TemporaryDirectory(prefix="emr-") as tmp:
        folder = Path(tmp) / "B"
        shutil.copytree(EXAMPLES / "B", folder)
        inject(folder, case)
        changed = snapshot(folder)
        require(changed != original, "没有注入故障")
        rejected, stages = inspect(folder, 1)
        bad = check_failure(stages, case)
        require(snapshot(folder) == changed, "检查时输入发生变化")
        # 逐件从干净样例回填，随后在同一临时目录再次运行相同命令。
        for name in original:
            if original[name] != changed[name]:
                shutil.copyfile(EXAMPLES / "B" / name, folder / name)
        require(snapshot(folder) == original, "未能逐字节恢复 B")
        restored, clean = inspect(folder, 0)
        check_clean(clean)
        require(snapshot(folder) == original, "复验时输入发生变化")
        return {"case": case, "rejected_exit": rejected, **bad, "restored_exit": restored}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, help="只复现一种故障，默认运行全部")
    selected = parser.parse_args().case
    results = []
    case = "baseline"
    try:
        original = snapshot(EXAMPLES / "B")
        baseline, clean = inspect(EXAMPLES / "B", 0)
        check_clean(clean)
        for case in (selected,) if selected else CASES:
            results.append(exercise(case, original))
        require(snapshot(EXAMPLES / "B") == original, "源样例在复现期间发生变化")
    except (OSError, BadZipFile, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "fail", "case": case, "error": str(exc),
                          "completed": results}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"status": "pass", "baseline_exit": baseline, "cases": results},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
