# 双面稳压指示样例

[蓝图](../examples/active/beam.json) 是一块原创 44 × 24 mm 双层流程验证板。J1 的 1 脚接假定稳压限流 5 V 台源，J2 的 1 脚为标称 3.3 V 输出，两口的 2 脚接地。两端均串 PPTC，并在连接器侧放双向抑制器。U1 使用 XC6206P332MR-G，C1、C2 各 1 µF。R1 为 1 kΩ，LED1 红色，正端接限流支路，负端接地。仅按外部限流、高阻小负载演示，目标外载低于 10 mA。未作上电、实物或制造许可。

## 复现

在工具根运行。首行仅离线预审。第二行起仅限有系统库及本地编辑授权的串行操作者，参阅 [建板说明](build.md)。其余命令读取本次生成的文件。新工程及报告请使用尚不存在的输出名。

~~~console
python -B -S -X utf8 emr.py build examples/active/beam.json --dry-run --out beam-plan
python -B -X utf8 emr.py build examples/active/beam.json --run-eda --out beam
python -B -X utf8 emr.py inspect beam/native --full > inspected.json
python -B -X utf8 emr.py circuit beam/native/JLCEDA.net --bom beam/native/bom.csv > circuit.json
python -B -X utf8 emr.py mech beam/native/project/project.eprj3 --enclosure examples/active/case.json --svg shell.svg > shell.json
python -B -X utf8 emr.py report --interactive --before beam/saved --after beam/native --inspect inspected.json --circuit circuit.json --mech shell.json --compare beam/compare.json --guard beam/guard.json --pricing examples/active/pricing.json --output beam.html
~~~

重定向须保存 UTF-8。本例 circuit 使用同版 JLCEDA.net 与 bom.csv，独验改用原生 .eprj3 索引或 Protel2.net 输入均退出 2，结论仅限上述已验组合。两个叠图输入是同板保存与重开快照。真正的母版与改版对照见 [交互审图](interactive.md)。

## 通用端子约束

parts 中可增加 terminals 对象，键是全量引脚号，值如 `{"name":"Vin","net":"5V"}`。与 nets 一一核对，允许不同物理引脚共享网络或脚名。独立写入设计预期才能发现接反。预审不访问器件库，声明本身写错仍可能通过。运行时逐脚核对符号名和网络，原理图严检有报项即停止导板。

当所有器件都有 terminals 时，专业版先在图、板分别放置同源库器件，按脚号赋网，再用关联原理图导入变更同步通道。核对保存与异址重开两份网表和实际焊盘。声明不全的旧模式仍用整板导入。此处覆盖一脚一盘、单图页与单板，不覆盖任意多单元符号、叠号焊盘或后续任意交叉编辑。没有按板名或器件型号分支。

## 核对边界

- 本次导出 11 颗、23 脚、6 网。两次专业版 4.1.128.eafc08c8 图板严检均无报项且飞线为零，顶膏 15、底膏 4，两个安装孔、四个排针镀孔。实导文件电路检查通过，U1 至 C1、C2 中心距分别约 3.57 和 3.51 mm，中心距按原生位置另算。PPTC 库描述保持 250 mA、跳闸 500 mA，均高于 LDO 标称 200 mA，不能证明其能保护 LDO。双向器件库描述钳位 8.6 V，不能据此保证 6 V 工作电压项的器件受保护。瞬态、电容偏压和稳定性、温升、倒灌、反插、信号指示亮度仍待核。
- [外壳](../examples/active/case.json) 假设厚板 1.6 mm、顶净 10、底净 4、壁厚 1.5、工艺余量 0.3。两只直排针按塑高 2.5 加配合针 6 mm，顶部插拔；插头外廓及其余包络均为假设。两口插头单侧最小净隙约 0.59 和 0.60 mm，底面抑制器净余 2.7 mm。安装孔配两根螺柱。保留异形、偏移或圆角焊盘铜边人工复核。焊点、排针尾、线束、完整插合与实物未核。
- [价格模型](../examples/active/pricing.json) 逐行对应 U1、C1/C2、R1、LED1、J1/J2、F1/F2、ESD1/ESD2。2026-12-30 合成试算，5 片 2 套，每套器件净用 1.45 元，首次备料 3.82 元、板费 12 元、运费 5 元、翻面操作两套 1 元，合计 21.82 元。相对全顶贴增 1 元，换得两面膏层实证与靠端口的短回路。同条件较另一款需换封装及电容的候选少 0.70 元。未给用户预算，余量未知，未核实真实报价、库存和供货，不作锁料。
- 严检与独立格式诊断分列。保存及重开均有 PCB 10 项、图纸 6 项必填字段诊断，图页缺 CANVAS 警告及两处跨文件引用待核。保存与重开版的板框、丝印和钻孔复核无差，铜、阻焊与膏层有微差，抽取轮廓的离散边界距离最大约 0.00164 mm，仍需原生与制造端核对。系统图框含编辑器附带署名和邮箱，原生工程及导出仅留本机档案，不随样例再分发。
