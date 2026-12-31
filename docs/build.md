# 用蓝图建板，在副本改版

用 [tap.json](../examples/blueprints/tap.json) 或 [duo.json](../examples/blueprints/duo.json) 从空工程起步。两块板都是原创小信号验证夹具，外部探针直接接触元件端点。没有电源接头和板载电源保护。仅按外部限流小信号源、高阻探测做模型比选。没有实物测试、真实采购核价或打样许可。

## 离线入口

从工具根运行，输出目录必须尚不存在。建板预审只用标准库。改版预审与两种原生流程都需 [几何依赖](../requirements-geometry.txt)。

~~~console
python -B -S -X utf8 emr.py build examples/blueprints/tap.json --out tap-plan
python -B -S -X utf8 emr.py build examples/blueprints/duo.json --dry-run --out duo-plan
python -B -X utf8 emr.py revise examples/blueprints/results/A/native/project --spec examples/blueprints/adjust.json --out rev-plan
~~~

建板的默认行为是离线编译。检查 plan.json、preflight.net、preflight.csv 和 preflight.json。预审调用 circuit 同一审查函数，网表与逐位 BOM 都来自声明，仅能排查建板前可见问题。硬错停止。缺标称或封装时要读原警告。改版预审只读单独的原生工程目录，计划并入已有的器件和线段锁。planned 表示已生成计划，尚未执行编辑。输出目录独占，错误退出 2，检出问题退出 1，未阻断退出 0。全部报告都不提供生产或上电许可。

## 规格和坐标

毫米，原点在左下角，Y 向上。以两个 JSON 样例为字段模板，禁止多余或重复键。标识符限英数字及下划线、点、加减号，位号用字母开头加正整数。

- size 是宽高，radius 为圆角半径，layers 取 2 或 4。holes 的每行给出非金属化安装孔中心和直径。原生外层编号为 1、2，四层内层为 15、16。
- parts 逐件声明 ref、layer、at、angle 和 nets。角度单位为度，nets 按实际脚号给出网络名。lcsc 是国内立创 C 编号。可给出 value 和 footprint，实跑时与系统库值、原生封装名逐字核对。可选 zones 形如 `{"west":[[2,2],[18,20]]}`，器件写 `"zone":"west"` 约束其中心。丝印和装配外形需另查。
- 可选 pads 以脚号为键，例 `{"1":{"shape":"RECT","offset":[-0.75,0],"size":[0.8,0.9]},"2":{"shape":"RECT","offset":[0.75,0],"size":[0.8,0.9]}}`。支持 RECT 和 ELLIPSE。尺寸按宽高给出。先按板面镜像局部 Y，再旋转和平移。fallback.json 保留变换后的中心、四角和网络，保守按矩形包络查越界。可省 lcsc 做标准焊盘几何比选。缺库或未声明 C 编号时只保留离线方案，不能将标准焊盘当作系统库签收。
- tracks 为带 id、layer、net、start、end、width 的直线。vias 给出 net、at、hole 与 diameter。pours 的 name、layer、net、inset 和 width 定义矩形实心覆铜的名称、层、网络、内缩及线宽。引擎按声明生成走线和孔，不做自动寻路。locks 的 refs 和 tracks 在建板时用位号与声明线号，在改版时用位号与原生线段 ID。请用 save.json 的 routes 对照实际 lines，自动切段后重新核对。
- [改版单](../examples/blueprints/adjust.json) 中 move 为位号到新中心的映射，reroute 为原生线段 ID 到两个新端点的映射，dnp 为撤装且禁顶膏清单，rebuild 必须为 true。旧工程无需按哈希登记。仅接收可解析的单板单页文件夹工程，独立存放原生文件，拒绝混入 CAM、工程链接或写回输入。工程内锁定元件和线段自动受保护。额外保护所有未点名元件。改线仅修改原有线段的端点，锁定、失去身份或改后未落盘时停止。矩形板可预审移件中心，复杂轮廓、跨层连接和物理间距须实跑复核。

## 授权后的原生操作

仅在确有编辑与系统库查询授权时使用。Windows 嘉立创 EDA 专业版 4.1.128.eafc08c8，半离线模式，不切换模式。依赖现有系统库访问能力。不要并发操作同一编辑环境。先完成成本比选、供货和预算核查，保留开销与未证项。命令只对新建本地工程或原本的副本操作。

~~~console
python -B -X utf8 emr.py build examples/blueprints/tap.json --out board-a --run-eda
python -B -X utf8 emr.py build examples/blueprints/duo.json --out board-b --run-eda
python -B -X utf8 emr.py revise board-a/native/project --spec examples/blueprints/adjust.json --out changed --run-eda
~~~

build_eda.py 记录逐步调用、输出、退出码及本次会话关闭状态。build_native.js 用 getByLcscIds 查系统器件、符号与封装，在图页放件并按引脚出线，关联板导入变更后按计划布局、布线、重铺和保存。核对原生本地 UUID 时用嵌入文档 META.source 关联原始三类 UUID。单页图纸按网名连接短引线，图纸空间有限，非简单元件和大规模蓝图可能触发严检、参数长度或超时限制。自动位号属性隐藏，装配可读性仍须人工核对。

saved 是保存版，native 是关闭后另目录重开版，含原生 project、两种网表、两份 BOM、两份贴装表和 Gerber ZIP。两次均查原理图、PCB 和飞线。每份报告保留原始报项。改版另导 parent 作为原始对照。检查 result.json 及四入口报告，出错时保留阶段目录，不拿中途文件交件。关闭异常时核对会话归属，仅处理自己新建的会话。调用和系统库原报含本地信息，不能当作对外材料。

撤装仅覆盖不被其他实装件共用且无独立顶膏图形的标准顶面贴片封装。只在副本中补写关联图、板内嵌封装的 PAD。该版需要两个 paste 扩展同时为负才会撤孔，因锁定在顶面而无底膏变化。原空白阻焊参数必须从父版原生逐脚实读有效值后显式保留。封装再次被库更新、复用或翻面须重验。用 format validate 核对补写前后诊断，随后通过原生编辑器改实装标记、重铺、保存、重开、导出。原坐标表仍列 C1，不能直接用作实装派单。按实装 BOM、图板属性和实际膏窗联合核对。

## 复核附带成果

公开的 A、B、Rev 工程副本已移除默认图框及内嵌图形。保存、重开和图板严检记录来自移除前的原件。公开副本未在专业版重新打开或复做严检。

在 `examples/blueprints/results/` 的三个样例中，`native/project` 下的 `sch/Schematic1/P1.esch2` 移除了图框符号、图框器件、嵌入的 SVG 和图页上的图框实例，`project.eprj3` 清空了两处默认图框引用。未剔除整个工程。电路记录、PCB、网表、BOM、贴装表及 Gerber 包保留原字节。`save.json` 记录原始首存，`reopen.json` 记录原始重开。每组 `native` 下七份导出文件的摘要对应 `reopen.json`。下面的检查可离线运行。

~~~console
python -B -X utf8 emr.py inspect examples/blueprints/results/B/native --full
python -B -X utf8 emr.py circuit examples/blueprints/results/Rev/native/JLCEDA.net --bom examples/blueprints/results/Rev/native/bom.csv
python -B -X utf8 emr.py guard examples/blueprints/results/A/native examples/blueprints/results/Rev/native --locks examples/blueprints/results/Rev/locks.json
python -B -X utf8 emr.py compare examples/blueprints/results/A/native examples/blueprints/results/Rev/native
~~~

| 样例 | 功能与取点 | 实测文件证据 |
| --- | --- | --- |
| A | 26 × 20 mm 双层分压取样。R1/R2 上臂并联，R3/R4 下臂并联，C1 并在下臂。IN 取 R1.1，SENSE 取 R1.2，地取 R3.2，空载直流比 1/2 | 5 件，顶膏 8、底膏 2 |
| B | 32 × 27 mm 四层双路 RC 低通。输入取 R1.1、R3.1，输出取相应电容 1 脚，2 脚接地。每路 5 kΩ 等效串阻和 100 nF，空载标称约 318 Hz | 内层 15、16 为 GND，换层信号孔附近有地孔。6 件，顶膏 10、底膏 2 |
| Rev | R4 从 (17,10) 移到 (17,11)，撤 C1，保留直流比值，取消平滑 | 4 件，顶膏 6、底膏 2。锁定线保留，未锁线随移件自动重分段 |

三组原件保存、重开均为图板严检空数组、严格布尔真、飞线 0。通用 inspect、circuit、guard、compare 均通过。两次建板比较保存版与重开版，改版比较父子版。窗口核验见 [apertures.json](../examples/blueprints/results/Rev/apertures.json)。消除移位后，双面阻焊和底膏对称差面积均为 0，C1 两窗合计减去 1.44 mm²，剩余顶膏差约 0.0000005 mm²，边界距离约 0.0000071 mm，在导出舍入范围内。

另有独立文件格式诊断，补写前后完全保留。PCB 有 4 个 SCHEMA_REQUIRED（PREFERENCE.preferenceConfig 和三处 PRIMITIVE.display），另有 META.board 跨文件引用未核。图纸有 SCH_PAGE 缺 CANVAS 警告和 META.schematic 跨文件引用未核。它们来自该版编辑器的原始保存，未按格式全通过计。圆角、任意改线和其他封装组合仅有部分离线覆盖。没有验证实物、工艺合格性、长期供货或安全使用。
