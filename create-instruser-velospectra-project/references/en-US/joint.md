# Coordinated experiments and verification

## Compose multiple instruments

```powershell
$tool = Join-Path $skillRoot "scripts/velospectra.py"
& $py -B -X utf8 $tool catalog spectra.json
& $py -B -X utf8 $tool catalog magnet.json
& $py -B -X utf8 $tool compose spectra.json joint.plan.json joint.json --include magnet.json --backend backend
```

Inspect both catalogs first. Match the application version and global settings. Keep instrument, page, object and register IDs unique across projects and use distinct flow module names. Resolve conflicting custom mail settings before combining projects. The primary project supplies the default template. Use an alias in the plan if an object needs a shorter reference. Preserve the original files.

For each cycle, decide when the instruments are ready, read each quantity, compute derived values and append a complete row. The following fragment writes current in A, voltage in V, power in W and wavelength in nm. Define `series` as a four-column numeric table.

```json
[
  {"read":"amp","as":"i"},
  {"read":"volts","as":"u"},
  {"calc":["*","$i","$u"],"as":"power"},
  {"read":"peak","as":"wl"},
  {"append":["series",["$i","$u","$power","$wl"]]}
]
```

Reads in one row occur in sequence. For a synchronization requirement, specify how to trigger, timestamp and correlate measurements and how much time skew is acceptable. The reference simulators run independent models. Their readings cannot demonstrate a physical dependency between field and spectrum.

## Run and diagnose

```powershell
$sim = Join-Path $skillRoot "scripts/simulate.py"
$doctor = Join-Path $skillRoot "scripts/doctor.py"
& $py -B -X utf8 $sim joint joint.json --lang en-US --source "virtual instruments/src" --backend backend --current 0.5 --flow "Joint acquisition" --checks checks.json --report run.json
& $py -B -X utf8 $doctor diagnose joint.json run.json
```

Use only named read-only flows supported by the simulator. Specify current in amperes. The slider can also be checked with `--field-mt` at multiples of 5 mT between −1,000 and +1,000. Use `--reverse` to test reverse polarity. Check the displayed target separately from the field estimate. Limit each run and avoid replaying the same timeout indefinitely.

The reference templates provide readings such as `vs_amp`, `vs_volts`, `vs_peak`, `vs_intensity`, `vs_fwhm` and `vs_total`. Use catalog IDs for the actual project. Confirm the instrument, page, quantity, sign and units of each result. Review read counts, number of complete rows, missing values and the final register state.

## Define acceptance checks

```json
{
  "Joint acquisition": [
    {"counts":{"vs_amp":3,"vs_volts":3,"vs_peak":3}},
    {"table":"vs_series","columns":["vs_amp","vs_volts",{"product":[1,2]},"vs_peak"]},
    {"register":"vs_peakMean","mean":["vs_series",4]},
    {"register":"vs_lastP","last":["vs_series",3]}
  ]
}
```

Keys in the check file are exact flow names. Use `counts` to constrain successful reads. For a table, give the expected source of each column in order. A product uses one-based column numbers. Recompute a register from a specified column with `mean` or `last`. Use `fromRead` for a read-derived expectation and `equals` for a known constant. The range check `inside` includes the endpoints. Its complement `outside` excludes them.

Compare the final status, `ok` and `issues` with the check results. Call out unchecked quantities. Preserve the original project, plan, checks and matching report. A report fingerprint ties it to a specific project. Rerun after editing the project.

## Bounded repairs

```powershell
& $py -B -X utf8 $doctor joint joint.json --lang en-US --source "virtual instruments/src" --backend backend --flow "Joint acquisition" --current 0.5 --plan joint.plan.json --checks checks.json --report attempts.json --repair-to corrected.json
```

Run diagnosis before requesting a correction. Use the approved plan and an unused destination. The tool can address known older MagCtrl numeric regions that include unit letters, incorrect fixed indices and calculations that disagree with an unambiguous plan. It can try up to three corrections, one at a time, with repeat verification. Inspect the change and the new report after each attempt.

Keep the original criteria, actions, timeouts and limits. Do not alter a result, reinterpret the requested experiment or relax a threshold to obtain a pass. If the evidence is insufficient, retain the failure report and identify the capture, expected value or decision needed for a valid correction. Deliver the verified project separately from its diagnostic history.

