# InstrUser_VeloSpectra · 1.4.0

[English](README.md) · **简体中文**

新增经过令牌验证的 GET /api/language 和 POST /api/language。参数 choice 可为 auto、zh-CN 或 en-US。语言偏好通过 velo/i18n.py 保存在当前用户目录，不属于仪器工程。

运行 `backend/dist/1.4.0/InstrUser_VeloSpectra/InstrUser_VeloSpectra.exe`。请将整个 InstrUser_VeloSpectra 文件夹保留在一起，包括同级的 `_internal` 目录。

新建工程默认使用 Ctrl+Q 触发全局急停。打开已有工程时沿用已保存的快捷键，可在「全局设置」中修改。

发布说明见 [1.4.0 版本说明](../docs/InstrUser_VeloSpectra-1.4.0.md)。Windows 便携包、安装程序、源码和校验清单在 `backend/dist`。安装版和便携版使用同一套程序文件。

### 1.3.0 按钮焦点框与代码整理

- 按钮被点击后带键盘焦点虚线框时仍能定位。常规匹配失败后在原位置逐像素比较，只放行多出或少了一圈细线的同一按钮，阈值不变。输入对象的确认按钮同样处理。
- 对象测试统一使用 /api/test/diagnose 和 /api/test/once。
- 工程文件格式和框图语义不变。

## 开发和测试

从仓库根目录按[运行及离线测试说明](../README.zh-CN.md#离线测试)配置 Python 与 Node.js。执行下方命令时，先切换到 backend 目录。

以下章节说明当前程序结构。用户操作和不同对象的设置详见[使用说明书](../InstrUser_VeloSpectra%20使用说明书.md)。

## 源码结构

| 文件 | 作用 |
| --- | --- |
| main.py | 程序入口：参数、日志、本机服务、独立窗口 |
| velo/server.py | 本机接口（只监听 127.0.0.1，令牌校验） |
| velo/engine.py | 执行引擎：逐框运行流程、监控处理、邮件命令 |
| velo/validation.py | 启动前的流程预检，不操作仪器 |
| velo/objects.py | 对象层：页面识别、导航、命令定位、图形读取 |
| velo/controls.py | 各类输入和输出控件的读数、写入、回读 |
| velo/menus.py | 多级菜单和下拉列表的展开、确认与收起 |
| velo/vision.py | 模板匹配、值框定位、OCR、坐标轴和曲线还原 |
| velo/capture.py、velo/window.py、velo/dpi.py | 截图、窗口枚举与绑定、DPI 设置 |
| velo/inputq.py、velo/input_language.py | 唯一发出键鼠事件的模块、急停热键、英文输入法切换 |
| velo/monitoring.py、velo/errwatch.py、velo/error_ack.py | 监控后台采样、报错检测、报错确认 |
| velo/registers.py、velo/data_ops.py、velo/conditions.py、velo/graph_samples.py、velo/probes.py | 寄存器、数据处理框、条件比较、图形采样点、探针 |
| velo/diagnostics.py | 对象测试（预览和一次性操作） |
| velo/mailer.py | 邮件发送、接收和本机保存的邮箱密码 |
| velo/product.py | 产品名称、版本号、用户数据目录 |
| tools/release.py、tools/md2docx.py | 发布打包、说明书转 docx |

## 运行

- 打包好的版本：双击 `dist\1.4.0\InstrUser_VeloSpectra\InstrUser_VeloSpectra.exe`，默认使用 WebView2 独立窗口，失败时使用默认浏览器。
- 源码运行（开发用）：

```powershell
# 工作目录为 backend
.\.venv\Scripts\python main.py                # 随机令牌，打开独立窗口
.\.venv\Scripts\python main.py --token dev --no-browser   # 固定令牌，地址 http://127.0.0.1:8765/?token=dev
```

页面必须从后台打开的地址访问（网址带 token）才会连上后台；直接双击 `frontend\index.html` 仍是模拟数据。

## 在前端里怎么测

1. 在「仪器信息」选择配置进程。在「页面」中截取主页并按需添加固定标签。
2. 在所需的子页面截取对应窗口，选择输入、输出或命令的所属页面，框选标签和值框或按钮。
3. 点击「测试」查看定位和读取结果。写入和执行命令需要单独确认。

## 接口（只监听 127.0.0.1，请求头 `X-Token` 或参数 `token`）

| 接口 | 作用 |
| --- | --- |
| GET /api/windows | 任务栏窗口列表 + 缩略图（缩略图不切换前台） |
| POST /api/windows/process | 按 PID 与创建时间列出当前候选窗口，多窗口时返回可用缩略图 |
| POST /api/snapshot | `{window}` 截取仪器窗口，返回 PNG dataURL |
| POST /api/test/once | 对象测试（只读定位和读数），/api/test/diagnose 另外返回诊断截图 |
| GET /api/selfcheck | 用合成图片跑一次 OCR，检查模型能否离线加载 |
| POST /api/register/current | 按工程、寄存器编号和定义查询当前值，不触发初始化 |
| GET /api/health | 显示器列表等 |

配置期的 window 包含 pid 和 created，截图时还要传入本次选中的 hwnd。流程初始化独立识别主页和分页面并绑定进程。

## 打包

在项目根目录查看 README.md、LICENSE 及 THIRD_PARTY_NOTICES.md。使用 backend/build_objects.ps1 -Setup 生成源码、便携包和安装程序。构建过程仅排除 OpenCV 的 FFmpeg 视频 DLL，不改动本地虚拟环境。保留老版本安装和工程文件。开发入口 build.ps1 可通过 -NoAdmin 关闭程序的管理员权限请求。

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1 -NoAdmin  # 开发测试
powershell -ExecutionPolicy Bypass -File build.ps1 -Setup    # 常规构建到 dist 目录，并生成安装包
```

## 集成测试

- `test_phase1.ps1` 会运行本地前端、流程与模拟邮件服务测试。先按仓库根目录说明安装测试依赖。
- `tests/test_errwatch.py` 和 `tests/test_dropdown_windows.py` 需要 Windows 桌面，必须显式运行。前者会启动并关闭测试窗口。
- `tests/run_demo.py` 等桌面集成脚本可能改变焦点或移动鼠标。请先确认测试对象和环境。
- 以旧版本号命名的测试用于保留回归覆盖，当前程序仍可执行这些测试。
