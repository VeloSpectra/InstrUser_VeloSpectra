# 菜单、下拉列表、单选、刻度控件和谱图

先看原图，再用参数和坐标标注。所有矩形均为 [x,y,宽,高]。下方为示例，实际项目须依截图重测。仅在用户明确指定操作时才把控制动作接入流程。若不确定按钮后果，保留定位信息，暂不设自动操作。

## 窗口观察与模拟器

用 capture 列出目标后，survey 可只读记录所选窗口及关联弹窗。在此期间让用户或已获授权的界面操作展示页面。它不主动发送键鼠，不会代替人工或模型判断哪些菜单可以安全展开。优先使用稳定的进程名，并核对 PID、句柄及窗口。只观察所需时段，主动避开登录页、隐私资料和其他项目。使用空的新目录。主窗口和独立窗口各自保存，最多 80 帧，帧清单记录相对主窗口原点及被跳过的原因。窗口内的下拉框或菜单应在主窗口展开截图中框选。

```powershell
& $py -B -X utf8 $tool survey --backend backend --match $process --pid $targetPid --hwnd $targetHwnd --output shots --seconds 15 --interval 0.5
& $py -B -X utf8 $tool inspect shots/frame-001.png --backend backend --scale 2
& $py -B -X utf8 $tool build spec.json new.json --backend backend --read --test-frame home check.png
```

--test-frame 可重复跟随页面 key 和相同物理尺寸、不同状态的完整截图。文件相对于命令工作目录。用它检验页面区分、固定标签、控件及读数，另给独立菜单和下拉列表提供各自帧。用输出对象读数比较异帧结果，避免把当前数值、选中状态、时间等误当固定图块。复测失败时检查诊断和原图，修正标注后重新生成，勿放宽阈值来掩盖错配。

用户要求验证本项目模拟器时，可使用同目录下的 simulator.py。它在新进程中单独建立原项目两种已核实的 Tk 模拟器，自动采集光谱仪设置弹窗、菜单和下拉状态，或磁场控制器的下拉状态、三个滑块位置及正反极性。不连接实机或现有进程。只支持校验和匹配的模拟器源码，不能用于加载任意外部程序。Windows 需项目虚拟环境、Tk 8.6 和源码，Tk 找不到 init.tcl 时可将当前进程的 TCL_LIBRARY、TK_LIBRARY 指向项目已有的 tcl8.6 和 tk8.6 目录。frames.json 保存页面相对几何、控件信息及附图文件名。默认只导出图片和清单。仅对这两台已知模拟器，可加 --project 自动使用配套标注、校验控件位置及多个选中状态并生成只读取数据的 project.json。查看命令输出并复核生成结果，尺寸变化或匹配失败时用当前截图重新标定，不能把示例坐标应用于其他软件。

```powershell
$probe = Join-Path $skillRoot "scripts/simulator.py"
& $py -B -X utf8 $probe spectrometer --backend backend --lang zh-CN --source "virtual instruments/src" --output demoS --project
& $py -B -X utf8 $probe magnet --backend backend --lang zh-CN --source "virtual instruments/src" --output demoB --project
```

## 多级菜单

将下面的对象放入所属页面的 menus 数组。入口 rect 来自未展开的所属页。每一步 image 表示该级菜单出现后的图像，rect 基于对应 image，中心应落在当级目标文字或图标上。步骤随工程存储原始截图。separate 为 true 时给出独立菜单窗口全图，class 若实测已知再填。为 false 时给出展开后的全页图，用 panel 框出本级菜单范围，排除相邻菜单。末级不能悬停。入口 action 默认单击，非末级默认悬停，末级默认单击。method 默认为图像匹配，也支持区域 OCR，后者必须指定唯一完整 text 和相应矩形。

```json
{"key":"setMode","name":"选择计数模式","rect":[116,32,51,17],
 "steps":[
  {"image":"setup.png","separate":true,"class":"#32768","text":"Measurement Mode","rect":[21,25,138,18]},
  {"image":"modes.png","separate":true,"class":"#32768","text":"Scope (counts)","rect":[22,5,92,17]}
 ]}
```

命令引用和页面 enter、exit 都可使用菜单的 key。进入设置弹窗时可只标定一级 Device Settings 菜单，把该菜单 key 用作弹窗的 enter，并在弹窗配置取消按钮作为 exit。独立对话框用“弹窗”类型，不要把它改成“分页面”来强行使用 goto。可按用户要求用 click 调用菜单。入口和中间项必须只执行展开动作。

## 下拉列表

下拉输入的 box 仅框显示值，trigger 框点击区域，默认点击值框。list.image 是展开后的截图，list.rect 是列表在该图内的区域，list.origin 是独立列表窗口相对所属页窗口左上角的坐标，不能用鼠标坐标。若所属页是弹窗，须从主窗口坐标中再减去该弹窗的相对位置。页内列表用 separate 为 false 并省略 origin。options 按可见顺序填写，不可编造未展开或未滚动到的内容。不能见全时说明限制。

```json
{"key":"trigger","name":"触发模式","type":"下拉","label":[11,48,92,22],"box":[174,48,127,22],
 "trigger":[306,48,14,22],"list":{"image":"dialog_combo0.png","separate":true,"origin":[171,73],
 "rect":[1,1,151,56],"options":["Software","External rising","External falling"],
 "variants":["dialog_combo0_row1.png","dialog_combo0_row2.png"],"widths":[92]}}
```

多状态 OCR 需要 --backend。variants 为其他选中状态的同尺寸展开截图。若 OCR 拆行或拼接，按实际文字边界给出最多 9 个更窄的候选宽度 widths，保留全部字符。脚本优先使用原宽度，再依次尝试候选，所有截图中的文字、顺序及唯一性都一致才写入工程。仅原始列表预览图写入工程。若只有单帧，省略 variants 和 widths，可将 OCR 难认项替换为 {"name":"10","rect":[1,19,68,17]}。此处矩形相对于裁好的列表预览图，须保留整行尾部以区分 10 和 100，单帧模板无法保证其他高亮状态也匹配。

## 单选组、滑块和进度条

使用 InstrUser_VeloSpectra 1.4.0及对应后端。以下数字仅示意标注格式。对新仪器重新量取原图像素。

### 单选组

```json
{"key":"lamp","name":"光源选择","type":"单选","label":[14,40,100,19],"box":[21,62,308,84],
 "marker":[23,76,15,14],"options":[["Halogen Light","Deuterium Lamp"],["Hg Ar","Power Off"]]}
```

- box 框住整组等距选项，不含组标题或边框。先从左到右，再从上到下。逐格检查中心是否可以点击。marker 只裁一枚已选中的圆点，必须完全位于某个分格内。若不同选项间距不等，不要猜点击坐标。
- options 优先使用二维数组，也可写作 `"Halogen Light; Deuterium Lamp\nHg Ar; Power Off"`。英文和中文分号都能分列。名称内部空格原样保留，不按空格拆分。行列数由矩阵推导，也可同时给出 rows、cols 核对。禁止重名、空格子、名称内含分号、缺列或跨格标记。下拉列表继续使用自己的 options 数组。
- 用 --backend --read 检查 radio 中的行列号和选项名，再用不同选中状态的 --test-frame 核对顺序。读取不改变选项。只有经用户授权才创建 `{"set":["lamp","Deuterium Lamp"]}`，传完整名称。

### 水平线性刻度

```json
{"key":"fieldSet","name":"滑块设定 (mT)","type":"滑块","label":[32,243,89,18],
 "box":[34,264,430,16],"thumb":[234,265,30,14],"mode":"拖动","scale":{"ticks":[25,281,448,17]}}
```

```json
{"key":"completion","name":"扫描进度 (%)","type":"进度条","label":[512,335,34,23],
 "box":[553,341,556,12],"fill":"#6750A4","scale":{"left":0,"right":100}}
```

滑块放入 inputs，进度条放入 outputs。box 是完整横向行程，thumb 只包含手柄，fill 是实际填充颜色。thumb 和 fill 二选一。拖动滑块必须提供 thumb，点击模式可用填充色。confirm 可为确认按钮矩形。回读误差 tolerance 使用当前单位，默认留空按一个像素计算。

- 未提供 scale 时使用 0 到 1 的比例。不要把旧工程的比例解释为物理量。
- ticks 框住轨道上方或下方一整行数字，包含左右端、负号和小数点，避开轨道、标签和单位。用 --backend 识别并检查 scales 的左右端值。端点不清晰、标签位置不对应或量程非线性时暂停该控件的生成。
- 量程和方向已知时用 left、right，可从大到小。生成前校验固定写入和列表的范围。动态数据线和运行时变化的量程须由运行环境复核。
- 每个状态都要比对屏幕数字和位置读数。若可用行程为 400 像素、跨度为 2000 mT，单像素对应 5 mT。需要精确设定读数时单独标定仪器数字显示框。

### 生成回读框图

在同一页的 outputs 中加 `{"key":"polarityNow","name":"当前极性","readback":"polarity"}`。使用 `{"read":"polarityNow"}` 即可连接后续数据线。单选和下拉按文本输出，滑块按所选单位输出数值。

也可以直接写 `{"readback":"polarity","as":"pol"}`，生成器查找同一输入唯一的关联输出，没有时自动创建。多次引用复用同一对象。若存在多个关联输出，请用 read 指定。已关闭“允许读取当前值”的对象需要用户复核。要把读数写到文本寄存器 direction，后接 `{"write":["direction","$pol"]}`。使用 compose 时也支持该写法，原始工程保持不变。

## 谱图

对单条彩色曲线，绘图 box 排除刻度文字、图例和单位。动态缩放时使用 ticks 的 x、y 两个刻度区，至少各两条清楚刻度。只有已知轴固定才可改用 ranges 数组，依次填 X 左、X 右、Y 下、Y 上的边界值，必须对应实际框边。xscale 和 yscale 默认为线性，可显式改成对数。color 默认 auto，按彩色轨迹跨越的列数挑选，颜色不明确时指定实测 #RRGGBB。自动选色默认容差 10，手动颜色默认 40，可用 tolerance 明确覆盖。samples 为 X、Y 两数组的最大点数，1 至 100000，不插值补点。取色或 OCR 校验需要 --backend --read。

```json
{"key":"curve","name":"光谱曲线","type":"谱图","label":[725,94,83,21],"box":[383,119,775,489],
 "ticks":{"x":[364,611,812,21],"y":[341,119,40,486]},"samples":256,
 "compare":[{"quantity":"峰值","ref":"intensity","tolerance":450}]}
```

在流程里用 {"curve":["curve","X值数组","Y值数组"]}。首项是输出 key，后续可选峰值、峰位、最小值、最小值位置、平均值、面积、半高宽及两种数组。每一项生成一个数据出口。统计量使用全部像素列。compare 可选，ref 须引用同页独立数字结果框，tolerance 为相应物理单位的绝对误差，只在生成时对原图和复测帧检查，不添加运行时监控。容差要依据图像分辨率和用户要求。曲线还原存在像素误差，峰值标注文字、宽峰、噪声都会影响统计量。有仪器原生数值时优先单独读取结果框，对曲线仅取 X、Y 数组。截图读数不能当成仪器原始采样点。
