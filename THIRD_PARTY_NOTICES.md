# InstrUser_VeloSpectra 1.3.0 第三方软件与授权声明

2026-12-16

本项目的原创程序按 GNU GPL 第 3 版（仅此版本）发布。完整条款见 LICENSE。第三方程序、模型、运行库、图标和仪器界面的权利归各自权利人所有，以下清单不改变其许可。发布目录 licenses 内列出本次构建的组件版本、来源及从安装包提取的许可和版权文件。若上游文件涵盖多个可选组件，其说明不等于每一项均已装入本版。

## 编辑器与桌面窗口

- Drawflow 的 JS 和 CSS 由 Jero Soler 发布，Copyright (c) 2020 Jero Soler，MIT。全文见 frontend/lib/Drawflow-LICENSE.txt 或发布目录 licenses/Drawflow/LICENSE.txt。https://github.com/jerosoler/Drawflow
- pywebview 使用 BSD 3-Clause。它调用的 Microsoft Edge WebView2 SDK、加载器和运行时适用微软各自的条款。WebView2 Runtime 由 Windows 环境提供。使用系统默认浏览器时可通过 --no-browser 启动本机服务并自行连接。SDK 许可见 https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3856.49/License
- Python.NET、clr-loader、pywin32 等保留各自声明。Microsoft Visual C++ 运行库受微软再分发条款约束。https://learn.microsoft.com/cpp/windows/redistributing-visual-cpp-files
- proxy_tools 0.1.0 的包元数据标注 MIT，源码头注明源自 Werkzeug、BSD，(c) 2013 Armin Ronacher，Jonathan Tushman 于 2014 年改编。两项信息均予保留，重新发布前请核实上游授权。https://pypi.org/project/proxy-tools/

## 识别与运算

- OpenCV 及 opencv-python-headless 包装代码分别保留原始声明，见 licenses/opencv-python-headless。开发用 wheel 可能附带 LGPL 控制的 FFmpeg 视频插件。本版 Windows 构建排除 opencv_videoio_ffmpeg*.dll，保留上游原始声明。旧版和自行重新打包的版本应按实际文件另行核查。https://github.com/opencv/opencv-python
- RapidOCR 与随附的 PaddleOCR 模型按其各自 Apache-2.0 条款使用。检测、分类与识别模型的权利归属和来源见随包 MODEL_LICENSES.md。ONNX Runtime 的 MIT 声明和第三方公告另附。https://github.com/RapidAI/RapidOCR 和 https://github.com/microsoft/onnxruntime
- Shapely 使用 BSD 许可，所附 GEOS 库适用 LGPL，详见 LICENSE_GEOS。对应上游源码见 https://download.osgeo.org/geos/ 。不得妨碍用户依相应许可替换库或调试其修改。FlatBuffers 使用 Apache-2.0，https://github.com/google/flatbuffers 。NumPy、Pillow、pyclipper 等依上游许可。
- Python 解释器依 PSF 等条款提供。FastAPI、Starlette、Uvicorn、Pydantic、MSS、psutil 等相关依赖见组件清单。PyInstaller 加载器适用其 GPL 例外，详见 https://pyinstaller.org/en/stable/license.html 。使用 Inno Setup 编译安装程序时还需遵守其构建工具许可。

## 分发范围

使用者自行建立的工程 JSON、实验数据和截图不会仅因使用本程序就自动采用 GPL。未经授权，请勿发布包含第三方受限内容、账号信息或真实仪器现场数据的文件。本项目不授予仪器厂商商标或其软件的再分发权。

source 文件夹中的源代码包包含项目源码及构建脚本。发布者仍应按实际分发的依赖版本核对许可证兼容性、二进制再分发权限、对应源码提供及其他义务。上游链接仅用于溯源，不能替代必须随附的材料。此清单不是对所有依赖的法律合规认证。
