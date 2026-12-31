"""Offline sample orchestration. Never invoke EDA, a browser, or supply live."""
from html import escape
import json
from pathlib import Path
from types import SimpleNamespace

EX = Path(__file__).resolve().parent / "examples"
PROBES = {
    "layout": ("正常装配", []),
    "port": ("移口", [("OPENING", "J1"), ("PLUG", "J1")]),
    "lid": ("撞盖", [("HEIGHT", "C1"), ("HEIGHT", "L1")]),
    "hole": ("偏孔", [("MOUNT", "H1")]),
}


def _save(path, obj):
    with path.open("x", encoding="utf-8") as fp:
        json.dump(obj, fp, ensure_ascii=False, indent=2, allow_nan=False)
    return path


def _supply(out, fault):
    from supply_detail import normalize
    import supply_import
    from supply_estimate import summarize

    # Synthetic v1.1.31 productVO. Never persist the online adapter's live provenance.
    tiers = [dict(startPurchasedNumber=a, endPurchasedNumber=b, productPrice=c)
             for a, b, c in [(1, 17, "1.20"), (18, 29, "0.25"), (30, -1, "0.20")]]
    item = dict(productCode="C000999811", productModel="SYN-43", encapsulationModel="SOT-33",
                stockNumber=17 if fault else 60, productUnit="个", minOrderQuantity=17,
                theRatio=6, productPriceList=tiers)
    text = json.dumps(dict(result=dict(productVO=item)))
    q = normalize(dict(content=[dict(type="text", text=text)]), item["productCode"], 3,
                  "2026-01-01T00:00:00+00:00")
    if q.get("quote_source") != "readonly_tiers":
        raise ValueError("未取得连续的只读阶梯")
    quote = dict(lcsc=q["lcsc"], mpn=q["mpn"], market="domestic", store="立创商城",
                 source_status="snapshot", currency="CNY", state="quote", quoted_on=q["quoted_on"],
                 moq=q["moq"], pack=q["pack"], available=q["available"], 备注="离线合成 readonly_tiers",
                 tiers_yuan=[[t["startPurchasedNumber"], t["productPrice"]] for t in q["tiers"]])
    path = _save(out / "synthetic.json", [quote])
    draft = out / "draft.json"
    imported = supply_import.run(SimpleNamespace(input=path, source_status=None, quoted_on=None,
                                                output=draft, plan=None))
    _save(out / "supply.json", imported)
    estimate, code = summarize(json.loads(draft.read_bytes()), q["requested"])
    _save(out / "plan.json", estimate)
    return {k: q[k] for k in ("buy_qty", "available", "shortfall", "unit_price", "quote_source")}, estimate, code


def _probe_ok(report, expected):
    got = [(i["code"], i["ref"]) for i in report["issues"]]
    return (report["status"] == ("error" if expected else "pass")
            and all(i["severity"] == "error" for i in report["issues"])
            and sorted(got) == sorted(expected))


def _page(out, name, note, **paths):
    import interactive
    args = SimpleNamespace(svg=[], output=[out / (name + ".html")],
                           **{k: [v] for k, v in paths.items()})
    return interactive.run(args, demo_note=note)[1]


def _fault(out):
    import circuit
    folder = EX / "circuit"
    text = (folder / "bom.csv").read_text(encoding="utf-8")
    bom = out / "fault.csv"
    with bom.open("x", encoding="utf-8") as fp:
        fp.write(text.replace("16V", "2.5V", 1))
    result = circuit.run(folder / "JLCEDA.net", bom, 5.0)
    path = _save(out / "fault.json", result)
    _page(out, "fault", "独立电路反例 · C17 耐压改为 2.5 V", circuit=path)
    return result


def run(args):
    try:
        import numpy
        import shapely
    except ImportError as exc:
        raise ValueError("demo 需要 requirements-geometry.txt 所列几何库，请先离线安装并去掉 -S") from exc
    import circuit
    import mech
    from emrgeo.general import review

    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("演示输出目录非空，请另选 --out 保留上次证据")
    boards, probes, unexpected = {}, {}, []
    for name in (("beam", "A", "B", "Rev") if args.case == "all" else ("beam",)):
        root = EX / "blueprints" / "results" / name / "native"
        geo = review(SimpleNamespace(action="inspect", input=root, full=False))
        labels = {"pass": "通过", "fail": "未通过", "unknown": "未核完"}
        geo.update(命令="inspect", 检查结果=labels[geo["status"]])
        net = circuit.run(root / "JLCEDA.net", root / "bom.csv", 5.0)
        boards[name] = dict(inspect=geo["status"], circuit=net["status"])
        extra = {}
        valid = set(boards[name].values()) == {"pass"}
        if name == "beam":
            fit = mech.run(root / "project" / "project.eprj3", EX / "active" / "case.json")
            extra["mech"] = _save(out / "beam-mech.json", fit)
            boards[name]["mech"] = fit["status"]
            valid = (valid and fit["status"] == "warn" and
                     [(i["code"], i["ref"], i["severity"]) for i in fit["issues"]]
                     == [("NATIVE", "PCB", "warn")])
        note = name + " · 制造和电路同目录复算，滑块为独立固定价假设"
        if name != "beam":
            note += " · ⚠️ 机电和柱禁布区铺铜须另查。"
        code = _page(out, name, note,
                     inspect=_save(out / (name + "-inspect.json"), geo),
                     circuit=_save(out / (name + "-circuit.json"), net),
                     after=root, pricing=EX / "active" / "pricing.json", **extra)
        if (code or not valid or not geo["summary"].get("native")
                or name == "beam" and geo["summary"].get("paste_B") != 4):
            unexpected.append(name)
    for key, (title, expected) in PROBES.items():
        folder = EX / "mech"
        report = mech.run(folder / (key + ".json"), folder / "case.json")
        code = _page(out, key, "独立板壳样例 · " + title, mech=_save(out / (key + ".json"), report))
        probes[key] = report["issues"]
        if not _probe_ok(report, expected) or code != int(bool(expected)):
            unexpected.append(key)
    stock, estimate, rc = _supply(out, args.with_faults)
    if (rc != int(args.with_faults) or stock["shortfall"] != int(args.with_faults)
            or stock["buy_qty"] != 18 or stock["unit_price"] != "0.25"
            or (estimate["单套净用"], estimate["首批参考小计"]) !=
            ((None, None) if args.with_faults else ("0.25", "4.50"))):
        unexpected.append("plan")
    fault = _fault(out) if args.with_faults else None
    if fault and (not _probe_ok(fault, [("UNDERVOLTAGE", "C17")])
                  or fault["issues"][0].get("rated_v") != 2.5
                  or fault["issues"][0].get("rail_v") != 5):
        unexpected.append("fault")
    code = 1 if unexpected or args.with_faults else 0
    verdict = "结果异常，请核查" if unexpected else "注入故障已拦截" if code else "演示完成"
    summary = dict(命令="demo", 检查结果=verdict, index=str(out / "index.html"), boards=boards,
                   mech={k: [i["ref"] + "/" + i["code"] for i in v] for k, v in probes.items()},
                   synthetic=stock, 单套净用=estimate["单套净用"], 首批参考小计=estimate["首批参考小计"],
                   faults=fault["issues"] if fault else [], unexpected=unexpected, release=False)
    _save(out / "summary.json", summary)
    with (out / "index.html").open("x", encoding="utf-8") as fp:
        fp.write(_index(summary, probes, estimate))
    return summary, code


def _index(summary, probes, estimate):
    bad = summary["unexpected"]
    stock = summary["synthetic"]
    cards = []
    for name, results in summary["boards"].items():
        icon = "❌ 异常" if name in bad else "✅ 制造和电路通过"
        fit = ""
        if name == "beam":
            if name not in bad:
                icon = "⚠️ 铜边待核"
            fit = f'<p><a href="beam-mech.json">同版板壳 {results["mech"]}</a> · 异形焊盘需复核实际铜边</p>'
        else:
            fit = "<p>⚠️ 本页只复算制造和电路，机电和柱禁布区铺铜须另查。</p>"
        cards.append(f"""<article><b>{icon} · {name}</b>
<a class="open" href="{name}.html">打开双面工作台 →</a>
<a href="{name}-inspect.json">制造几何 {results['inspect']}</a>　·　
<a href="{name}-circuit.json">电路 {results['circuit']}</a>{fit}</article>""")
    probes_html = []
    for key, issues in probes.items():
        label = "❌ 异常" if key in bad else "❌ 预期拦截" if issues else "✅ 通过"
        detail = "<br>".join(escape(i["ref"] + " · " + i["message"]) for i in issues)
        probes_html.append(f"""<article><b>{label}</b><h3><a href="{key}.html">{PROBES[key][0]} →</a></h3>
{detail or '核对开口、盖高与螺柱'}<p><a href="{key}.json">原始报项</a></p></article>""")
    fault = ""
    if summary["faults"] or "fault" in bad:
        info = "结果异常，核对原报" if "fault" in bad else "C17 耐压 2.5 V，低于 5 V 电源轨"
        fault = f'<p>❌ 独立电路注错　<a href="fault.html">{info} →</a> · <a href="fault.json">原报</a></p>'
    notice = " · ".join(bad)
    net, first = estimate["单套净用"], estimate["首批参考小计"]
    amount = f"单套净用 ¥{net}　首批材料 ¥{first}" if first else "货款待补核"
    sign = "❌ 库存不足" if stock["shortfall"] else "⚠️ 仅参考"
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>离线演示总览 · ElectroMechRunbook</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f1f5f5;color:#16333d;font:16px/1.6 system-ui,sans-serif}}
main,.intro{{max-width:1160px;margin:auto;padding:24px 4vw}}header{{background:#102d3a;color:white}}
header small{{color:#aae7df;letter-spacing:.08em}}h1,h2,h3,p{{margin:0}}h1{{font-size:28px}}
h2{{font-size:19px;margin:22px 0 9px}}p{{margin-top:8px}}a{{color:#005c73;text-underline-offset:3px}}
section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,215px),1fr));gap:12px}}
article{{background:white;padding:16px;border-radius:10px;border:1px solid #cfdddd;font-size:14px}}
.open{{display:block;width:fit-content;background:#00675f;color:white;padding:7px 14px;border-radius:6px;
text-decoration:none;font-weight:bold;margin:10px 0}}h3{{margin:6px 0}}footer{{margin-top:20px;font-size:14px}}
</style></head><body>
<header><div class="intro"><small>ElectroMechRunbook　/　OFFLINE</small>
<h1>{summary['检查结果']}　{notice}</h1>✅ 检查通过　 ⚠️ 参考待核　 ❌ 拦截或异常</div></header>
<main><h2>01　从制造文件回看电路</h2>
<section>{''.join(cards)}</section>
<p>beam 切到底面，开关“底锡膏”查看 ESD1、ESD2 各两窗。底面按顶视对齐，滑块另用固定价。</p>{fault}
<h2>02　同一套壳，三种改动 · 独立合成样例</h2><section>{''.join(probes_html)}</section>
<h2>03　起订和整包如何改变支出</h2><article><b>{sign} · 国内立创 v1.1.31 合成数据 · {amount}</b>
<p>3 套各用 1 件，起订 17 件，每 6 件一组，需购 {stock['buy_qty']} 件。
模拟库存 {stock['available']} 件，短缺 {stock['shortfall']} 件。18 件起每件 ¥{stock['unit_price']}。</p>
<p><a href="synthetic.json">合成阶梯</a> · <a href="supply.json">报价导入</a> · <a href="plan.json">试算明细</a>
　仅计该单料，未含运费、板费、装配与工装。未经受理，未核真实库存或到货。</p></article>
<footer><a href="summary.json">完整摘要</a> · 三类干涉对照和单料试算均独立于上方电路板。禁止据此采购、制造或上电。</footer>
</main></body></html>"""
