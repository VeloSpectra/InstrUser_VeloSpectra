# InstrUser_VeloSpectra User Guide

Version 1.4.0, December 2026

InstrUser_VeloSpectra operates Windows instrument software by reading the screen and sending mouse and keyboard input. Connect blocks to change parameters, click controls, read values, evaluate conditions and respond to dialogs or crashes. You can send email when something goes wrong. No vendor SDK is required for a recognizable interface.

**Start with a simulator.** Verify window recognition, readings and actions before controlling equipment. New projects use **Ctrl+Q** for emergency stop. Check Settings for the shortcut in an existing project.

## 1. Installation and startup

### 1.1 System requirements

- Use 64-bit Windows 10 or 11 with Microsoft Edge WebView2 Runtime. Windows 11 normally includes it. Many Windows 10 systems have it with Edge. If a desktop window cannot open, the application falls back to a browser. Install WebView2 to restore the desktop window.
- Email requires access to your mail server. OCR runs locally, including offline. The packaged application includes Python.

### 1.2 Installation

Save your work and close VeloSpectra or InstrUser_VeloSpectra before upgrading. For portable use, extract all of `InstrUser_VeloSpectra-1.4.0-Windows.zip`. Keep `_internal` beside `InstrUser_VeloSpectra.exe` and double-click the executable.

1. For a standard installation, open `InstrUser_VeloSpectra-Setup-1.4.0.exe`. Approve the Windows prompt after verifying the file.
2. Select the installation folder. The default is `C:\Program Files\InstrUser_VeloSpectra`. You can create a desktop shortcut.
3. Launch the program from Setup or the Start menu. The Start menu group includes a shortcut to this guide in the installation folder.

To uninstall, choose InstrUser_VeloSpectra in Windows Settings under Apps, or use its Start menu uninstaller. Your saved projects remain in place.

### 1.3 Startup

Use the shortcut or Start menu. Run the instrument and automation programs at the same privilege level. Only one instance runs at a time. Opening it again brings the existing window forward. Closing the window asks for confirmation and stops any active flow before exit.

### 1.4 Display settings

You can use multiple monitors with different scaling factors. After calibration, **keep the instrument display resolution, scale, window size and layout unchanged**. Moving a window is usually fine. Resizing can invalidate reference images.

### Interface language

Click **English** or **简体中文** in the top bar to switch immediately. Under **Settings → Interface language**, choose System default, 简体中文 or English. On first launch, Chinese Windows display languages select Simplified Chinese. Other languages select English. The preference is stored in `%LOCALAPPDATA%\InstrUser_VeloSpectra\language.json` for the current user. Keyboard input language is a separate setting.

The application keeps the open project, unsaved edits, names, measurement values, screenshots and OCR targets intact. Custom data in older projects remains in its original language. The sample files have zh-CN and en-US suffixes.

Open simulators keep their current language until restarted. The instrument and editor can use different languages. If the target software changes language, layout or display scaling, check page labels, option text and menu calibration before running a flow. The built-in spectrometer templates use the English window.

![Interface language in Settings.](docs/en-US/img/language.png)

## 2. Key concepts

| Term | Meaning |
|---|---|
| Project | One JSON file stores instruments, objects, screenshots, flows and settings. Use New, Open, Save and Save As. Mail passwords stay on this computer. |
| Instrument | One instrument application's main window. A project can contain several instruments. |
| Object | A page, button command, menu command, input, output or error belonging to an instrument. Notifications and registers are shared across the project. |
| Register | A global variable that any flow can read or write. |
| Flow | A sequence of blocks in one tab. Solid wires control execution. Dashed wires carry numbers, text, arrays, tables and other data. |
| Monitor | A block that watches a condition while the main flow runs. A trigger pauses the main flow so the handler can run. |

Use **Object Editor** for instruments and objects, **Flow Editor** to build and run flows, and **Settings** for mail, emergency stop and recognition.

## 3. Object Editor

The first row of tabs selects an instrument, Register or Notification. For an instrument, the second row selects an object category and the third selects the object. Shared registers and notifications need only two levels. Use **+** to create an entry, then edit its fields. Tests can interact with the selected instrument. Read the confirmation before any action.

### 3.1 Instrument

![Select the instrument process and refresh the list after opening a window.](docs/en-US/img/01-instrument.png)

1. Open the instrument software.
2. Under Process, choose its window. Select Refresh to update the list.
3. Configuration identifies the process by PID. If multiple windows belong to it, choose the correct thumbnail. At run time the program recognizes the page again and binds the process ID and creation time. Restart the flow if the instrument application restarts.

### 3.2 Pages

![Home page with reference image controls and a guide to selecting labels.](docs/en-US/img/02-page.png)

Each button, input and output belongs to a page. A page identifies the currently displayed instrument view.

- **Home** is the main view. Every instrument has exactly one.
- **Subpage** is another view in the main window, such as Settings. Its entry command belongs to the parent and its exit command belongs to the child. Each automatic transition waits for the destination to settle.
- **Dialog** is a separate window, such as an error or confirmation prompt.
- **Reference image** captures the window. Select distinctive fixed text or icons. The program compares the whole page first. If that fails, all fixed labels must match. A common logo, persistent tabs or changing numbers alone are poor identifiers.

> Open and capture each view in turn. Keep the pointer away from buttons so hover highlights do not become part of the image.

### 3.3 Button commands

![A command uses the reference image of its assigned page.](docs/en-US/img/03-command.png)

1. Choose the page. The editor uses its screenshot automatically.
2. Select the button including its label, keeping the rectangle inside the border.
3. Choose the required click type, such as Click, Double-click or Right-click.

The program verifies that the instrument is in front and owns the target point. After clicking it moves the pointer away to clear hover effects.

### 3.3.1 Menu commands

Save the whole path from the trigger to the final click as one object. In a Command block choose the entry marked [Menu]. A menu command can also enter or exit a subpage.

**Calibrate one level at a time**

1. Select the process, open the target page and close any menus. Create a Menu command, assign its page and select the trigger in the reference image. Choose Click, Right-click, Hover or Double-click.
2. At level 1 choose Open and capture. Confirmation operates the trigger. In a separate menu window, select the target text or icon. For an embedded menu, select the current menu area first, then the item inside it. Exclude adjacent menus, shortcut hints and changing readings.
3. Select the action. Image matching is the default. For Region OCR also enter the exact case-sensitive text. Capture an enabled item.
4. Add the next level. The preceding item automatically becomes a submenu opener. The program may repeat the trigger and earlier openers during calibration or recovery. Never use an action that starts equipment, toggles state or changes settings as an opener.
5. The last item is the final command. Select a single, right or double click. Create a separate page for any dialog that follows. Recheck all openers and retest after edits to the order, actions or selections.

**Delayed manual capture** is available in the failure report or at the desired level. The default delay is 5 seconds. Close menus, confirm and open the path manually. Leave the pointer inside that level without clicking the final item. The program captures the window under the pointer or the instrument view. Check the image, select the regions and close the menu yourself. Automatic location and expansion must still work during execution.

**Example of continuous acquisition**

![Use the menu guide to identify the trigger and subsequent levels.](docs/en-US/img/03-menu.png)

The orange outline shows where to select. Viewing the guide leaves both the project and instrument unchanged.

| Step | Target | Action | Role |
|---|---|---|---|
| Trigger | Settings | Click | Open menu |
| Level 1 | Acquisition mode | Hover | Open submenu |
| Level 2 | Continuous acquisition | Click | Final action |

For an embedded menu, mark only the newly opened level each time. In a separate window you can mark the item directly. Verify the last item with Test expansion before deciding to execute.

| Test | Effect |
|---|---|
| Test trigger | Locate the trigger on the current page without clicking. |
| Test expansion | Open the path and highlight the final target without activating it. |
| Run full command | Click the final item. Confirm the instrument can accept the action first. |

**Timeouts, failures and monitoring**

The timeout per level defaults to 3 s. It must be at least 0.2 s and at least 100 ms longer than settling time. With the default 150 ms settling time, the minimum is 0.25 s. Keep the pointer still and the instrument visible. If the match is ambiguous, the menu moves or the operation times out, review the failed level and confirm the menu has closed before retrying. Low contrast can reveal some disabled items, but custom controls may look enabled.

A submenu opened by hovering can immediately take focus. The program checks process identity, popup position, window type and content. Only a unique candidate matching the calibration can proceed.

When monitoring interrupts a menu action, the program yields between actions and confirms closure before locating and reopening the menu. If closure cannot be confirmed, keyboard and mouse actions for that instrument are blocked before the handler runs. This includes navigation, commands and input writes. Other instruments, registers, notifications and stop controls remain available. A handler targeting the blocked instrument follows that block's failure policy. Turn off remote control if active, stop the flow, close the menu manually and verify the instrument before restarting and re-enabling remote control.

The final click is never resent automatically. Stop or emergency stop can leave a menu open. A sent click confirms only that input was sent. Add a page or output check to verify the instrument's response.

### 3.4 Inputs

![Select a page, identify a label and value field, then set limits and readback.](docs/en-US/img/04-input.png)

1. Select the page. Mark the fixed label, such as Set temperature, then mark the value field. The program stores their relative positions so the window can move.
2. Choose Number, Text, Switch, Drop-down, Radio group, Slider / progress bar or Table.
3. Choose Enter, Tab, None or Button command for confirmation. You can also choose None and place a separate Apply command in the flow.
4. In Value list, add rows or use Generate with start, end and step values.

For numbers and text the program selects and clears the old content, enters the new value, confirms it and verifies the result with OCR. You can disable readback when appropriate.

**Radio groups.** Specify rows and columns. Separate columns with semicolons, including full-width semicolons, and rows with newlines. For a 2 × 2 Light Source control use `Halogen; Deuterium` and `Hg-Ar; Off` on separate lines. Spaces inside names are preserved. Each row must have the expected width. Empty and duplicate names are invalid. Older one-option-per-line projects are supported.

Select the entire evenly spaced group without its title or border. Check that each dashed cell center is clickable. Capture one selected marker separately. The program skips a click when the target is already selected and stops if selection is ambiguous. Older horizontal and vertical layouts become one row and one column respectively.

**Slider input.** Choose Click for a track that jumps to the selected position. For Drag, mark the full horizontal travel, including the full thumb at both ends. Capture the complete thumb separately with its edges and without the track. The program locates its center and holds the left button while dragging. This image is required even with readback off. An ambiguous match cancels the operation.

**Slider and progress bar scales**

- Ratio runs from 0 on the left to 1 on the right and is the default for older projects.
- Automatic scale reading requires a separate row of numbers above or below the track. Include both ends, signs and decimal points. Exclude track, tick marks and units. Unreadable ends or a change of range before writing cancels the operation.
- Manual range takes different left and right endpoint values. Use it for fixed scales that are hard to read.

Horizontal scales must be linear and can decrease. For a range from −1000 to 1000, −500 corresponds to one quarter of the travel. Out-of-range inputs are clamped to the nearer end. After changing modes review lists, block constants, conditions and tolerances. A blank readback tolerance allows one pixel. Zero requires an exact match. A range of 2000 mT over 400 usable pixels gives 5 mT per pixel.

**Button confirmation.** Numbers, text, sliders and tables can use Button command. Mark Apply or another button in the page screenshot. No separate command is needed. Select it again after changing pages. The program locates the button before writing, rechecks after writing and hovering, clicks once in the same window and then verifies the value. It sends neither Enter nor Tab. A table is confirmed once after all cells have been entered or pasted. If the page or button changes, check the instrument. Writes and clicks are never automatically repeated.

**Drop-downs.** Mark the label, field, trigger and expanded list. Reuse the field as the trigger if clicking it opens the list. Use a delayed capture to save the actual options. After a pause or monitor interruption before the choice, the program must confirm closure before it can reread the intended value and reopen the list. Unconfirmed closure blocks further input to that instrument as described for menus. A sent selection click is never repeated.

### 3.5 Outputs

Choose a numeric field, text field, indicator, switch, current drop-down selection, slider or progress bar, image feature, page status, spectrum or heatmap. Slider and progress bar readings use fill color or thumb position and the scale in section 3.4. A linked output inherits its input's calibration and units.

**Sampling mode**

- For fields and indicators, Automatic takes readings at the sample interval for waits, monitors, branches and Output blocks. Flow reads only when needed.
- For spectra and heatmaps, Automatic checks for changes only. Axis, palette and trace settings are hidden. Use Graph stable in a Wait or Monitor. Choose Flow to obtain numerical results in an Output block. For both behaviors, create two outputs over the same plot.

**Reading fields**

![Choose the control type, sampling mode and read method.](docs/en-US/img/05-output.png)

Select the fixed label and then the value field. For numbers, allow space for the longest value, its sign and decimal point. For logs, select visible text without headings or scroll bars.

| Text mode | Returned text |
|---|---|
| Single line | One reading or status using the original recognition method. |
| Multiple lines | All visible nonempty lines from top to bottom, separated by newlines. |
| Last line | The lowest nonempty recognized line. |
| Last N lines | Up to N lines in their original order. N defaults to 5 and accepts integers from 1 to 100,000. |

All four modes return one text value. Timestamps and messages on the same screen line stay together. Empty recognition fails. The program does not scroll, so the last visible line may be historical. Test the object to check the line count and result. Automatic consistency checks compare only the selected range.

**Spectra**

![Automatic sampling checks whether a plot has stopped changing.](docs/en-US/img/06-spectrum.png)

Versions before 1.1 called this type a graph box. Older projects are converted on opening. Select the plot inside the axes as the second region. For Automatic, set the sampling interval and stable time. With the default zero change allowance the graph must stay unchanged for the entire period. This can signal completion of a spectrum acquisition.

With Flow sampling an Output block extracts X and Y and computes peak height, position and other quantities described in section 4.6.

![Flow sampling exposes axis calibration and trace color controls.](docs/en-US/img/16-curve.png)

- **Automatic axes.** Select the full row of X labels beneath the graph and the column of Y labels to its left. OCR reads these on every capture to follow automatic rescaling. Each axis requires at least two readable numbers. Isolated outliers are rejected.
- **Fixed axes.** Align the plot's left and right edges with X minimum and maximum, and its bottom and top with Y minimum and maximum. Choose a linear or logarithmic scale for each axis.
- **Trace color.** For one colored trace use automatic color selection. It finds the most frequent chromatic color and normally ignores gray and black axes and grids. For multiple lines use the eyedropper on the desired trace. Increase the default perceptual tolerance of 40 slightly for antialiasing or shade variation.

Test displays the reconstructed trace, maximum, peak position, minimum and full width at half maximum (FWHM). Each usable pixel column contributes the midpoint of the matching trace pixels converted to X and Y. Obscured columns and those with no matching color are skipped.

![Example of a spectrum preview using an illustrative trace.](docs/en-US/img/17-curve-test.png)

**Heatmaps and filled contours**

Automatic checks stability. Flow maps each pixel to a Z value for maximum, position and other calculations. Follow the visible selection steps in order.

1. Mark the label and the filled area only, excluding axes and borders.
2. For automatic X and Y scales mark their tick labels as for spectra. Choose linear or logarithmic axes.
3. For an on-screen palette select only the color strip, then its tick labels. The shape determines orientation. OCR reads values automatically or you can supply Z minimum and maximum. Minimum lies at the bottom of a vertical bar or the left of a horizontal one.
4. Without a color bar choose JET, black-to-white or white-to-black grayscale. Enter the instrument's Z limits and select linear or logarithmic Z.
5. Each pixel uses the nearest palette color. The default tolerance is 30. Pixels outside tolerance, such as labels and contours, are excluded. Disable gray grids when using grayscale because they can be indistinguishable from data.

![Heatmap output settings for an intensity table and its axes.](docs/en-US/img/06-heatmap.png)

Test redraws the reconstruction in JET, circles the maximum and reports the maximum, minimum and mean. A plot 300 pixels wide resolves at most 300 horizontal positions. JET and grayscale resolve approximately 256 levels. Any display smoothing is part of the measured image.

**Indicators**

![Indicator color settings and the selection guide.](docs/en-US/img/07-indicator.png)

1. Mark the label, then a uniform area inside the lamp. Exclude border, shadow, reflections and background.
2. Add a row per state, such as Running or Alarm. Capture each state again under Page, then sample the selected area. Alternatively use the eyedropper or choose a color manually.
3. The fixed Other entry applies when every color is too far away. Test reports the sampled color and its distance from each configured color. Adjust the perceptual tolerance to match the instrument. The default is 25.

### 3.6 Errors

![Choose a detection method and configure optional dialog dismissal.](docs/en-US/img/08-error.png)

An error object specifies what counts as an error. A Monitor defines the response in section 4.5.

| Trigger | Detection |
|---|---|
| Dialog keywords | A case-insensitive match for any comma-separated term in the title or text. Recognized text is reused until the title or screenshot changes. |
| Cross icon | A Windows-style red error cross in a dialog, or a custom reference icon. |
| Error image | A captured feature such as a red banner in the main window or a dialog. |
| Crash | The instrument window disappears because the application exited or crashed. |
| Not responding | The window remains unresponsive beyond the configured duration, initially 30 s. |

Test reports evidence for a match or lists the dialogs checked. Auto-click is optional for dialog keywords, cross icons and error images. It defaults to off for older projects. Neither testing nor detection clicks a button. Only **Dismiss error** may operate the dialog. It cannot dismiss a main-window graphic, crash or hang.

Enter complete target button labels as confirmation keywords. For Cancel enter only `Cancel`. Separate alternatives for the same action with commas, including full-width commas. Matching ignores English letter case. Never list opposing choices such as OK and Cancel together. Detection keywords remain separate.

### 3.7 Notifications

![Configure a shared notification and choose attachments and readings.](docs/en-US/img/09-notification.png)

Notifications are shared across instruments. Send defines a message sent by a Notification block. Receive defines an incoming remote command and hides the screenshot and output lists, body preview and test action.

**Outgoing email.** Separate recipients with semicolons. Insert these variables into the subject or body.

| Variable | Inserted value |
|---|---|
| {instrument} | Names of all instruments |
| {time} | Send time |
| {trigger} | Source block or triggering monitor and detection details |
| {iteration} | Loop name and progress, for example 2/3 |
| {value} | Current list values, such as Temperature setpoint=25 |

- Select pages, spectra or heatmaps to attach screenshots when sending. Missing pages and unrecognized graphs are skipped and listed in the body.
- Selected non-graph outputs are read again. Failed reads include a reason instead of a previous value. The message includes wired data and selected registers. Input write history is omitted.
- When a monitor handler contains a notification, the program attempts to capture the main window and dialogs as it starts processing the request. Explicit attachments are captured at send time.
- Enable a red desktop alert if desired. The minimum interval limits repeat messages from the same notification. Skipped messages are logged.

Sending runs in the background. A delivery failure is logged and displayed while execution continues.

**Incoming email.** A new message must have the configured case-sensitive subject after surrounding spaces are removed. For a numeric command such as `SET T`, put the current control code alone on line one and `25` on line two. Receive email returns the first number after the code. For Ignore, a command such as `STOP` needs only the code.

Configure Email commands in section 4.7 and IMAP in section 6.1. Set Allowed senders. Copy the session code shown when enabling remote control and use plain text. Share it only with trusted operators. Disabling remote control, emergency stop or restarting invalidates it. Turn remote control off immediately if the code is exposed.

### 3.8 Registers

![The register list and read-only current value.](docs/en-US/img/18-register.png)

Set a case-sensitive name, type and initial value under Register. Choose Number, Text, Boolean, Numeric array or Numeric table.

- Select a reset policy for each run, application startup, first flow run or object creation. Resume preserves values. For first-run reset, changing the order of wires to one data input changes priority and causes reinitialization at the next run.
- Read register and Write register use the whole value by default. Arrays support element access and length. Tables support cells, whole rows, column reads and dimension queries. Rows and columns return numeric arrays.
- Indexing starts at 1. Use fixed indices or numeric wires. Dynamic arrays accept appended elements. Dynamic tables accept rows of matching width, such as `[12,34]`. A register holds up to 100,000 elements.
- An invalid index or row width leaves the value unchanged. Wire the block into execution to handle its own errors. The consumer handles on-demand read failures. Use version 1.2.13 or later for these operations.
- Current value refreshes when the settings open. A missing runtime value is indicated. Viewing never initializes a register. Edit the initial value separately.

Use registers to count events, remember the previous peak position or exchange a value between flows.

## 4. Flow Editor

![An example acquisition flow with a separate error handler.](docs/en-US/img/11-flow.png)

### 4.1 Editing and checking a flow

- Drag blocks from the palette. Groups cover flow control, instrument actions, notifications, registers, monitoring, data and data processing. Email commands replaces Start with incoming messages and adds flow control and reply actions.
- Left-drag empty canvas to select all blocks touched by the rectangle. Ctrl-drag extends the selection. Ctrl-click toggles one block. You can also use Select and click individual blocks. Drag one selected block to move the group. Click empty canvas or press Esc to clear.
- Right-drag to pan. The wheel zooms around the pointer. Toolbar zoom uses the viewport center. Click the percentage to restore 100%. View changes leave the project and undo history unchanged.
- Use Ctrl+C and Ctrl+V to preserve selected blocks, internal wires and bends. A normal flow has one Start. Delete removes selected blocks or wires. Ctrl+Z and Ctrl+Y undo and redo within this editing session. Undo is unavailable during execution. Text fields retain normal editing shortcuts.
- Edit the selected block in the right pane. Its upper-right number identifies it in monitors and diagnostics. Notes are saved with the project. The first two lines appear on the canvas and have no effect on execution.
- A dot beside the filename indicates unsaved changes. After 20 minutes choose Save or postpone the reminder another 20 minutes. The reminder neither pauses a flow nor saves automatically.
- Right-click a block or press F9 to pause before execution. Step performs one operation. Resume runs to the next breakpoint. On-demand blocks pause before evaluation. Breakpoints last for the session only and do not pause Email commands.
- Highlight execution shows the actual execution and data paths. Fast loops show the most recent path without waiting for animation.
- Drag a right output to a left input, or click the output, click bends and finish on the input. Esc or right-click cancels. Connect circles to circles and squares to squares. Invalid links are rejected.
- Use **+** above the canvas for another flow. Set the minimum interval between successive operations separately for each flow, from 0.5 to 60 seconds.
- Check flow inspects enabled inputs, references and connections. Run, Step and remote starts also check execution paths, loop scope, data availability and cycles. Each execution output can lead to only one next block. Resolve diagnostics by block number before starting.

**Readiness.** Any wire arriving at a round execution input activates it once. Branch paths can join there. For and While loops share the same entry for the first pass and return. All enabled data inputs must have values. Fixed values are ready immediately and hidden inputs are ignored. For alternative wires on one input, any valid source suffices. Connection order breaks ties. A Selector needs the condition and both candidate values. Use Branch to prevent an inactive path from executing.

When one block uses the same source port more than once, it reads it once per evaluation. Loop-body data must be produced again each iteration. The last completed result can be used after a normal exit. Startup checks identify sources missing on a path. At run time the block's error policy handles failed reads. Notifications and replies with missing required inputs are withheld.

### 4.2 Block reference

| Block | Action and execution path |
|---|---|
| Start and End | Start enters the flow. End finishes it. |
| Command | Execute a button or menu command, then continue. |
| Set input | Write a fixed value, current loop value, next list value or data input, with optional readback. |
| Wait | Delay or wait for graph stability, a visible page or a condition. The last three require a maximum wait. A timeout uses error handling. |
| Branch | Take Yes or No according to the condition. |
| For loop | Repeat a count or traverse paired lists or combinations. Outputs include Loop body, Done, iteration and current list values. |
| While loop | Check before each pass. Continue or exit when true. Outputs include Loop body, Done and iteration. |
| Break loop | Leave the innermost loop through Done. |
| Notification | Send the selected message and optional desktop alert. |
| Go to page | Stay if already there. Otherwise follow allowed entry and exit commands and verify each destination. |
| Return home | Exit through successive parents and verify stability at each step. Continue immediately on Home. |
| Stop flow | Stop the entire flow immediately. |
| Monitor | Take Trigger or Limit reached as described in section 4.5. |
| Dismiss error | Click the unique matching button for an error with auto-click enabled. Continue after the dialog closes. |
| End monitor | Finish a handler and return control to the main flow when the queue clears. |
| Write register | Store a fixed or connected value. |
| Receive email, Flow control and Reply by email | Available only in Email commands. See section 4.7. |

Data blocks have square outputs. Output, Read register and Calculate also have optional execution inputs and Next outputs to control timing.

| Block | Data |
|---|---|
| Output | One port per selected scalar, array or table. Use Flow sampling for graph data. |
| Constant | A number, text, Boolean, numeric array or numeric table. |
| Calculate | A result or separate quotient and remainder. The operation determines the ports. |
| Read register | The current register value or requested part. |

**Error handling.** A new action uses the lower-right red Error flow output by default. An unwired failure stops the flow and reports why. Blocks inside monitor handlers must use their own error outputs. They cannot invoke another error monitor.

In the main flow you may instead select an error monitor set to Triggered by flow. A new flow includes one that stops execution by default. If a handler reaches End monitor, recoverable reads and waits can retry. Failed commands, writes, navigation and dialog dismissal are never automatically repeated. For explicit recovery wire the block's error output.

Back up older projects. Current projects preserve calculation and output wires. Unused legacy failure outputs migrate automatically. Reconnect wired legacy failure outputs to an error monitor in the old release first. Recover wires already removed by an older release from a backup.

### 4.3 Set input

![Select the input object, value source and error policy.](docs/en-US/img/14-set-input.png)

Next list value advances only after success. A retry uses the same value. A new run starts at the first row. Enter only finite numbers without units for numeric controls. For Data input, connect a dashed wire from a calculation, constant, register or reading to Value.

Readback normally checks the displayed value using OCR and can recheck a mismatch. If the instrument clears or reformats the field after confirmation, disable readback and verify the result separately.

### 4.4 Conditions

![Configure a branch using a reading, register or wired value.](docs/en-US/img/13-branch.png)

- Combine terms using AND, OR and nested groups.
- Numbers support ≥, >, =, ≠, < and ≤. Enter inclusive ranges as `minimum~maximum`. Scientific notation is accepted. Omit units and other text.
- Text equality and inequality are case-sensitive for direct and wired values. Contains ignores case. Compare Booleans with = or ≠ and On or Off. Recheck the comparison after changing types.
- Each side can read a compatible scalar register or output directly on every evaluation. Indicators compare color labels. Arrays, tables and graphs require a processing step first.
- Direct instrument references in Wait, Monitor or While loop require Automatic sampling. Branch accepts either mode. A Wait rejects a reading returned after its deadline.
- Branch, conditional Wait and While loop allow 0 to 8 data inputs. Only referenced inputs appear. Removing a reference removes the wire. A direct register needs no wire.
- For graph features, compute the value with Output and connect it to the condition. Blocks in the execution path return their latest result. Unwired execution inputs allow fresh evaluation on demand.

### 4.5 Monitors

![Monitor properties and the handler's separate execution path.](docs/en-US/img/12-monitor.png)

A confirmed trigger pauses the main flow at a safe point. Monitors queue in detection order. Only one handler runs at a time. Give each monitor its own End monitor. After the queue clears, the main flow resumes where it paused.

- A standard monitor covers the selected start and end blocks. A last check follows the end block, even if both positions refer to the same block. An error monitor spans the flow.
- Triggers include Page visible, Graph stable, Condition met, Error condition and Triggered by flow. The last responds only to failures routed to it and needs no interval.
- The default limit is 1,000 triggers. The next one follows Limit reached once and disables the monitor. Route that path to End monitor too.
- A queued or active monitor cannot queue itself twice. If its condition still holds after End monitor, it can return to the queue even when the register has not changed. Clear the condition in the handler for one-time handling. Graph monitors check new images at their interval. Flow-triggered monitors require a new failure.
- Handlers may use commands, inputs, waits and notifications. Use Stop flow to terminate the whole run. Share data across the main flow and handlers through registers.

**Timing.** Checks begin when the starting block's inputs are ready. Register-only conditions are evaluated directly. Instrument readings, plots, pages, error objects and mixed conditions run in the background. Initial, periodic, retry, final and post-handler reads leave the flow running. A confirmed trigger takes control between actions. Clicks or writes already sent are never automatically resent.

**Sampling interval.** The flow continues immediately after scheduling the final read. A result may trigger later, after other blocks have executed. Completed operations are never rolled back. Reads for one monitor are serial. If a loop re-enters faster than sampling, the current and newest pending intervals are retained. Intermediate intervals merge with a warning. Only confirmed triggers count at flow completion. Put an explicit Wait or Branch before actions that require a fresh reading.

**Failed samples.** Keep windows available for background capture and avoid minimizing them. The minimum graph interval is 100 ms. A failed read clears the stability timer. Each background read has a 5 s deadline. Late results are discarded with a warning. This deadline does not limit handler duration. Stop and emergency stop clear pending samples and requests.

**Grouped conditions.** Evaluation proceeds left to right. OR stops at true and AND at false. A failed term skips that monitor check with a warning. Ordinary blocks follow their error policy. Connected inputs must still be ready.

**Page status.** For a bound process, one matching window returns 1 if the whole image or all fixed labels match. No candidate, failed capture without another valid match or no match returns 0. Use page status = 0 for a missing-page handler.

**Menus and lists.** Confirmed menu windows are excluded from page and error dialog checks. Error windows are checked again after recognition. When an embedded menu obscures a label or value, uncertain reads retry in the background. Choose labels away from menus.

**Example of closing a completion prompt.** Monitor from Start acquisition through End. Trigger on the completion dialog, run its OK command and connect to End monitor.

**Example of dismissing an acquisition error before recovery**

1. Create Acquisition error with Dialog keywords and `Error`. Enable Auto-click and enter the exact OK button label.
2. Choose Error monitoring, select that object and connect Trigger to Dismiss error, recovery and End monitor. Select Acquisition error in both blocks. Place a notification before dismissal to preserve evidence.
3. The block re-identifies the triggering dialog, locates the button and clicks the center of the text once. Next requires closure.
4. Missing or multiple matches, replacement of the dialog, low confidence or failure to close within 3 s follow the error path. Connect it to a notification or Stop flow. Returning directly to End monitor can retrigger a persistent dialog.

**Examples of stopping on failure.** Monitor an Error keyword and route it to Notification and Stop flow. For a crash use the Crash object with the same actions. The main flow stops advancing when the instrument window disappears and the monitor sends the alert.

### 4.6 Data wires and calculations

![The included array example connects a loop index to an element lookup.](docs/en-US/img/19-wires.png)

Square ports carry numbers, text, Booleans, numeric arrays and numeric tables. Connect compatible ports from right to left using colored dashed wires. Blue solid execution wires use circles. A data output can feed multiple destinations. Data cycles, such as calculations depending on each other, are rejected.

- **On demand.** Leave the execution input of Output, Read register or Calculate open. A consumer such as Branch requests data along the dashed wires when needed. Several quantities from the same plot share one read during an evaluation.
- **In sequence.** Wire the execution input to fix the measurement time. For example, set temperature, wait for stability, run Output, calculate, then branch. The result stays fixed until the block executes again. A missing result can prevent execution. Failed readings or invalid calculations follow the error policy.
- **Constant** has data outputs only.

**Output block**

![Select the output and decide when the reading should be taken.](docs/en-US/img/20-read-output.png)

For graphs choose Flow sampling. Add the required arrays, tables and calculated quantities under Results. Each has its own output. Removing a quantity also removes its wires.

Point counts are upper limits. Sampling selects evenly spaced indices including both ends, or the midpoint for one sample. Short sequences are never padded. Screen resolution, calibration, color and occlusion limit precision. Hidden acquisition points cannot be recovered.

| Data | Mapping |
|---|---|
| Spectrum X and Y arrays | Up to 1,024 points by default, ordered by increasing X. Equal indices identify one point. |
| Heatmap intensity and axes | Up to 256 × 256 by default, at most 100,000 elements. Row r and column c correspond to Y[r] and X[c]. |
| Validity table | Same shape as intensity. A 1 marks a palette match and a 0 marks an invalid pixel. |

Rows run top to bottom and columns left to right. For an upward-increasing Y axis, the first row has the largest Y. Grid lines, crosshairs or text can obscure colors. Invalid points fail an intensity read by default. Alternatively set an out-of-range fill value and use the validity table. In the object test, expand sampled data to select and copy values.

Array and table limits do not affect statistics. Calculations use the full set of valid readings. For results from one frame, add all quantities to one Output block and connect its execution input.

Fields return a reading and indicators return a color label. Spectra offer peak, peak position, minimum, minimum position, mean, area, FWHM and Y at a specified X. FWHM uses the curve minimum as baseline and interpolates both half-height crossings.

| Heatmap result | Definition |
|---|---|
| Maximum and minimum | Largest and smallest Z in the image |
| X and Y at extremes | Center of the corresponding same-color region |
| Mean | Average Z of valid pixels |
| Value at a point | Average of the 3 × 3 neighborhood around the specified X and Y to reduce grid interference |
| Area above threshold | Area where Z ≥ threshold, in X units times Y units |
| Centroid X and Y | Center weighted by Z minus minimum Z |

**Constants and probes.** Select a constant's type and edit the value on the right. Size arrays and tables before pasting or edit cells individually. Use Text to preserve leading zeros in `001`. Running and pausing lock the type and value. Array and table constants require format 4 and version 1.2.14 or later.

Hover over a port for the last value. Right-click a port or data wire to pin or remove a numbered probe. Data wires below the canvas lists the latest value and time by destination. Click to expand or filter to pinned values. Unexecuted paths have no data. Probes never cause additional readings.

**Data processing.** Drag a block from this group and choose its operation on the right. Scalars accept a wire or a fixed value. Connect arrays and tables from constants or other blocks. These blocks require format 5 and version 1.2.15 or later.

- Numeric writes retain full floating-point precision. Empty or invalid numeric text cannot fall back to a default. Invalid constants are rejected during wiring or preflight. Dynamic failures use error handling.
- Table readback carries a numeric matrix even though object tests preview text. Boolean registers accept Boolean outputs, 0 or 1 constants and recognized Boolean text. Use Number to Boolean for dynamic numbers in older flows. Zero is Off and all other numbers are On.
- Automatic sampling is required for outputs referenced directly in Wait, While loop and Monitor. Branch permits both modes. Sequenced data blocks can bound a monitor interval. A timer start can have an unused data output.
- Array operations include creation, length, lookup, slicing, concatenation, insertion and deletion. Tables support creation, cell, row or column lookup, transposition and horizontal or vertical joins. The limit is 100,000 values. Indices, rows, columns and start positions count from 1. Use wires by default or set a fixed index. Out-of-bounds access invokes error handling.
- For loop and While loop output iteration 1 on the first pass and increment on each subsequent pass. Lists also expose each current value in parameter order. Inner loops can access outer variables. Variables are unavailable if the loop never starts, finishes or exits early. Save values needed later in a register.
- To traverse a heatmap, run Output before the loops. Connect intensity to Table with Get element. Wire the outer iteration to Row and inner iteration to Column. Match counts to actual dimensions.
- Statistics computes maximum, minimum, mean, standard deviation, sample standard deviation and sum. The two deviations use N and N−1 respectively. Logic supports AND, OR, NOT and XOR. Selector waits for both candidates and the condition.
- Strings support joining, splitting by part number, finding, replacing and formatting with `{}`. Find counts from 1 and returns 0 for no match. Convert numbers to and from text or Booleans.
- Current time returns Unix seconds. Local time text includes milliseconds. Wire Start timer into execution and read the same timer by name. Elapsed seconds exclude main flow pauses. Time difference subtracts start from end.

**Exercise.** Create an array of length 3 with every element set to 7. Feed it to Statistics with Sum, then Write register. Connect Start, Write register and End in sequence. Set a breakpoint on the write, run and step. The register should read 21.

**Calculate operations**

| Operation | Inputs and outputs |
|---|---|
| Add, subtract, multiply, divide, power, maximum, minimum | A and B produce one result. |
| Round | Round A to B decimal places. Set B to 0 for a whole-number peak position. |
| Quotient and remainder | Divide A by B and round the quotient down. Remainder equals A minus quotient times B. For 17 and 5 the outputs are 3 and 2. |
| Common log, natural log and absolute value | A produces one result. |

Unwired operands use configured constants. Early 1.1 Math blocks migrate with their wires. Switching to fewer inputs removes excess ports and their wires. Division by zero, logarithms of nonpositive numbers and noninteger powers of negative numbers cause an error at evaluation.

**Example of counting peaks during a temperature sweep**

1. Iterate the Temperature setpoint list. Set input, start acquisition and wait for an automatically sampled spectrum to stabilize.
2. Use a Flow-sampled spectrum Output with Peak, FWHM and Peak position. Wire Peak to Data 1 on a Branch and compare Data 1 ≥ 1000.
3. On Yes, write Count = the current Count plus 1. Notify with Peak and FWHM on the two data inputs. Return to the loop. On No, return directly.
4. After Done, round Peak position with a constant B of 0. Wire the result to Set input in Data input mode and finish at End.

Older 1.1 Data processing outputs migrate to corresponding Output blocks with their wires preserved.

### 4.7 Email commands and remote control

Each project has one permanent Email commands tab at the far right. It cannot be renamed or deleted. Its default error handler replies with the reason for failure and abandons the command. The flow has no Start block.

| Block | Role |
|---|---|
| Receive email | Start at a Receive notification matching the new subject. Numeric messages also provide a Value output. |
| Flow control | Start, stop, pause or resume a flow. |
| Reply by email | Reply to the original sender with the command subject prefixed by `Re:`. |

Follow the receiver with inputs, commands, register writes, notifications, branches or waits. An unconnected final execution output completes the command. You can also use End.

Only one main flow can run. Start takes effect after the command finishes. If another flow is active, stop it earlier in that command to switch flows. Stop and Pause target the current or specified flow and also take effect at command completion. A missing or inactive target fails, as does pausing an already paused flow. Resume acts immediately and requires a paused target. On failure, the selected monitor handles the operation. End abandons the command. End monitor retries a recoverable operation.

Reply templates accept `{command}`, `{value}`, `{sender}` and `{time}`. After an error monitor, `{reason}` supplies the failure reason. Replies append flow status, elapsed time, current block, wired data and selected registers. Outgoing notifications also include flow status.

Select Remote control beside Run. Green On indicates a mailbox connection. Only messages arriving after activation are processed at the interval in Settings. Click again to disable. Emergency stop also disables it. During a run the current step finishes before a queued command takes control. The flow resumes afterward. Commands can run during a pause or immediately when idle.

**Example commands**

- `SET T` uses a numeric message. Connect Receive email's Value to Set input for Temperature setpoint, then reply with `Temperature set to {value}`.
- `START` sends Start for Main flow and replies.
- `STOP` stops the active flow and replies.
- `STATUS` connects the receiver directly to Reply by email.

## 5. Running flows

![Completed array example. The final value passed to the register is 30.](docs/en-US/img/15-run.png)

![The table example returns 23 at row 2, column 3.](docs/en-US/img/21-table-run.png)

### 5.1 Run controls

**Startup page checks.** Run, Step and Run from selection restore instrument windows before starting monitors or executing the first block. The program compares Home and captured subpages of required instruments. Dialogs and their descendants are excluded from automatic return.

- A unique Home match permits execution.
- A unique subpage match returns through successive parents. Each level requires a valid exit command belonging to that page and permission to exit automatically.
- No match, several matching pages or multiple matching windows stop startup. Add distinctive fixed labels inside the page.
- The program checks all initial matches and return paths before sending any exit command. A timeout stops the flow without repeating the action. Inspect pages that have already changed before restarting.

Enabling remote control alone checks Home without changing pages. A normal flow started by email performs the same startup checks.

**Run** starts at Start. **Run from selection** starts from a selected block for debugging. **Step** pauses after one step. Continue with Step or Resume. Use Pause, Resume and Stop as needed. Remote control follows section 4.7.

The canvas highlights the executing block. In Run log & parameters, the left side lists events and the right side shows loop progress, monitors, registers and parameter history. The latest 3,000 reads and writes appear in completion order, including repeated writes of one value. Conditions and notifications obtain their own values. Important events can display red alerts.

**Leave the computer available during execution.** The program brings instrument windows forward, controls the keyboard and mouse and inhibits automatic sleep.

### 5.2 Emergency stop

Press **Ctrl+Q** or the shortcut in Settings. This locks automation, cancels queued commands and pending starts and disables remote control. Wait for execution to exit, check the physical instrument and release the lock in Flow Editor. Restart manually. Remote control stays off. A failed hotkey registration blocks execution.

**Software emergency stop interrupts automation only.** Acquisition, motion or heating already accepted by the instrument may continue. Follow the equipment's own stop procedure.

### 5.3 Logs and failure screenshots

Each run writes `logs\run\<date-time>\run.log`. Recognition failures can save annotated screenshots beside it. Look beside the executable first. If the directory is protected, check `%LOCALAPPDATA%\InstrUser_VeloSpectra\logs`.

## 6. Settings

![Outgoing and incoming mail settings. Scroll down for execution and recognition.](docs/en-US/img/10-settings.png)

### 6.1 Sending and receiving email

| SMTP field | Setting |
|---|---|
| Server | For example `smtp.qq.com` or `smtp.163.com`. Ask the administrator for an enterprise account. |
| Port and encryption | Common defaults are 465 for SSL and 587 for STARTTLS. |
| Sender and display name | Enter the full address and a recognizable name such as Instrument PC. |
| Password | Enable SMTP with the provider. Where required, generate an app password or authorization code. |

Save password uses Windows encryption for the current account on this computer. Passwords stay outside the project. Enter them again on another computer or account. Send a test email to a chosen address. For login failures check the authorization code. For connection failures check the server, port and network.

| IMAP field | Setting |
|---|---|
| Server | Enable IMAP first. Examples include `imap.qq.com`, `imap.163.com` and `outlook.office365.com`. |
| Port and encryption | SSL usually uses 993. STARTTLS or unencrypted IMAP typically uses 143. |
| Reuse SMTP login | Choose Yes for one mailbox or No to supply a separate incoming account and locally encrypted password. |
| Mailbox | Defaults to INBOX. |
| Polling interval | Minimum 5 s. Prefer 30 s or more to avoid provider limits. |
| Allowed senders | Required, case-sensitive addresses separated by semicolons. Each message also needs the session code. |

Use Test IMAP to verify access. The program reads messages without marking them as read or deleting them.

### 6.2 Execution and recognition

| Setting | Meaning |
|---|---|
| Emergency shortcut | Ctrl+Q for a new project. Check availability before running. |
| Default error keywords | Applied when creating an error object. |
| English input | Temporarily request English keyboard input during flows and tests. |
| Recognition retries | Retry failed location or number recognition. The default is 3. |
| Similarity threshold | A value from 0 to 1. Higher values require a closer match. |
| Hang timeout | The default unresponsive interval is 30 s. |

## 7. Recommended setup sequence

1. Open the instrument software, arrange its windows and visit all required pages.
2. Create a project and choose the instrument process.
3. Capture Home, subpages and dialogs.
4. Create button and menu commands, inputs and outputs. Assign pages, mark regions and test each object.
5. Configure errors and notifications. Check outgoing mail with a test message.
6. Wire the flow. Verify each operation with Step before a normal run.
7. Save the project.

## 8. Troubleshooting

**A button or label cannot be located.** Check the active page and open dialogs. Recapture and select again after changing resolution, scale, window size or theme. Exclude changing numbers, blinking cursors and hover effects.

**A reading is wrong or missing.** Include the sign, decimal point and final digit in the value field. Verify Number or Text. Inspect the raw OCR text with Test and adjust the rectangle.

**A curve cannot be read.** Include both end labels in each axis region without titles or axis lines. Check the detected tick values. Resample the trace color after highlighting or color changes, or adjust tolerance. Exclude legends and same-colored cursors. Set the axis type to Logarithmic where appropriate.

**Readback differs from the write.** Decimal padding such as 20.00 for 20 is normally acceptable. Check units and scientific notation. Disable verification for fields that clear on confirmation and check the resulting state separately.

**Another window owns the target point.** Close obscuring windows, menus or tooltips. The click is canceled to protect other applications.

**The emergency shortcut does not respond.** Check for a conflicting application and assign an available combination in Settings.

**Mail fails.** Use Send test email to inspect the reason. Check whether the laboratory network permits the selected outgoing port, commonly 465 or 587.

**The desktop window cannot open.** Use the browser fallback and install Microsoft Edge WebView2 Runtime for the standalone window.

**Double-clicking seems to do nothing.** Check the taskbar for an existing instance. Save work and stop equipment safely before closing an unresponsive instance in Task Manager and restarting.

## Software license and corresponding source

Original InstrUser_VeloSpectra code is distributed under GNU GPL version 3 only (GPL-3.0-only). Use, modification and redistribution are subject to that license. No warranty is provided to the extent allowed by law. Choose About for the license and third-party notices. The installed and portable `source` folders include the corresponding source and build scripts. Third-party components, models, instrument interfaces and user data retain their respective rights. Verify flows on simulators before using equipment.
