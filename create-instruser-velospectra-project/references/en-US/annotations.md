# Annotation format

Read [advanced controls](advanced.md) for menus, drop-downs, radio groups, sliders, progress bars, spectra and multi-state verification.

Use UTF-8 JSON. Resolve images relative to the annotation file or use absolute paths. Each key is unique across the project, begins with an ASCII letter and contains up to 56 letters, digits, underscores or hyphens. Names must be unique within each category of an instrument. Specify rectangles as integer `[x,y,width,height]` in original pixels from the upper-left corner. Minimum size is 3 × 3. The generator assigns a separate project ID and uses keys to link objects.

These coordinates illustrate syntax only. Measure the actual images and confirm ranges and commands independently. The example only reads a peak. It does not click or write.

```json
{
  "instruments": [{
    "key":"spectrometer", "name":"Spectrometer",
    "pages":[{
      "key":"home", "image":"home.png",
      "labels":[[15,123,132,22],[15,494,137,20]],
      "commands":[{"key":"single","name":"Single acquisition","rect":[108,60,71,17]}],
      "inputs":[{"key":"exposure","name":"Integration time (ms)","label":[15,123,132,22],"box":[160,125,65,19],"confirm":"Enter"}],
      "outputs":[{"key":"peak","name":"Peak wavelength (nm)","label":[15,494,137,20],"box":[158,497,85,17]}]
    }]
  }],
  "flows":{"Read peak":[{"read":"peak"}]}
}
```

## Pages and controls

- Use one or more instruments. List parents before children. The first page is Home. Omit its name and type. Each page needs a key, an image of the complete window and at least one fixed label. Every label must match. Prefer original PNGs. BMP, JPEG and opaque WebP are also supported.
- Give a subpage its name, parent, enter and exit. Parent is the parent page key. Enter names a command on the parent and exit one on this page. For example, after defining openSettings on Home, add `{"key":"settings","name":"Settings","parent":"home","enter":"openSettings","exit":"back","image":"settings.png","labels":[[40,60,90,25]],"commands":[{"key":"back","name":"Return home","rect":[10,310,50,24]}]}`. A detection-only Dialog can omit enter and exit while retaining parent. Never invent links.
- A command rectangle must keep its center inside the clickable area and include distinctive fixed text or artwork. Click is the default. Double-click and Right-click are available. If two Apply labels look identical, find a unique crop with a clickable center or mark them for review.
- Inputs support Numeric (default), Text, Radio group, Drop-down and Slider. For numbers and text mark the fixed label and editable box. Add min, max, step and values only with evidence. Confirm accepts Enter, Tab, None or a confirmation button rectangle. If omitted, the input requires review and cannot be used in a generated write. Never use a current reading as a default write.
- Outputs can use readback for a same-page input. In addition to Numeric, use Text, Multiline text, Last line, Indicator or Page status. The last requires only key, name and type. Others require label and box. Select just the indicator center and supply measured colors such as `{"On":"#2ECC40","Off":"#5A5A5A"}`. Exclude headings and scroll bars from text. For Progress bar and Spectrum see the advanced guide.
- Per instrument you can supply errors such as `[{"key":"cameraError","name":"Camera error","keyword":"-1004"}]`. Include `"ack":"OK"` or `"ack":"Cancel"` only for the requested action using the exact button label. The object alone neither adds a monitor nor clicks.

## Sequential flows

Map flow names to step lists. If omitted, the generator creates a main flow with Start and End. It inserts ports and reciprocal wires. Use one operation per step and refer to objects by key.

| Step | Operation |
|---|---|
| `{"read":"peak"}` | Read an output. |
| `{"readback":"lamp"}` | Read an input by reusing or creating its output. |
| `{"wait":0.5}` | Wait in seconds. |
| `{"set":["exposure",100]}` | Set and verify a value. |
| `{"click":"single"}` | Invoke a button or menu command. |
| `{"goto":"settings"}` | Navigate to a subpage. |
| `{"home":"spectrometer"}` | Return an instrument to Home. |
| `{"ack":"cameraError"}` | Dismiss a calibrated error only when requested. |

Reach a page before reading its controls. Avoid duplicating the entry command next to goto. A request for a configuration or information alone does not authorize execution.

