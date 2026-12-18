# Calibrating advanced controls

Use the full original window. Each rectangle is an integer array `[x,y,width,height]` in physical pixels from the top left of the image named in that object. Keep the window border in the capture. Recheck every crop after changing display scaling, language, fonts or the simulator version.

## Observe a changing page

```powershell
& $py -B -X utf8 $tool survey --backend backend --match $process --pid $targetPid --hwnd $targetHwnd --output shots --seconds 15 --interval 0.5
& $py -B -X utf8 $tool inspect shots/frame-001.png --backend backend --scale 2
& $py -B -X utf8 $tool build spec.json new.json --backend backend --read --test-frame home check.png
```

Resolve the process, PID and window handle first. Survey records only the selected window in a new directory. Ask the operator to show the required states unless authorized to perform those actions. Keep the sample short and within the 80-frame limit. Inspect the original and changed states for stable labels, transient captions, selected rows and menu positions. Keep unrelated windows and sensitive data out of captures.

Repeat `--test-frame pageKey image.png` for alternative frames of the same size. Verify that the intended page matches and that the readings, options and units agree with the pictures. A passing static check does not establish that a command works on the instrument.

## Create isolated reference captures

```powershell
$probe = Join-Path $skillRoot "scripts/simulator.py"
& $py -B -X utf8 $probe spectrometer --backend backend --lang en-US --source "virtual instruments/src" --output demoS --project
& $py -B -X utf8 $probe magnet --backend backend --lang en-US --source "virtual instruments/src" --output demoB --project
```

Use trusted sources with Python, Tk 8.6 and the matching backend. The helper checks the hashes of the bundled simulator modules. It supports Spectrometer and Magnet Controller. It records window geometry and list origins in `frames.json`. With `--project` it builds and checks `project.json` against the example template. If the layout differs, compare labels and measurements with the new captures before changing any coordinates. Do not disable the source checks.

## Menu commands

```json
{"key":"setMode","name":"Choose counts mode","rect":[116,32,51,17],
 "steps":[
  {"image":"setup.png","separate":true,"class":"#32768","text":"Measurement Mode","rect":[21,25,138,18]},
  {"image":"modes.png","separate":true,"class":"#32768","text":"Scope (counts)","rect":[22,5,92,17]}
 ]}
```

Mark the closed trigger in the page image. For each level, name the image of the open menu and mark the item inside it. For a separate menu window use `separate: true` with its full image and optional window class. For an embedded panel, mark the panel in the parent window and use its own coordinates for the item. A typical path clicks the trigger, hovers over intermediate items and clicks the final one. Hover alone cannot complete a command. Use `Region OCR` with exact visible text or use an unambiguous image. A dialog that remains open is a new page of type `Dialog`.

## Drop-down lists

```json
{"key":"trigger","name":"Trigger mode","type":"Drop-down","label":[11,48,92,22],"box":[174,48,127,22],
 "trigger":[306,48,14,22],"list":{"image":"dialog_combo0.png","separate":true,"origin":[171,73],
 "rect":[1,1,151,56],"options":["Software","External rising","External falling"],
 "variants":["dialog_combo0_row1.png","dialog_combo0_row2.png"],"widths":[92]}}
```

Keep the closed value box and arrow separate. Mark the full visible list, excluding the border. The origin is the top-left corner of the list image relative to the page. Preserve order, spacing and capitalization. Include images with different rows selected under `variants`. Give up to nine narrower widths when a right-hand icon interferes with recognition. Each candidate must identify every option in the same order on every frame. Check similar entries such as 10 and 100 individually. If no width passes, recapture the list.

## Radio groups

```json
{"key":"lamp","name":"Light source","type":"Radio group","label":[14,40,100,19],"box":[21,62,308,84],
 "marker":[23,76,15,14],"options":[["Halogen Light","Deuterium Lamp"],["Hg Ar","Power Off"]]}
```

Draw one rectangle around an evenly spaced grid. Mark a single indicator inside its cell, excluding the caption. List unique options in reading order. Use a semicolon-separated string for one row or a rectangular array of strings for multiple rows. Verify the first and last cells, then check a second selection on a separate frame.

## Sliders and progress bars

```json
{"key":"fieldSet","name":"Slider (mT)","type":"Slider","label":[32,242,66,17],
 "box":[34,261,430,16],"thumb":[234,262,30,14],"mode":"Drag","scale":{"ticks":[28,279,442,17]}}
```

```json
{"key":"completion","name":"Sweep progress (%)","type":"Progress bar","label":[512,317,52,23],
 "box":[574,323,535,12],"fill":"#6750A4","scale":{"left":0,"right":100}}
```

For a slider select the full horizontal track and the current thumb. Use `Drag` or `Click track` according to the control's behavior. For a progress bar select the inner fill region without its border and specify the fill color. Supply numeric endpoints or an image region containing at least two legible ticks. An unscaled fraction runs from 0 to 1. Check both direction and units. On the illustrated slider the 400-pixel travel covers 2,000 mT, so one pixel represents 5 mT. One pixel on the bar represents about 0.187 percentage points. Recalculate these values for a different layout.

Link a readback to an input on the same page. In a flow use `{"readback":"polarity","as":"pol"}` followed by `{"write":["direction","$pol"]}` to store the observed state. Reading the target slider does not verify that the physical field has settled.

## Spectrum outputs

```json
{"key":"curve","name":"Spectrum trace","type":"Spectrum","label":[725,94,83,21],"box":[383,119,775,489],
 "ticks":{"x":[364,611,812,21],"y":[341,119,40,486]},"samples":256,
 "compare":[{"quantity":"Peak","ref":"intensity","tolerance":450}]}
```

Select only the plotting area. Include at least two distinct tick labels per axis or supply the corresponding endpoints `xleft`, `xright`, `ybottom` and `ytop`. Check `xscale` and the vertical scale independently. A logarithmic axis needs positive endpoints. Verify that automatic color selection follows the trace and excludes the grid and axes. The default color tolerances are 10 for automatic selection and 40 for a manually selected color.

Choose 1–100,000 output samples. The flow action `{"curve":["curve","X array","Y array"]}` returns the coordinate arrays. Scalar quantities include Peak, Peak position, Minimum, Minimum position, Mean, Area and FWHM. Statistics use the full extracted trace. Sample count limits the returned arrays. Use `compare` to check a scalar against an independent reading on the same page with an explicit tolerance in the same units. Inspect mismatches before accepting a calibration.

