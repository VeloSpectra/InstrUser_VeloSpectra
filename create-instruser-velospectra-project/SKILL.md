---
name: create-instruser-velospectra-project
description: Generate and validate InstrUser_VeloSpectra 1.4.0 automation projects from instrument screenshots, scan requirements and existing configurations. 支持中英文工程、界面标定、流程生成、联合采集、监控、仿真和验证。
---

# InstrUser_VeloSpectra 1.4.0

Read the [English guide](Guide.en-US.md) for English requests. 中文请求请使用[中文指南](Guide.zh-CN.md)。Follow the selected guide and its linked references. The same scripts accept both languages. Preserve original object names, target captions, identifiers, OCR strings and provided values verbatim. Keep old project files intact. Never operate equipment without explicit authorization.

全局界面语言与被测窗口语言相互独立。保留用户的原始名称、标定截图、标识符、OCR 字符串和数据值，保留原始工程，未经明确授权不得操作仪器。

Use the matching backend to check generated files. INSTRUSER_LANG can be set to en-US or zh-CN for command-line feedback. Select the model template with --lang en-US or --lang zh-CN. Both reference spectrometer projects use the original English SpectraLab screenshot layout. Use the matching language when reproducing a calibration.

命令行通过 INSTRUSER_LANG 选择提示语言，模拟器标定通过 --lang zh-CN 或 --lang en-US 选用模板。光谱仪内置模板沿用英文窗口，重放该模板时请以 --lang en-US 启动光谱仪。手动标定时可使用任一语言。必须使用配套后端检查生成结果。
