# 板壳协同检查

在包根用 Python 标准库即可离线复算。先用[原始布局](../examples/mech/layout.json)与[外壳](../examples/mech/case.json)建立基准，再用同一个外壳检查[接口移动](../examples/mech/port.json)。下面的重定向适用于保留 UTF-8 的终端。SVG 和 HTML 只新建，复跑请换文件名。

~~~sh
python -B -X utf8 emr.py mech examples/mech/layout.json --enclosure examples/mech/case.json --svg base.svg > base.json
python -B -X utf8 emr.py mech examples/mech/port.json --enclosure examples/mech/case.json --svg moved.svg > moved.json
python -B -X utf8 emr.py report --mech moved.json --output moved.html
~~~

首条正常，后两条预期退出 1。打开 moved.html，对照俯视、XZ 合并投影、开孔处截面和规则表。图中截面各自等比缩放，俯视图叠加上下两面。剖面显示实体高度，省略部分密集标签及未知包络，表中容许高度已扣工艺余量，原值见 JSON 的 HEIGHT 规则 metrics.allowance。机电模型含布局尺寸和位号，分享前核对内容。

## 五次对照

以下尺寸全部为原创合成输入，单位 mm。输入路径都在 [examples/mech](../examples/mech) 下。

| 布局 | 外壳 | 改动与预期 |
|---|---|---|
| layout.json | case.json | 全部通过。顶面 C1 余 0.50，底面 L1 余 0.40，H1 杆孔余 0.20 |
| port.json | case.json | J1 右移 2.25，接口侵入 0.75，插头侵入约 1.25。左移接口或同向调整开孔后重查 |
| [lid.json](../examples/mech/lid.json) | case.json | 换高件。C1 实高 9.05、容许 7.80，撞顶盖 1.25。L1 实高 3.42、容许 2.80，撞底盖 0.62。调低包络或加大内腔后再算 |
| [hole.json](../examples/mech/hole.json) | case.json | 仅移动板孔 (+0.60,+0.80)。孔柱偏心 1.00，扣掉杆孔半径差后干涉 0.80，恢复孔坐标可消除 |
| layout.json | [mount.json](../examples/mech/mount.json) | 板孔不动，改动壳柱 (+1.50,+0.80)。偏心 1.70，法兰禁布侵入 R1、R1.1 焊盘及 GND1 铜区约 0.78、1.07、0.64。改柱位时需同时复核杆孔和周边禁布 |

## 用自己的提取物

输入两个 UTF-8 JSON 对象，长度以 mm 计，坐标共用一个原点，俯视 x 向右、y 向上，角度为逆时针度数。板顶面 z=0，板底面 z=−thickness。所有物体用中心坐标，外壳内壁用边界。数字必须有限，位号与图元名在各自列表内唯一，使用字母、数字、汉字、下划线或 . + # ( ) -，最多 80 个字符。

### 布局

- `outline` 为单一简单多边形，按边顺序给出 [x,y] 点列，首点不重复。另给正板厚 `thickness`。
- `components` 每项用 `ref,x,y,side,angle,w,d,height`。side 取 top 或 bottom，w、d 为旋转前沿局部 x、y 的全尺寸，height 从贴装面向外量。可用 radius 定义平面圆角，设为方形半边即圆柱。每件可单给 allowance 覆盖外壳共用值。缺少尺寸、面或角度，受影响的检查提示待核，能独立计算的项目仍保留。
- `holes` 每项用 `id,x,y,diameter` 表示安装孔。未配螺柱的孔保留待核。
- `pads` 与 `copper` 每项均含 id，任选其一表示外形。给 x,y,diameter 表示圆，给 x,y,w,d 和可选 angle、radius 表示旋转圆角矩形，给 polygon 点列表示实心简单多边形。跨层按俯视投影统一避让。显式空数组表示声明无此图元，有螺柱却缺列表会提示待核。外部提取物的完整性由提供者确认。

### 外壳

- `cavity` 依次为内壁 xmin、ymin、xmax、ymax。wall 为均匀壁厚，top、bottom 分别从顶面、底面量到对应盖板内壁，allowance 为工艺余量。
- `openings` 每项以 ref 绑定一个器件，一个器件至多对应一个孔。wall 为 north、south、east、west 时，u 在南北壁沿 x、东西壁沿 y，z 为开孔中心高度。顶底壁用 top、bottom，改给 u=x、v=y。w、h 依次为沿 u 和 z（或 v）的全尺寸，可给 radius 圆角和 tolerance 中心偏移上限。侧插缺省按 wall 声明实际插入面。若要独立核朝向，在器件给局部 facing，0° 朝东，底面先对 y 镜像再随器件旋转。显式 null 表示未知。顶底插不用水平 facing。
- 每个开孔的 `plug` 是沿壁法向直插、与接口中心同轴的穿墙包络。用壁面坐标系下的 w、h、可选 radius 表示截面，reach 为从外壁到接口前缘的可达距离。未提供插头或 reach 时提示待核。
- `posts` 用 hole 绑定板孔 id，给柱中心 x,y、柱径 diameter、杆径 bolt、法兰外径 flange、额外径向禁布 keepout。

## 读原生单板与联动核对

独立命令也接收文件夹工程的 project.eprj3、其所在目录或单个 .epcb2。给外壳加 thickness，并用 parts 按位号补充器件实体包络。可选 offset 为局部原点至实体中心的 [dx,dy]，底面先翻 y 后旋转。坐标、面和角度直接取自板图。下例保存为 shell.json，使用假设尺寸演示待核项。

~~~json
{
  "thickness": 1.6, "cavity": [-1,-1,19,17], "wall": 1.5,
  "top": 6, "bottom": 4, "allowance": 0.2,
  "parts": {"C1": {"w": 1.6, "d": 0.8, "height": 1.1}},
  "openings": [], "posts": []
}
~~~

~~~sh
python -B -X utf8 emr.py mech examples/M/native/project/project.eprj3 --enclosure shell.json
python -B -X utf8 emr.py check examples/plans/M.json --project examples/M/native/project/project.eprj3 --mech shell.json
~~~

`check --mech` 使用同一份 --project 原生工程，仍要求原有费用核对支持的完整导出集。查看板图对账和 mech 两个字段。单独分析工程可直接走 mech。报告入口 `report --mech` 收独立命令的标准输出，校验所附模型与结论一致后重画图，无需另传 SVG。报告复算只使用快照，无法确认其来源、同版性和实际装配，请保留输入与原始摘要，改版后重新生成。

工程读取核对单一 PCB 的索引 UUID，按原生 mil 转 mm，支持单个闭合直线 POLY 或轴对齐矩形板框，圆角板框用外接矩形并提示待核。圆形非金属化 PAD 孔按 (x,y) 升序编 H1、H2 等，含封装内孔。改版后先核对编号。支持常见矩形及圆焊盘、封装和板上直线铜、板上过孔。焊盘后缀为封装记录序号。偏移焊盘、铺铜、复杂填充、缺少封装或撤装占位等提示需复核。复杂轮廓、分区禁布、任意铜边需另行提供同版布局提取物。该入口不启动编辑器，不替代原生重开、严格检查及同版制造文件复核。

## 如何读数

- `rules` 列出所有判定，`issues` 保留 warn、error，`model` 为复算快照。pass 与 warn 退出 0，error 退出 1，输入或写出错误退出 2。release 始终为 false。数值比较用 1e−8 容差，净隙为负表示侵入，显示至 0.01，细值见 metrics。模型相切按零间隙记录，实际需要的工艺余量应单独预留。
- OPENING 给出 du、dv、中心偏移模长和单边最小净隙。侧壁按器件完整正投影，顶底按旋转轮廓。圆角矩形按内部矩形扫圆盘建模，将内核四角到开孔的最大有符号距离取负，再扣圆盘半径。PLUG 同理。REACH 以壁厚加接口相对内壁的内缩量算所需行程，最低为零。SWEEP 对从外壁到前缘的直插路径只报遮挡或待核，螺柱高度未知时按投影提示。
- HEIGHT 的容许高度等于对应盖板净空减余量。顶底插接件穿对应盖孔处用开孔和插合校核。MOUNT 按孔径与杆径之差的一半减中心偏心。KEEPOUT 用柱中心到各对象的有符号最短平面距离，减去柱、法兰、杆最大半径及附加禁布。
- 只核声明的等截面实体及直线插拔。斜置接口的整幅正投影可能比实际穿墙切片更宽。外壳外部障碍、卡扣、线缆弯折、螺纹承载、完整公差链、首件和实测均待另核。检查结果不构成采购、制造或通电许可。

~~~sh
python -B -S -X utf8 -m unittest discover -s tests -p test_mech.py
~~~
