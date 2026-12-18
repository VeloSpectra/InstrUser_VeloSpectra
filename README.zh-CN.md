# InstrUser_VeloSpectra

[English](README.md) · **简体中文**

[下载 1.4.0](https://github.com/VeloSpectra/InstrUser_VeloSpectra/releases/tag/v1.4.0) · [观看三台仪器联动演示视频](https://www.bilibili.com/video/BV1eNUbzGEFf/)

**1.4.0 双语版** · 同一程序支持简体中文和英文。顶部按钮立即切换，全局设置可恢复“跟随系统”。界面语言不会改变已保存的工程内容。若切换了目标仪器软件的显示语言，请先核对标定。开发者请同时维护 frontend/locales 中的两份 JSON，运行 `python backend/tools/languages.py` 更新离线资源。

Windows 仪器自动化项目，当前版本 1.4.0。通过窗口截图、OCR、图像匹配和可视化框图控制仪器软件。请先在模拟仪器上核对读数和动作，并确认急停快捷键可用。新工程默认使用 Ctrl+Q。

以三台仪器联动为例，可以让运动台依次移动到指定位置，确认到位后采集光谱和光斑峰值。你可以手动标注界面控件、连接框图，也可以让大模型根据截图、操作要求和[工程生成说明](create-instruser-velospectra-project/SKILL.md)生成 JSON，再用桌面程序检查并运行。

- [使用说明书](InstrUser_VeloSpectra%20使用说明书.md) · [可导入的示例工程](examples/InstrUser_VeloSpectra-1.4.0-Examples-zh-CN.json)
- [五台模拟仪器](virtual%20instruments/README.zh-CN.md) · [后端结构和接口](backend/README.zh-CN.md) · [1.4.0 版本说明](docs/InstrUser_VeloSpectra-1.4.0.md)

## 使用便携版

完整解压 Windows 便携包，保留同目录下的 `_internal` 文件夹，双击 `InstrUser_VeloSpectra.exe`。也可运行安装程序。安装包和便携包均包含使用说明书、示例、许可文件及对应项目源码。中英文共用安装目录，同一时间只运行一个实例。

## 从源码运行

需要 Windows x64、CPython 3.12 和 PowerShell 7。独立窗口使用 WebView2。以下命令均从仓库根目录执行。

```powershell
py -3.12 -m venv backend/.venv
$python = ".\backend\.venv\Scripts\python.exe"
& $python -m pip install -r backend/requirements-build.txt
& $python backend/main.py
```

先启动需要的模拟仪器，在桌面程序中打开工程，确认窗口、标签和动作。不同的屏幕缩放设置可能需要重新标定。不要直接运行来自不可信来源的工程。

## 离线测试

关闭程序后运行下面的后端单元测试和三组模拟器截图回放。回放数据位于 `backend/tests/fixtures`，无需安装旧版本或连接仪器。

```powershell
$python = (Resolve-Path .\backend\.venv\Scripts\python.exe).Path
Push-Location backend
try {
    & $python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
    & $python -B -X utf8 tests/check_fivelab_perf.py
    & $python -B -X utf8 tests/check_1221_frames.py
    & $python -B -X utf8 tests/check_text_frames.py
} finally {
    Pop-Location
}
```

前端测试使用 Node.js 24 和 jsdom。只需在开发环境安装，桌面应用无需 Node.js。

```powershell
npm ci --ignore-scripts
npm test
```

其他桌面集成脚本可能移动鼠标或关闭模拟器，请在隔离环境中按需运行。

## 打包

```powershell
# 生成便携版、对应源码、示例和 SHA-256 校验清单
.\backend\build_objects.ps1
# 如需安装程序，先安装 Inno Setup 6
.\backend\build_objects.ps1 -Setup
```

使用干净的工作目录构建。输出位于 `backend/dist`。打包时跳过 OpenCV 的 FFmpeg 视频插件，并检查是否有相关 DLL 残留。只需要源码包时，可运行 `& $python -B backend/tools/release.py source`。修改文档后可用 `backend/tools/md2docx.py` 从 Markdown 重新生成 Word 说明书。

提交前用 `git status` 和 `git diff --cached` 核对文件。请勿提交本机日志、浏览器缓存、邮件凭据、真实仪器截图或私人实验工程。二进制安装包和录屏应与 Git 源码分开管理。

## 许可与权利

Copyright (C) 2026 InstrUser_VeloSpectra contributors

本项目中由贡献者享有授权权利的原创程序、构建脚本、示例及随附说明采用 GNU General Public License 第 3 版，仅限该版本（SPDX-License-Identifier: GPL-3.0-only）。允许按条款运行、复制、研究、修改及再分发，包括商业使用。发布修改版时须标明修改和日期，保留相应声明，向接收者按 GPLv3 提供相应权利及完整对应源码。具体以 [LICENSE](LICENSE) 英文原文为准。

在适用法律允许的范围内，本程序按现状提供，不作任何担保，包括适销性或特定用途适用性的默示担保。请自行确认自动化动作符合仪器厂商要求。软件急停不能取代设备的硬件安全措施。

第三方依赖、图像、商标和模型保留各自权利，见 [第三方声明](THIRD_PARTY_NOTICES.zh-CN.md)。使用本工具建立工程不会自动改变用户对 JSON、截图或采集数据的权利。对外分发前应确认项目权属、第三方授权与源码交付义务。项目没有为闭源依赖另行增加 GPL 例外。
