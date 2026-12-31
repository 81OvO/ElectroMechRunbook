"""Offline, hash-pinned review UI. No JavaScript is derived from a report."""
from base64 import b64encode
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from xml.etree.ElementTree import ParseError

import report
from report import _need, _show, _string, _read, _unique
from interactive_view import overlay

LEVEL = {"通过":"pass", "警告":"warn", "未核完":"error", "未通过":"error"}
BADGE = {"pass":"✅ 已通过", "warn":"⚠️ 参考提示与待人工核对", "error":"❌ 硬阻断事故"}


def _one(args, name):
    paths = getattr(args, name, None)
    if paths:
        if len(paths) != 1:
            raise ValueError("--" + name + " 只接受一个输入")
        return paths[0]


def _load(raw):
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    json.dumps(obj, allow_nan=False, ensure_ascii=False).encode()
    return obj


def _generic(name, d):
    # General-board inspect/guard/compare use the newer single-summary schema.
    _need(d["命令"] == name and d["release"] is False and _string(d["scope"]))
    summary, issues = d["summary"], d["issues"]
    _need(isinstance(issues, list) and isinstance(summary, dict))
    for issue in issues:
        _need(_string(issue["code"]) and issue["status"] in ("unknown","fail"))
    status = "fail" if any(i["status"] == "fail" for i in issues) else "unknown" if issues else "pass"
    _need(d["complete"] is (not any(i["status"] == "unknown" for i in issues)))
    _need(status == d["status"] and report._LABEL[status] == d["检查结果"])
    if name == "inspect":
        for key in ("layers","pads","holes","tracks","fitted"):
            _need(type(summary[key]) is int and summary[key] >= 0)
            if status == "pass" and key in ("layers","pads"):
                _need(summary[key] >= (2 if key == "layers" else 1))
        _need(isinstance(summary["native"],bool) and isinstance(summary["limits_mm"],dict))
    else:
        delta = summary["changes"]
        _need(all(isinstance(delta[k],list) for k in ("refs","tracks","other")))
        if name == "guard":
            _need(type(summary["old_fixture_disabled"]) is bool and isinstance(summary["contacts"],list))
            _need(summary["old_fixture_disabled"] == any(i["code"] == "FIXTURE_DISABLED" for i in issues))
        else:
            for side in ("parent","child"):
                child = d[side]
                _generic("inspect", {**child, "命令":"inspect","检查结果":report._LABEL[child["status"]]})
            _need(issues == d["child"]["issues"] + [dict(i,revision="parent") for i in d["parent"]["issues"]])
    # Render scalars only. Never insert untrusted markup.
    return report._table(["项目", "实读"], [[k,v] for k,v in summary.items() if type(v) in (int,float,bool)])


def _section(name, path):
    raw = _read(path)
    d = _load(raw)
    _need(isinstance(d,dict))
    digest = sha256(raw).hexdigest()
    if (name in ("inspect","compare","guard") and "complete" in d and
            not {"schema","stages","rollback","before","after"} & d.keys()):
        body = _generic(name, d)
        html = f'<h3>{report._TITLES[name]} · {d["检查结果"]}</h3>{body}<pre>{digest}</pre>'
    else:
        _, html, _ = report._section(name, path)
        _need(digest in html)
    return d, html


def _prices(p):
    _need(isinstance(p,dict) and set(p) == {"items","boards","boardFee","assembly","fixed","count"})
    def integer(v, low, high):
        _need(type(v) is int and low <= v <= high)
    integer(p["count"],1,500)
    integer(p["boards"],1,100000)
    for k in ("boardFee","assembly","fixed"):
        integer(p[k],0,100000000)
    _need(type(p["items"]) is list and 1 <= len(p["items"]) <= 1000)
    for row in p["items"]:
        _need(type(row) is list and len(row)==5)
        for i,v in enumerate(row):
            integer(v,0 if i==4 else 1,100000 if i else 1000)
    return p


def _plan_prices(d):
    if not d:
        return None
    try:
        p = dict(count=d["实装套数"], boards=d["打板片数"], boardFee=d["板费"],
                 assembly=0, fixed=d["运费合计"]+d["装配费"]+d.get("工装等费用",0),
                 items=[[i["每套件数"],i["单价"],i["起订"],i["整包件数"],i["实点"]-i["预留"]]
                        for i in d["用料"]])
        return _prices(p)
    except (TypeError, ValueError, KeyError):
        return None


def _sliders(p, custom):
    if not p:
        return "<p>缺完整单价或批量参数，未试算。请提供 --pricing 或带逐料价格的 --plan。</p>"
    model = escape(json.dumps(_prices(p), separators=(",",":")))
    source = "独立试算参数" if custom else "沿用计划选价，装配费按本批固定"
    return f"""<div id="pricing" data-model="{model}">
    <label class="slider">目标实装<input id="count" type="range" min="1" max="500" value="{p['count']}"><output id="countLabel"></output></label>
    <label class="slider">假设良率<input id="yield" type="range" min="10" max="100" value="100"><output id="yieldLabel"></output></label>
    <div class="metrics" aria-live="polite"><span>预计投装<b id="need"></b></span>
    <span>单套净用<b id="net"></b></span><span>含损耗每套<b id="effective"></b></span>
    <span>含板首批<b id="first"></b></span></div></div>
    <p>{source} · 目标除以良率向上取整。按库存、起订与整包核量，每 {p['boards']} 片计一次板费。
    单价和固定费不随滑块变动。未核可供、阶梯变化和实际成品率。</p>"""


def _rules(reports):
    rows = []
    def row(level, fields):
        _need(level in BADGE)
        text = " · ".join(_show(v) for v in fields if v is not None and v != "")
        rows.append(f'<div class="row" data-level="{level}"><span class="tag {level}">{level}</span>{text}</div>')
    for name,d in reports.items():
        if name == "mech":
            for i in d["rules"]:
                metrics = [f"{k}={v}" for k,v in i["metrics"].items() if type(v) in (int,float)]
                row(i["status"], [name,i["code"],i["ref"],i["message"],*metrics])
            continue
        row(LEVEL[d["检查结果"]], [report._TITLES[name],d["检查结果"],report._highlight(name,d)
            if name in ("plan","circuit") else ""])
        for i in d.get("issues",[]):
            level = i.get("severity") or i.get("status") or d.get("status")
            row("warn" if level in ("warn","unknown","warning") else "error",
                [name,i["code"],i.get("ref"),i.get("pin"),i.get("net"),i.get("message")])
    filters = "".join(f'<label><input type="checkbox" data-filter="{k}" checked>{k}</label>' for k in BADGE)
    return f'<div class="tools">{filters}</div><div class="rules">{"".join(rows)}</div>'


def _asset(ext):
    data = Path(__file__).with_suffix(ext).read_text(encoding="utf8")
    return data, b64encode(sha256(data.encode()).digest()).decode()


def run(args, *, demo_note=None):
    output = _one(args, "output")
    _need(output and output.suffix.lower() == ".html")
    reports, sections, figures = {}, [], []
    try:
        for name in report._TITLES:
            path = _one(args, name)
            if path:
                reports[name], html = _section(name, path)
                sections.append(html)
        _need(reports)
        for i,path in enumerate(args.svg or []):
            raw = _read(path)
            image = report.drawing(raw, f"aux{i}-")
            figures.append(f'<figure>{image}<figcaption>附图 {i+1} · {sha256(raw).hexdigest()}</figcaption></figure>')
        mech = "<p>未提供机电检查。请传入 --mech 报告。</p>"
        if "mech" in reports:
            from mech import report_svg
            mech = report_svg(reports["mech"])
        marks, pricing = _one(args,"markers"), _one(args,"pricing")
        boards = {k:v for k in ("before","after") if (v:=_one(args,k))}
        view = overlay(boards, reports.values(), _load(_read(marks)) if marks else [])
        model = _prices(_load(_read(pricing))) if pricing else _plan_prices(reports.get("plan"))
        sliders = _sliders(model, bool(pricing))
        rules = _rules(reports)
    except (ParseError, KeyError, AttributeError, RecursionError, IndexError, TypeError) as exc:
        raise ValueError("交互输入不完整，请核对报告和制造目录") from exc
    css, style_hash = _asset(".css")
    js, script_hash = _asset(".js")
    policy = ("default-src 'none'; base-uri 'none'; form-action 'none'; connect-src 'none'; "
              f"script-src 'sha256-{script_hash}'; style-src 'sha256-{style_hash}'")
    results = {k:v["检查结果"] for k,v in reports.items()}
    missing = [k for k in report._TITLES if k not in reports]
    levels = [LEVEL[v] for v in results.values()]
    badges = "".join(f'<span class="{k}">{v} · {levels.count(k)}</span>' for k,v in BADGE.items())
    navigation = (f'<div class="totals"><a href="index.html">← 演示总览</a>'
                  f'<b>{escape(demo_note)}</b></div>' if demo_note else "")
    page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>工程审图 · ElectroMechRunbook</title><style>{css}</style></head>
<body><header><div><div><small>ElectroMechRunbook　／　OFFLINE</small><h1>工程审图工作台</h1></div>
<strong>参考估算，非下单/制造放行</strong></div></header>
<main>{navigation}<noscript>请启用本地脚本或使用静态报告。</noscript>
<div class="totals">{badges}<small>按报告计 · 未核完也计入阻断 · 缺项 {', '.join(missing) or '无'} · 未核同版及实物</small></div>
<div class="grid"><div class="stack">
<article><h2>01　同尺度对比</h2>{view}</article>
<article><h2>02　批量与良率</h2>{sliders}</article></div>
<div class="stack"><article><h2>03　电路与规则</h2>{rules}</article>
<article><h2>04　板壳协同</h2>{mech}</article></div></div>
{''.join(figures)}<details class="raw"><summary>查看原报摘要与输入指纹</summary>{''.join(sections)}</details>
<p>仅汇总已有检查。缺项与未核完须逐一确认。禁止据此采购、打样或上电。</p>
</main><script>{js}</script></body></html>"""
    data = page.encode()
    with output.open("xb") as stream:
        stream.write(data)
    blocked = any(v in ("未通过","未核完") for v in results.values())
    verdict = "未通过" if blocked else "警告" if "warn" in levels else "通过"
    return {"命令":"report", "检查结果":verdict, "局部结论":results, "未提供":missing, "交互":True,
            "图数":len(figures)+bool(boards)+("mech" in reports), "html_sha256":sha256(data).hexdigest(),
            "release":False, "范围":"仅汇总所给报告，叠图与试算不作放行。"}, int(blocked)
