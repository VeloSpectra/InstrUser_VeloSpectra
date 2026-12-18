# Generating and checking flows

## Add a flow to an existing project

```powershell
& $py -B -X utf8 $tool catalog base.json
& $py -B -X utf8 $tool compose base.json plan.json experiment.json --backend backend
```

Catalog lists the original IDs, names, object types and flows. Use unambiguous keys. For an existing object with a long ID, add `{"aliases":{"amp":"original-id"}}` to the plan. Use unique keys for new objects and unique names for new flows. Generate a separate destination. Composition checks both the existing and added graphs. Review every preflight warning. A successful import verifies structure only.

This example reads the existing peak wavelength three times and saves the mean and an acceptance flag. A screen read does not start a new acquisition.

```json
{
  "registers": [
    {
      "key": "peaks",
      "name": "Peak positions",
      "type": "Numeric array",
      "initial": []
    },
    {
      "key": "mean",
      "name": "Mean peak position (nm)",
      "type": "Number",
      "initial": 0
    },
    {
      "key": "rounds",
      "name": "Read count",
      "type": "Number",
      "initial": 0
    },
    {
      "key": "accepted",
      "name": "Peak within range",
      "type": "Boolean",
      "initial": false
    }
  ],
  "flows": {
    "Repeat peak readings": {
      "interval": 0.5,
      "steps": [
        {
          "loop": {
            "count": 3,
            "body": [
              {
                "read": "peak",
                "as": "p"
              },
              {
                "append": [
                  "peaks",
                  "$p"
                ]
              },
              {
                "write": [
                  "rounds",
                  "$round"
                ]
              },
              {
                "wait": 0.55
              }
            ]
          },
          "as": "round"
        },
        {
          "get": "peaks",
          "as": "values"
        },
        {
          "process": {
            "op": "Mean",
            "args": [
              "$values"
            ]
          },
          "as": "avg"
        },
        {
          "write": [
            "mean",
            "$avg"
          ]
        },
        {
          "if": {
            "cond": [
              "$avg",
              "In range",
              "200~1100"
            ],
            "then": [
              {
                "write": [
                  "accepted",
                  true
                ]
              }
            ],
            "else": [
              {
                "write": [
                  "accepted",
                  false
                ]
              }
            ]
          }
        }
      ]
    }
  }
}
```

## Steps and wires

Each step has one action, an optional `as` name and optional `onError` handling. Refer to a preceding result as `$step` or its second output as `$step.2`. The generator creates reciprocal data wires and execution links. Keep named values on their execution path. Use a register when multiple branches must provide a value after a merge.

- `read` samples an output. `readback` reads the state of an input. `curve` reads one or more quantities from a trace. Check the units and the order of the output ports.
- `click` invokes an existing command. `set` writes an input. `goto` and `home` navigate between calibrated pages. `ack` uses the configured error acknowledgment. Include each required action explicitly and only with authorization.
- `wait` takes a duration in seconds. A fixed wait cannot establish that an instrument reached its target.
- `const` supplies a typed constant. `calc` takes an operator and its operands, for example `{"calc":["*","$i","$u"],"as":"power"}`. Arithmetic includes addition, subtraction, multiplication, division, powers, quotient and remainder. Check zero divisors and units.
- `process` supplies the operation and its ordered arguments. For example, use `{"process":{"kind":"array_op","op":"Get element","args":["$values",1]},"as":"first"}`. Wire any dynamic index to the intended port.
- `get` reads a register. `write` replaces a value. `append` adds one element or a complete row. Choose `Element` and a one-based index to address an array item. For a table, supply both row and column when accessing a cell.

## State, scans and decisions

Registers support Number, Text, Boolean, Numeric array and Numeric table. Set a compatible initial value and define a fixed column count for tables. The `init` setting determines whether to reset Each run, At startup, First run of a flow or On creation. Check initialization when changing an existing flow. Name the intended unit in the register label.

Use `loop` with a count for repeated work. The loop's `as` value exposes its iteration. For scan lists, `Pair by row` requires equal lengths. `Cartesian product` visits all combinations. For a calibrated scan input use `{"set":["exposure",{"list":"Current loop value"}]}` inside the loop. Check the first and last points and the expected number of iterations.

A condition has a left operand, operator, right operand and optional tolerance. For `In range` specify both limits as `"low~high"`. Combine comparisons using `all` or `any`. Use `if` for alternatives, `while` for a conditional loop and `until` for a wait with polling. Set a finite timeout when a failed read could otherwise stall the experiment. Choose `Continue while true` or `Exit when true` explicitly for a conditional loop. Set `sampleMs` in milliseconds. Use `break` inside a loop or `stop` to end the flow.

## Monitoring and errors

The following flow fragment expects number registers counter and seen initialized to zero, a numeric array samples and an intensity output. Its monitor records the second iteration.

```json
{
  "interval": 0.5,
  "steps": [
    {
      "while": {
        "cond": [
          "counter",
          "<",
          3
        ],
        "timeout": 25,
        "body": [
          {
            "write": [
              "counter",
              "$cycle"
            ]
          },
          {
            "read": "intensity",
            "as": "readout"
          },
          {
            "append": [
              "samples",
              "$readout"
            ]
          },
          {
            "wait": 0.65
          }
        ]
      },
      "as": "cycle"
    },
    {
      "until": {
        "cond": [
          "seen",
          "=",
          2
        ],
        "timeout": 4
      },
      "as": "checked"
    }
  ],
  "monitors": [
    {
      "when": {
        "all": [
          [
            "counter",
            "=",
            2
          ],
          [
            "seen",
            "=",
            0
          ]
        ]
      },
      "from": "cycle",
      "to": "checked",
      "limit": 1,
      "handle": [
        {
          "get": "counter",
          "as": "captured"
        },
        {
          "write": [
            "seen",
            "$captured"
          ]
        }
      ]
    }
  ]
}
```

Use a monitor interval from 0.5 to 60 seconds. Use `when` for a condition or `page` to watch a page. Bound the active region with `from` and `to` step names. A positive integer `limit` caps the allowed triggers. Exceeding it stops execution. Keep monitor handlers separate from the main flow and communicate through registers. Do not wire the handler to the main graph or invoke another monitor inside it.

An instrument error monitor can use `{"error":"cameraError","limit":1,"handle":[{"ack":"cameraError"}]}` when acknowledgment is permitted. A named `onError` targets a matching `flowError` handler. A local array handles an error in place. Neither implies a repeat of the failed instrument command. The next fragment deliberately times out twice to test both routes. Prepare number registers ready, local and after before using it.

```json
{
  "interval": 0.5,
  "steps": [
    {
      "until": {
        "cond": [
          "ready",
          "=",
          1
        ],
        "timeout": 0.35
      },
      "onError": "recover"
    },
    {
      "until": {
        "cond": [
          "ready",
          ">",
          10
        ],
        "timeout": 0.35
      },
      "onError": [
        {
          "write": [
            "local",
            1
          ]
        }
      ]
    },
    {
      "read": "peak",
      "as": "final"
    },
    {
      "write": [
        "after",
        "$final"
      ]
    }
  ],
  "monitors": [
    {
      "flowError": "recover",
      "limit": 1,
      "handle": [
        {
          "write": [
            "ready",
            1
          ]
        }
      ]
    }
  ]
}
```

## Read-only verification

```powershell
$test = Join-Path $skillRoot "scripts/simulate.py"
& $py -B -X utf8 $test spectrometer experiment.json --lang en-US --source "virtual instruments/src" --backend backend --flow "Repeat peak readings"
& $py -B -X utf8 $test magnet magnet.json --lang en-US --source "virtual instruments/src" --backend backend --flow "Check mean current" --current 1.5
```

Set the flow name to one that exists in the generated file. The isolated simulations load trusted bundled sources. They test supported read-only flows and never authorize commands on equipment. The simulated spectrum refreshes approximately every 1.25 seconds. Faster reads may return the same frame. The magnetic model defaults to 0.5 A and accepts −2 to +2 A. The default run timeout is 60 seconds. Compare the actual read count, register values and calculated results against the plan. Record skipped actions and any remaining checks for the operator.

