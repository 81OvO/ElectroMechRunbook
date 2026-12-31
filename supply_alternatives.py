"""国内同号替代候选。只读，不改变设计与计划。"""

import re


def add_parser(commands):
    parser = commands.add_parser("alternatives", allow_abbrev=False, help="国内官方只读替代候选")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--model", action="append", help="一个精确原厂型号，先查同型号商品编号再核替代")
    target.add_argument("--lcsc", action="append", help="一个精确 C 号")
    parser.add_argument("--limit", action="append", help="可选 1 至 99")
    parser.add_argument("--authorize", action="count", default=0, help="由本人授权本次国内只读查询")


def run(args):
    if args.authorize != 1 or len(args.model or args.lcsc) != 1:
        raise ValueError("替代查询仅接受一个国内编号或型号与一次 --authorize，未联网")
    if args.limit and (len(args.limit) != 1 or not re.fullmatch("[1-9][0-9]?", args.limit[0])):
        raise ValueError("--limit 须为 1 至 99 的正整数")
    from supply_oauth import lookup
    return lookup(args.model or args.lcsc, 1, by_model=bool(args.model), alternatives=True,
                  limit=int(args.limit[0]) if args.limit else None)

