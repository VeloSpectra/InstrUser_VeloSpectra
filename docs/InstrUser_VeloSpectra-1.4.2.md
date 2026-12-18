# InstrUser_VeloSpectra 1.4.2

**English · 简体中文**  
December 18, 2026 · Windows x64 · Maintenance release for 1.4.0

## English

Resistance to people using the computer while a flow runs:

- New: while each click, drag or keystroke is sent, the program briefly blocks your mouse and keyboard (usually well under 1 second) so accidental input cannot interrupt the action. Typing a number is blocked from the click on the box to the confirm key. The emergency-stop hotkey still works during a block. No administrator rights are needed. Global setting "Block keyboard and mouse during actions", on by default.
- New: while a dropdown list or a multi-level menu is open, and during a slider drag, input is always blocked, even when the setting above is off, because a click anywhere else would close the list or break the drag.
- New: right after a block ends, a click made before the mouse has moved again is discarded, because the pointer is still where the program left it and the click would land on the instrument.
- New: an action that was cancelled before anything was sent is retried instead of failing the flow. This covers button clicks, the first click of an input, slider drags, confirm buttons, typing that lost focus before the confirm key, and menus that could be confirmed closed (restarted from the entry). The program waits until the mouse has been still for 1.5 seconds first. The number of retries is the global retry count.
- New: when another program pops up a window or takes the foreground during a running flow and a step fails because of it, the step is retried after the instrument window is brought back to the front. Writes are redone from the start; a button or final menu item that may already have been pressed is never pressed again.
- Fixed: a screenshot taken at the moment the instrument window lost focus is retaken instead of failing the step.

Dialog fixes (previously built as 1.4.1):

- Fixed: a flow could stop with an internal error (`int() argument ... 'NoneType'`) when a value was read while a just-closed dialog was still being destroyed.
- Fixed: reading a value on the parent page right after a dialog button closed the dialog could silently return a wrong number. After a command on a dialog page, the program now waits until the dialog has gone and the remaining windows have stopped changing (at most about 3.5 seconds).
- Fixed: outputs that read an input's current value are now retried like other outputs.

Projects, settings and calibrations from 1.4.0 work without changes.

## 简体中文

流程运行时有人使用电脑的抗干扰能力：

- 新增：每次点击、拖动、键入的瞬间暂时屏蔽鼠标和键盘（通常远不到 1 秒），防止误碰打断操作。数字输入从点击输入框到确认键全程屏蔽。屏蔽期间急停热键仍然有效，不需要管理员权限。全局设置“操作瞬间屏蔽键鼠”，默认开启。
- 新增：下拉列表或多级菜单展开期间以及滑块拖动期间始终屏蔽键鼠，即使上面的设置已关闭，因为点别处会把列表关掉或打断拖动。
- 新增：屏蔽刚结束、鼠标还没重新移动时的点击会被丢弃，因为此时光标还停在程序留下的位置，这一下会点到仪器上。
- 新增：操作在发出前被取消时自动重试，不再直接让流程失败。包括按钮点击、输入的第一下点击、滑块拖动、确认按钮、确认键发出前失去焦点的键入，以及能确认已收起的菜单（从入口重来）。重试前等鼠标连续静止 1.5 秒，次数为全局重试次数。
- 新增：流程运行中别的程序弹出窗口或抢走前台导致某一步失败时，把仪器窗口重新置前后重试。写入从头重做；可能已经按下的按钮和菜单末级不会重按。
- 修复：截图瞬间仪器窗口失去焦点时重新截图，不再让该步骤失败。

弹窗相关修复（此前以 1.4.1 构建）：

- 修复：弹窗刚关闭、窗口仍在销毁时读取数值，流程可能因内部错误（`int() argument ... 'NoneType'`）停止。
- 修复：弹窗内按钮关闭弹窗后立即读取父页面数值，可能静默读错。现在弹窗页面上的命令执行后，会等弹窗消失且其余窗口画面稳定后再继续（最长约 3.5 秒）。
- 修复：读取输入当前值的回读输出，现在与普通输出一样按全局重试次数重试。

1.4.0 的工程、设置和标定可直接使用。
