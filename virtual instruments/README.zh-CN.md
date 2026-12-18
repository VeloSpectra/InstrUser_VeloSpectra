# 模拟仪器（InstrUser_VeloSpectra 测试用）

[English](README.md) · **简体中文**

五台模拟器共用一套程序文件。启动时读取主程序的语言偏好，也可以用 `--lang zh-CN` 或 `--lang en-US` 单独指定语言。窗口打开后保持语言不变。用旧版光谱仪或冷台标定时请指定英文，磁场、运动台和光斑按原标定选择。

仓库包含 5 台模拟仪器的源码。按[主项目说明](../README.zh-CN.md)建立 Python 环境后，在仓库根目录运行下面的命令。运行源码需要带有 Tcl/Tk 的 Python。

~~~powershell
# 直接运行光谱仪
.\backend\.venv\Scripts\python.exe ".\virtual instruments\src\spectrometer.py"
# 可选，将五个程序打包到本目录
& ".\virtual instruments\src\build.ps1"
~~~

构建脚本会先检查 Tcl 能否初始化，再检查每个 EXE 中的 Tk 组件。若检查失败，请选用带 Tcl/Tk 的完整 Python 安装，或在当前 PowerShell 会话中将 TCL_LIBRARY 和 TK_LIBRARY 分别指向该 Python 配套的 tcl8.6 和 tk8.6 目录。

打包后双击对应的 EXE 即可运行。每个用不同的界面风格，都带标准菜单栏、数值输入、曲线输出、指示灯和各种弹窗，并且有一个「模拟 / 模拟故障」菜单，可以随时制造报错来测试错误监控。

| 程序 | 窗口标题 | 风格 / 语言 |
|---|---|---|
| Spectrometer.exe | SpectraLab 3000 - Spectrometer Control | 经典 Windows 灰色界面，双语 |
| Beam Profiler.exe | BeamView 光斑分析仪 v2.3 | 深色科技风，双语 |
| Motion Stage.exe | MotionPro 三轴位移台控制器 | 工业浅色面板，双语 |
| Cryo Stage.exe | CryoStage TC-500 Temperature Controller | 复古仪器前面板（七段数码管），双语 |
| Magnet Controller.exe | MagCtrl 磁场控制器 | 现代扁平卡片风，双语 |

说明：单文件 EXE 启动时会先解压，所以第一次打开要等 1～3 秒；任务管理器里每个程序显示为两个同名进程，这是正常的，窗口属于其中的子进程。

## 光谱仪 SpectraLab 3000

- 输入：积分时间输入框 + Apply（回车也生效）、平均次数 / Boxcar 的 Spinbox、复选框（扣暗噪声、电子暗噪声校正）、光源单选（Halogen / Deuterium / Hg-Ar / Off）、显示范围输入框、测量模式下拉框（Scope / Absorbance / Transmittance）。
- 按钮与快捷键：Start（F5）、Single（F6）、Stop（F7）、Store Dark、Store Ref、Save（Ctrl+S，会弹出保存文件对话框，导出 CSV）。
- 输出：实时光谱曲线（带峰值标记）、Results 区四个读数（峰值波长、峰值强度、FWHM、积分计数）、指示灯（Acquiring / Saturated / Connected / Lamp）、状态栏、扫描进度条、事件日志列表。
- 对话框：Settings > Device Settings…（模态对话框，含下拉框、输入框、OK / Cancel / Apply）。
- 弹窗：积分时间超出 1～10000 ms、Absorbance 模式没有参考谱、勾选扣暗但没存暗谱、光源关闭时存参考（是/否）、未连接时开始采集等。
- 模拟故障：Lamp Failure、Force Saturation、USB Communication Error（报错弹窗，需要 File > Connect Device 恢复）。

## 光斑分析仪 BeamView

- 输入：曝光时间滑块和输入框 + 设置、增益滑块、自动曝光 / 扣除背景复选框、帧率下拉框；菜单里调色板单选（彩虹 / 热度 / 灰度）和十字线 / 椭圆显示开关。
- 按钮：开始、停止、单帧、采集背景、保存（PNG）；空格键切换开始 / 停止。
- 输出：伪彩色光斑图像 + 色标、X / Y 剖面曲线、分页选项卡（测量结果 / 相机设置 / 日志）、质心、D4σ 宽度、椭圆度、峰值、饱和度、帧率，指示灯（饱和 / 光斑丢失 / 相机）。光斑会缓慢漂移，可在菜单关闭。
- 弹窗：曝光时间超出 0.1～50 ms、未采集背景就勾选扣除背景、光斑丢失警告。
- 模拟故障：激光器关闭 / 打开（触发「光斑丢失」）、相机连接中断（报错，之后用「重新连接相机」恢复）。

## 运动台 MotionPro（X / Y / Z 三轴）

- 移动方式单选：**绝对位置**（输入目标坐标）或 **相对位置**（输入增量，可为负，0 表示该轴不动）；三个目标输入框 + 「移 动」按钮（回车或 Ctrl+M 也可）。
- 点动：每轴 ◀− / +▶ 按钮，步长下拉框（0.001～10 mm）；速度滑块 0.1～20 mm/s；每轴单独回零或全部回零。
- 输出：三个大号位置读数（菜单里可切换 mm / µm）、每轴指示灯（已回零 / 运动中 / 限位 / 报警）、XY 平面示意图（蓝点是当前位置，红十字是目标）、Z 高度条、位置列表表格（保存当前位置 / 前往选中位置 / 删除）、运行日志、状态栏（运动中 / 到位）。
- 软限位：X、Y 为 0～100 mm，Z 为 0～25 mm，超出弹出报错并取消移动。
- 上电后各轴未回零，第一次移动会弹出「是否先回零？」的是/否对话框。
- 急停按钮（或 Esc）：立即停止并弹出警告，之后必须点「复位」才能再动。
- 模拟故障：X 轴驱动器报警（报错弹窗，需复位并重新回零）、Z 轴触发限位开关。

## 冷台 CryoStage TC-500

- 输入：设定温度输入框 + SET 按钮（回车也可）、升降温速率 Spinbox（°C/min）、模式单选（Ramp 按速率 / Fast 最快）、加热量程下拉框（Off / Low / Medium / High，分别限速 0 / 2 / 10 / 50 °C/min）、RUN / HOLD / STOP 按钮（F9 = RUN）。
- 行为：RUN 之后温度按速率逐渐变化，到达附近会有一点超调，然后稳定；在设定值 ±0.1 °C 内保持 10 秒后 STABLE 灯亮。STOP 后加热关闭，温度慢慢回到室温。
- 输出：PV / SP 为七段数码管（画出来的，不是文字，用来测试 OCR 难度）、指示灯（HEATER / RAMPING / STABLE / ALARM / LN2 LOW / LOGGING）、加热功率柱和百分比、状态文字（STATE: RUN / RAMPING 等）、温度-时间趋势曲线（可选 2 / 10 / 30 分钟）、消息框。
- 菜单：Setup > PID Parameters…（对话框）、Display Unit（°C / K）、File > Start Logging to CSV。
- 弹窗：E-03 设定值超出 -190～400 °C、E-04 速率超出 0.1～50 °C/min、加热量程为 Off 时运行的警告。
- 模拟故障：W-07 液氮低（警告弹窗 + 灯闪烁，最低只能到 -150 °C）、E-10 传感器断路（报错弹窗，数码管显示 OPEn / Err，用 Clear Sensor Fault 恢复）。

## 磁场控制器 MagCtrl

- 输入：目标磁场输入框（回车 = 开始）、滑块设定（-1000～+1000 mT，和输入框联动）、快捷设定按钮组（-500、-100、0、+100、+500、+1000）、扫场速率输入框（0.1～50 mT/s）、极性单选、运行模式下拉框、「到达后自动保持」复选框；按钮：开始、暂停、归零、复位。
- 行为：开始后磁场按扫场速率线性变化，接近目标时有阻尼振荡，在目标 ±0.05 mT 内保持 5 秒后判为稳定，顶部状态标签变为「已稳定」。
- 输出：大号磁场读数、电流、电压、线圈温度、指示灯（扫场中 / 已稳定 / 保持 / 失超 / 过温）、进度条、磁场-时间曲线（含目标值虚线和图例）、状态栏。菜单里可切换单位 mT / Gs / Oe / T。
- 弹窗：超出 ±1000 mT、速率超范围、目标超过 800 mT 时的「高场确认」（是/否）、归零确认、磁场不为 0 时退出的确认。
- 多级菜单（用于测试菜单命令）：工具 > 标记 > 添加标记 > 通道 A / B / C，每点一次对应计数加 1；工具 > 标记 > 清除标记；工具 > 刷新曲线。计数显示在状态栏右侧「标记  A=0  B=0  C=0」。
- 模拟故障：磁体失超（报错弹窗，磁场快速衰减，线圈温度降到 6 K 以下才能复位）、电源过温（警告，输出冻结）。

## 源代码与重新打包

`src\` 里是源代码（只用 Python 自带的 tkinter）：

- `common.py`：共用的曲线图、指示灯、七段数码管小部件
- `spectrometer.py`、`beam_profiler.py`、`motion_stage.py`、`cryo_stage.py`、`magnet.py`：5 个仪器
- `selftest.py`：自动测试，逐个打开仪器、执行操作并检查结果、截图（运行时会弹出窗口并占用几分钟屏幕）
- `build.ps1`：重新打包，`powershell -ExecutionPolicy Bypass -File build.ps1`，默认借用 `backend\.venv` 里的 PyInstaller
