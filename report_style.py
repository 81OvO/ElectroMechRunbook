"""Offline report stylesheet. Scoped rules leave drawing styles intact."""

CSS = """
* { box-sizing: border-box }
body {
  margin: auto; max-width: 78rem; padding: clamp(.85rem, 4vw, 3rem);
  background: #f2f5f6; color: #193444;
  font: 1rem/1.65 system-ui, "Microsoft YaHei", sans-serif;
  font-variant-numeric: tabular-nums; overflow-wrap: anywhere
}
header { border-top: .32rem solid #00756d; padding: 1.3rem 0 }
.eyebrow, figcaption, footer { color: #425f70; font-size: .93rem }
.eyebrow { letter-spacing: .08em; font-weight: 700 }
h1, h2 { margin: .45em 0; line-height: 1.35; text-wrap: balance }
h1 { font-size: clamp(1.65rem, 4vw, 2.6rem) }
h2 { font-size: 1.3rem }
p { margin: .6em 0 }
.summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(9rem,100%), 1fr)); gap: .6rem }
.stat { background: #163848; color: white; padding: 1rem }
.stat strong, .stat span { display: block }
.stat strong { font-size: 1.55rem; line-height: 1.35 }
.stat span { font-size: .95rem }
section { background: white; border: 1px solid #cddadd; margin: 1rem 0; padding: clamp(.8rem, 2.8vw, 2rem) }
section > :first-child { margin-top: 0 }
.findings { list-style: none; padding: 0 }
.findings li, .badge { border-left: .3rem solid currentColor; padding: .6rem .9rem; margin: .4rem 0 }
.badge { display: inline-block; font-weight: 700 }
.info { background: #e6f4f3; color: #095955 }
.warn { background: #fff2d6; color: #784400 }
.block { background: #fff0ef; color: #94281f }
.findings li.warn, .badge.warn { border-left-style: dashed }
.findings li.block, .badge.block { border-left: .42rem double currentColor }
.table-wrap, .gallery figure { overflow-x: auto; margin: 1rem 0 }
table { width: 100%; border-collapse: collapse; font-size: .95rem }
th, td { padding: .55rem .7rem; border-bottom: 1px solid #ccdadd; text-align: left; vertical-align: top; min-width: 6em }
th { background: #edf2f4 }
summary { cursor: pointer; font-weight: 600; color: #075c66; padding: .6rem 0 }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: .9rem/1.6 monospace }
.gallery figure > svg { display: block; width: 100%; min-width: 60rem; height: auto }
figcaption { padding-top: .6rem; max-width: 100% }
footer { padding-top: .8rem; border-top: 1px solid #b6c9ce }
@page { margin: 14mm }
@media print {
  body { background: white; color: black; padding: 0; font-size: 10pt }
  header, section { padding: .4rem 0 }
  section { border-width: 1px 0 0 }
  h1, h2, summary { break-after: avoid }
  .stat, tr, .findings li, figure { break-inside: avoid }
  .stat { color: black; background: white; border: 1px solid; padding: .4rem }
  .table-wrap, .gallery figure { overflow: visible }
  table { table-layout: fixed; font-size: 8pt }
  th, td { min-width: 0; padding: .25rem }
  .gallery figure > svg { min-width: 0; max-height: 78vh }
}
"""
