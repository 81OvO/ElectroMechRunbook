# 本地交互审图

默认 [report](report.md) 继续输出无脚本静态页。显式指定 `--interactive` 时，离线生成器将样式、脚本和图形内嵌到新建的单个 HTML 中。双击即可在允许本地脚本的现代浏览器查看。无需服务端、CDN 或联网。内容安全策略按摘要只放行随程序提供的脚本和样式。保留原始输入，HTML 自身不能证明文件未被替换。

## 两个入口

~~~console
python -B -S -X utf8 emr.py report --interactive --circuit examples/blueprints/results/A/circuit.json --output review.html
python -B -X utf8 emr.py report --interactive --compare examples/blueprints/results/Rev/compare.json --before examples/blueprints/results/A/native --after examples/blueprints/results/Rev/native --markers examples/active/markers.json --output layers.html
~~~

首例只需标准库。第二例从已有母版与改版读取顶面和底面铜、阻焊开窗、锡膏、丝印及钻孔，需要 [几何依赖](../requirements-geometry.txt)。单版也可只给 `--after`。选择母版、改版、叠加或单项图层，所有几何共用同一毫米坐标，不单独缩放或自动配准。颜色与透明度用于辨识重叠，图形不作工艺测量。底面按顶视对齐，不镜像。顶底开关独立，钻孔开关共用。底面粉圈标器件中心，青色为底膏连通窗口。关掉锡膏可单看底件位置。缺层或空层须回查制造资料，不能据此断言零残膏。内层另看原始文件。普通 `--svg` 仍按白名单作为附图单独展示。

`--markers` 是含 label、xy 的对象数组，xy 为同坐标毫米点。[三处补注](../examples/active/markers.json) 只对应上述两版，标记了 C1 撤装、R4 旧位和 R1 保护位置。它们是人工复核点，不代表已发生事故。报项另按位号、焊盘或锁线 ID 取位置，开关版本时同步切换。定位不全时回查原文。坐标越界、重复报告、输入错误或输出已存在时拒绝生成。

## 读结果

总览按报告计数。通过、参考提示与待核、硬阻断分别列出，未核完也计作阻断。输出退出 1 仍有页面，表示至少一份报告被阻断。退出 0 也须检查警告和缺项。退出 2 表示输入或生成错误。报告不重跑电路或制造检查。引入机电报告时核对模型和规则再绘制俯视、剖面，不接受外部活动内容。电路明细来自原报，只有汇总通过时才展示该项通过，不能由缺少报项推算独立规则逐项通过。筛选仅改变显示。

成本区可用 `--plan` 逐料单价、实点和预留、起订及包装。装配费、运费和工装按该计划固定，单价固定在选中档。缺价时不补零。也可用 `--pricing` 单独试算，给出时优先于计划，只改试算面板。见 [有源示例](active.md) 及其 [价格模型](../examples/active/pricing.json)。

- 人民币分整数。items 每行依次为单套件数、单价、起购、整包倍数、可用库存。count 是目标装成套数，boards 是一批打板片数，boardFee 是每批板费，assembly 是每投装一套的增量装配费，fixed 是本次固定费。
- 目标 1 至 500 套、良率 10% 至 100%。预计投装按目标除以良率向上取整。逐行扣库存后，有缺口才按起购及整包向上取整。板费按整批叠加。单套净用按额定一套件数，含损耗每套按投装总净用除以目标。两者不含固定费与板费。首批显示模型内含板总额。
- 滑块不重查供货、预算、可用库存、运费或阶梯价。假设良率也不能保证取得目标数量。变更方案须重新核价，严禁以本页下单或制造放行。
