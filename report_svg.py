"""Regenerate a small static SVG subset. Never splice raw XML into HTML."""

import re
from xml.etree import ElementTree as ET

_NS = "{http://www.w3.org/2000/svg}"
_LINK = "{http://www.w3.org/1999/xlink}href"
_TAGS = set("svg g defs clipPath use rect path circle ellipse line polygon polyline text title desc".split())
_ID = r"[A-Za-z][A-Za-z0-9_-]{0,70}"
_ATTRS = {
    "fill": r"#[0-9a-fA-F]{3,8}|none|[a-zA-Z]+",
    "stroke": r"#[0-9a-fA-F]{3,8}|none|[a-zA-Z]+",
    "fill-rule": r"evenodd|nonzero", "stroke-linecap": r"round|square|butt",
    "text-anchor": r"end|start|middle", "role": "img",
    "font-family": r"[A-Za-z0-9, -]+", "d": r"[-+., 0-9EeMmZzLlHhVvCcSsQqTtAa]+",
    "transform": r"(?:(?:translate|scale|rotate|matrix)\([-+. 0-9,eE]+\) *)+",
    "viewBox": r"[-+., 0-9Ee]+", "points": r"[-+., 0-9Ee]+",
    "stroke-dasharray": r"[. 0-9,]+",
}
for _key in ("x y x1 y1 x2 y2 cx cy r rx ry width height stroke-width font-size font-weight opacity").split():
    _ATTRS[_key] = r"[-+.0-9eE]+"


def drawing(raw, prefix):
    text = raw.decode("utf-8-sig")
    if "<!" in text or "<?" in text or "\0" in text:
        raise ValueError("不接受 XML 声明、指令、实体或注释")
    root = ET.fromstring(text)
    ids = {}
    uses = []
    for node in root.iter():
        node.tag = node.tag.removeprefix(_NS)
        if node.tag not in _TAGS or (node.tag == "svg") != (node is root):
            raise ValueError("仅接受静态 SVG 元素")
        if node.tag in ("text", "title", "desc"):
            if len(node):
                raise ValueError("图中文字不能嵌套元素")
            label = node.text or ""
            if re.search(r"[:\\%]|/(?!\s)|[\u202a-\u202e\u2066-\u2069]", label.replace("M/D", "MD")):
                raise ValueError("图中文字疑含路径或链接")
        elif (node.text or "").strip():
            raise ValueError("图形中存在意外文字")
        if (node.tail or "").strip():
            raise ValueError("存在额外文字")
        if _LINK in node.attrib:
            if "href" in node.attrib:
                raise ValueError("重复引用")
            node.set("href", node.attrib.pop(_LINK))
        for key, value in node.attrib.items():
            if key == "id" and re.fullmatch(_ID, value) and value not in ids:
                ids[value] = node
                node.set(key, prefix + value)
            elif key == "aria-labelledby" and all(re.fullmatch(_ID, s) for s in value.split()):
                node.set(key, " ".join(prefix + s for s in value.split()))
            elif key == "href" and node.tag == "use" and re.fullmatch("#" + _ID, value):
                uses.append((value[1:], "g"))
                node.set(key, "#" + prefix + value[1:])
            elif key == "clip-path" and re.fullmatch(r"url\(#" + _ID + r"\)", value):
                uses.append((value[5:-1], "clipPath"))
                node.set(key, "url(#" + prefix + value[5:])
            elif key not in _ATTRS or not re.fullmatch(_ATTRS[key], value):
                raise ValueError("不支持该 SVG 属性或值")
    for target, tag in set(uses):
        if target not in ids or ids[target].tag != tag or any(
                n.tag == "use" or "clip-path" in n.attrib for n in ids[target].iter()):
            raise ValueError("缺失或嵌套的图形引用")
    if len(uses) > 100 or not len(root):
        raise ValueError("图形为空或引用过多")
    box = (root.get("viewBox") or "").replace(",", " ").split()
    if len(box) != 4 or not all(-1e7 < float(v) < 1e7 for v in box) or min(map(float, box[2:])) <= 0:
        raise ValueError("请保留同尺度图的 viewBox")
    return ET.tostring(root, encoding="unicode", short_empty_elements=False)
