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
- tracks 为带 id、layer、net、start、end、width 的直线。vias 给出 net、at、hole 与 diameter。pours 的 name、layer、net、inset 和 width 定义实心覆铜的名称、层、网络、内缩及请求宽度。默认按矩形生成。可选 cornerCut 以毫米指定从板外框左下角和右上角各切去的正方形边长，仅作用于这一块覆铜。该值须大于内缩且小于短边的一半，切口不得触及过孔外盘。预审不保证走线、回流和实际间距。引擎按声明生成走线和孔，不做自动寻路。locks 的 refs 和 tracks 在建板时用位号与声明线号，在改版时用位号与原生线段 ID。新建时请用本机 raw.json 的 routes 对照保存和重开的实际 lines，自动切段后重新核对。
- [改版单](../examples/blueprints/adjust.json) 中 move 为位号到新中心的映射，reroute 为原生线段 ID 到两个新端点的映射，dnp 为撤装且禁顶膏清单，rebuild 必须为 true。旧工程无需按哈希登记。仅接收可解析的单板单页文件夹工程，独立存放原生文件，拒绝混入 CAM、工程链接或写回输入。工程内锁定元件和线段自动受保护。额外保护所有未点名元件。改线仅修改原有线段的端点，锁定、失去身份或改后未落盘时停止。矩形板可预审移件中心，复杂轮廓、跨层连接和物理间距须实跑复核。

## 授权后的原生操作

仅在确有编辑与系统库查询授权时使用。Windows 嘉立创 EDA 专业版 4.1.128.eafc08c8，半离线模式，不切换模式。依赖现有系统库访问能力。不要并发操作同一编辑环境。先完成成本比选、供货和预算核查，保留开销与未证项。命令只对新建本地工程或原本的副本操作。

~~~console
python -B -X utf8 emr.py build examples/blueprints/tap.json --out board-a --run-eda
python -B -X utf8 emr.py build examples/blueprints/duo.json --out board-b --run-eda
python -B -X utf8 emr.py revise board-a/native/project --spec examples/blueprints/adjust.json --out changed --run-eda
~~~

build_eda.py 记录逐步调用、输出、退出码及本次会话关闭状态。build_native.js 用 getByLcscIds 查系统器件、符号与封装，在图页放件并按引脚出线，关联板导入变更后按计划布局、布线、重铺和保存。核对原生本地 UUID 时用嵌入文档 META.source 关联原始三类 UUID。单页图纸按网名连接短引线，图纸空间有限，非简单元件和大规模蓝图可能触发严检、参数长度或超时限制。自动位号属性隐藏，装配可读性仍须人工核对。

新建工程的 `frame` 可省略或设为 `"blank"`。原始快照 raw 保留编辑器自带图框，仅作本机原证。程序在关闭会话后的新副本中核实并整组移除默认图框、其器件、符号与专用图片，保留空白图页。仅补缺失的封装字形样式、焊盘长度、板级偏好与显示设置、图页画布。未知模板与残留引用拒绝继续。重开副本后由编辑器同步图板通道并保存，再异址重开。逐层按网络与宽度核对计划走线的完整覆盖，允许分支点拆段，并核对各原生线号、层网、锁定和几何。文件诊断的跨文档提示保留并对照工程索引。此流程仅用于新建，不能清理旧档或替代实装与制造复核。

saved 是保存版，native 是关闭后另目录重开版，含原生 project、两种网表、两份 BOM、两份贴装表和 Gerber ZIP。两次均查原理图、PCB 和飞线。每份报告保留原始报项。改版另导 parent 作为原始对照。检查 result.json 及四入口报告，出错时保留阶段目录，不拿中途文件交件。关闭异常时核对会话归属，仅处理自己新建的会话。调用和系统库原报含本地信息，不能当作对外材料。

撤装仅覆盖不被其他实装件共用且无独立顶膏图形的标准顶面贴片封装。只在副本中补写关联图、板内嵌封装的 PAD。该版需要两个 paste 扩展同时为负才会撤孔，因锁定在顶面而无底膏变化。原空白阻焊参数必须从父版原生逐脚实读有效值后显式保留。封装再次被库更新、复用或翻面须重验。用 format validate 核对补写前后诊断，随后通过原生编辑器改实装标记、重铺、保存、重开、导出。原坐标表仍列 C1，不能直接用作实装派单。按实装 BOM、图板属性和实际膏窗联合核对。

## 复核附带成果

以下三版及[双面有源示例](active.md)供离线复算。蓝图目录中的 A、B、Rev 和 beam 是离线合成样例。保留同版脚网、布局和功能层，用自绘符号、简化封装和方向标替换库件及丝印。这四份副本未在专业版重开、严检或重新导出。

- 在 `examples/blueprints/results/` 下，四套 `native/project` 按原脚网连接自绘端子框和功能焊盘。仅保留电路与装配所需的型号、料号、值和尺寸等信息。原库记录、图片、资料链接及旧图框均不随包提供。
- 同目录两种网表按脚号和网络重建。实装 BOM 保持原字节，分组 BOM 和两种坐标表精简字段。Gerber ZIP 保留同版铜层、阻焊、锡膏、板框和钻孔，含 B 的两内层。顶面 T 和镜像底面 B 是自绘方向标。其余图形、文档和下单资料不在包内。请勿把这个几何子集用于加工。
- `save.json` 与 `reopen.json` 使用合成标识，七项摘要均指向目录中的离线样例。严检、格式、飞线和报告中的原件结果仅作历史预期。`result.json` 中蓝图预检的摘要对应原预检输入。`placement.json` 按替换后的网表与表格重新核对。以上记录不能证明编辑器能打开或制造商能接收这些副本。

下面的检查读取离线样例。

~~~console
python -B -X utf8 emr.py inspect examples/blueprints/results/B/native --full
python -B -X utf8 emr.py circuit examples/blueprints/results/Rev/native/JLCEDA.net --bom examples/blueprints/results/Rev/native/bom.csv
python -B -X utf8 emr.py guard examples/blueprints/results/A/native examples/blueprints/results/Rev/native --locks examples/blueprints/results/Rev/locks.json
python -B -X utf8 emr.py compare examples/blueprints/results/A/native examples/blueprints/results/Rev/native
python -B -X utf8 emr.py mech examples/blueprints/results/Rev/native/project --enclosure examples/blueprints/results/Rev/case.json
python -B -S -X utf8 placement_review.py examples/blueprints/results/Rev
python -B -X utf8 -m unittest discover -s tests -p "test_native_*.py" -v
~~~

| 样例 | 功能与取点 | 文件复算要点 |
| --- | --- | --- |
| A | 26 × 20 mm 双层分压取样。R1/R2 上臂并联，R3/R4 下臂并联，C1 并在下臂。IN 取 R1.1，SENSE 取 R1.2，地取 R3.2，空载直流比 1/2 | 5 件，顶膏 8、底膏 2 |
| B | 32 × 27 mm 四层双路 RC 低通。输入取 R1.1、R3.1，输出取相应电容 1 脚，2 脚接地。每路 5 kΩ 等效串阻和 100 nF，空载标称约 318 Hz | 内层 15、16 为 GND，换层信号孔附近有地孔。6 件，顶膏 10、底膏 2 |
| Rev | R4 从 (17,10) 移到 (17,11)，撤 C1，保留直流比值，取消平滑 | 4 件，顶膏 6、底膏 2。锁定线保留，未锁线随移件自动重分段 |

三组原件保存、重开均为图板严检空数组、严格布尔真、飞线 0。通用 inspect、circuit、guard、compare 均通过。两次建板比较保存版与重开版，改版比较父子版。窗口核验见 [apertures.json](../examples/blueprints/results/Rev/apertures.json)。消除移位后，双面阻焊和底膏对称差面积均为 0，C1 两窗合计减去 1.44 mm²，剩余顶膏差约 0.0000005 mm²，边界距离约 0.0000071 mm，在导出舍入范围内。Rev 的保存与重开也出现相同量级的顶膏差，两处轮廓 Y 坐标相差 0.00001 mm。其余平面层与钻孔未见几何差。

## 原生与导出边界

A、B 原件初建时板文件各缺 4 个必填字段，图页各缺 CANVAS。修整后保存、异址重开与 Rev 父版、改版保存和重开的板、图页均为零错误、零警告。每个文件保留 1 条 REF_UNVERIFIABLE 提示，已核工程索引。图页保留器件与连线，移除了默认图框及其内嵌图片。原件保留的系统库内容未随样例提供。

原生 revise 新增对父版、保存和重开文档的格式核验。含缺字段等错警的旧工程会被拒绝，不自动修旧工程。离线改版预审不调用该校验。撤膏修改现在保留原文件换行和末记录分隔。两张精简贴装表仍有 C1。[实装坐标复核](../examples/blueprints/results/Rev/placement.json)读合成回归记录，核网表、实装 BOM、毫米及 mil 坐标的摘要、唯一标识、实装状态和中心位置。本例仅列 R1–R4，排除 C1。仅支持此导出格式，未核转角、机台原点与工装，不生成生产派单。

A 和 B 蓝图请求铺铜 width 为 0.254 mm。对应原生 POUR.width 读数 0.2、fineness 为 8，CAM 铺铜轮廓光圈为 0.2032 mm。Rev 沿用 A 的覆铜。字段与请求值的换算及编辑器取值原因未证，不能声称铺铜宽度按请求保真。普通走线另按层、网、宽度和覆盖区间核对，A 为 9 条计划线和 12 段原生线，B 为 14 条和 14 段。

## 板壳复核与角部避让

按合成板壳做名义几何复核。A、B、Rev 的半径 2.25 mm 禁布区来自法兰直径 4 mm 与另留 0.25 mm。第一轮的原生 mech 提示未核铺铜。补查实导 CAM，排除与非金属化孔同心等径且独立的闪圆后，A 与 Rev 两孔各在底层、B 两孔各在两内层，合计 8 处投影冲突。最近铜距孔中心约 1.356441 mm，侵入约 0.893559 mm，按模型拒收。没有据此判定实物干涉。

第二轮仅把这些覆铜的 cornerCut 设为 5.5，局部避让两角。元件、走线、层网、锁定、过孔、安装孔和外壳假设保持原设计。[逐孔逐层复算](../examples/blueprints/post-clearance.json)共 20 项，按层从顶到底编号。A、B、Rev 最小净余 0.25 mm，beam 最小净余约 1.752641 mm。上述测试命令按实际铜图层重算。没有测量高频回流或首件。

四版的原生 mech 仍为警告。A、B、Rev、beam 分别通过 83、111、83、163 项，保留 2、2、3、1 项警告。异形或圆角焊盘实际铜边需复核。前三版另有铺铜或曲线未核，Rev 还把撤装件按占位处理。CAM 补查只覆盖柱位投影，不能消除这些原生提示。禁止据此认定整板合格、可以打样或上电。
