# 从实验需求生成框图

[示例](#示例) · [可用步骤](#可用步骤) · [监控与故障路径](#监控与故障路径) · [模拟仪器验证](#模拟仪器验证)

在源码根目录运行。Windows 控制台使用 UTF-8。$tool 为脚本 velospectra.py，$py 为后端 Python。编译过程不执行仪器动作。

```powershell
& $py -B -X utf8 $tool catalog base.json
& $py -B -X utf8 $tool compose base.json plan.json experiment.json --backend backend
```

catalog 返回对象 key、id、所属仪器、采样方式、单选布局和名称、数值模式、手动端值、回读来源和已有流程。按 key 引用。key 为空或原 ID 难读时，给 plan 增加 `"aliases":{"amp":"原对象ID"}`。避免覆盖原名。compose 保留原对象、图片、寄存器、通知和流程，分配新工程 ID，持久寄存器从新项目开始。只对新增流程做自动与手动预检，另核实基础工程标定。新建工程把 registers 和 flows 放到 instruments 同级，使用 build --backend backend --read。

## 示例

下面的 plan.json 适用于输出 key 为 peak 的光谱仪。三次读取屏幕，用动态数组保存读数，计算均值，写入是否落在指定范围。这里的读取不会启动新扫描。

```json
{
  "registers": [
    {
      "key": "peaks",
      "name": "峰位序列",
      "type": "数值数组",
      "initial": []
    },
    {
      "key": "mean",
      "name": "平均峰位 (nm)",
      "type": "数值",
      "initial": 0
    },
    {
      "key": "rounds",
      "name": "采集次数",
      "type": "数值",
      "initial": 0
    },
    {
      "key": "accepted",
      "name": "峰位在范围内",
      "type": "布尔",
      "initial": false
    }
  ],
  "flows": {
    "峰位复测": {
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
            "op": "平均值",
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
              "在范围内",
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

## 可用步骤

每步只有一个操作，可另加 as 和 onError。as 是以英文字母开头的标识，允许数字、下划线和短横线。$name 引用第一个数据出口，$name.2 引用第二个，编号不含执行线和错误出口。引用只能指向当前路径已产生的值。条件分支、循环体、错误分支内的数据要带出时先写寄存器，汇合后 get。常数必须接线。分支与循环的回接、出口编号和监控结束框由生成器处理。

| 需求 | 步骤 |
| --- | --- |
| 顺序操作 | [截图标注](annotations.md) 中的 read、readback、click、wait、set、goto、home、ack。set 可用 `{"set":["exposure","$input"]}` |
| 谱图双输出 | `{"curve":["curve","X值数组","Y值数组"],"as":"xy"}`，用 $xy.1 和 $xy.2 |
| 常数与运算 | `{"const":{"type":"数值","value":5},"as":"a"}`，`{"calc":["*","$a",2],"as":"b"}`。支持 + - * / ^ 和后端计算名。% 的出口 1 是商，2 是余数 |
| 数据处理 | `{"process":{"op":"取元素","kind":"array_op","args":["$xy.2",1]},"as":"first"}`。数值数组与表格参数必须连线。按 backend/velo/data_ops.py 的 OPS 确定名称、类型及顺序。重名时指定 kind。选择器可填 resultType，计时器填 timer |
| 读写寄存器 | `{"get":"peaks","as":"arr"}`，`{"write":["mean","$avg"]}`，`{"append":["peaks","$p"]}`。追加到表格时传入一行数组或混合数据行，如 `{"append":["pairs",["$current","$peak"]]}`。每行的列数须与表格一致 |
| 部分读写 | `{"get":{"ref":"peaks","access":"元素","index":"$round"},"as":"point"}`，下标从 1 开始。表格单元格用 row 和 column。write 同时提供 value |
| 列表扫描 | `{"loop":{"lists":["exposure"],"combo":"配对","body":[{"set":["exposure",{"list":"当前循环的列表值"}]}]},"as":"scan"}`。用已有输入对象的 values。配对要求等长，组合做笛卡尔积。$scan 是从 1 开始的轮次，$scan.2 为第一列值。仅生成用户明确要求的设置操作 |
| 条件循环 | `{"while":{"cond":["count","<",3],"timeout":25,"body":[{"write":["count","$i"]}]},"as":"i"}`。sense 默认为成立时继续，也可用成立时退出。等待或循环的 timeout 单位为秒。用有限上限，只有明确需要时用 0 表示循环不限时 |
| 等待和终止 | `{"until":{"cond":["ready","=",1],"timeout":10}}`，`{"break":true}` 跳出当前循环，`{"stop":true}` 停止流程 |

registers 中的 type 支持数值、布尔、文本、数值数组和数值表格。initial 必填，布尔用 true/false。默认每次运行流程初始化，init 可指定启动程序时初始化、首次运行流程初始化或首次创建对象初始化。数组和表格默认动态，固定时填 fixed 为 true 和非空初值。空表格添加 columns 指定列数。

条件为 [来源,比较符,值,可选数值容差]。多个条件用 {"all":[条件,条件]} 或 {"any":[条件,条件]}。左侧用寄存器 key、输出 key 或 $步骤名。右侧可用常量、$步骤名或 {"ref":"寄存器或输出key"}。数值支持 =、!=、>、>=、<、<=、在范围内。范围填 "低~高"。反复判断取寄存器或自动采样输出，数据线保存的是上游这一次执行的值。新建普通输出可加 sampleMs 设置自动采样毫秒间隔。

## 监控与故障路径

flows 的每个值可写成步骤数组或 {"interval":0.5,"steps":[...],"monitors":[...]}。interval 是后端的最小动作间隔，范围 0.5 到 60 秒，不是采样周期。监控流程只通过寄存器与主流程交换数据，不可引用主流程数据线，不得调用另一个流程触发监控器。limit 为正整数，超过次数时走 over，默认停止。让处理分支清除触发条件，防止重复触发。两条路径至少一条能到监控结束。

普通监控用 when 或 page，from 和 to 取主流程必经的步骤别名。例如每轮写 counter，在第二轮记录一次，seen 初值 0。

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

报错对象用 `{"error":"cameraError","limit":1,"handle":[{"ack":"cameraError"}]}`。仅当用户要求关闭弹窗且确认关键字已经标定时加入 ack。只建监控器不自动点击。流程触发监控器用 flowError，名字对应步骤 onError。下面的演练主动触发两次超时，ready 和 local 均为初值 0 的数值寄存器，after 保存恢复后的读数。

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

onError 数组连接本框错误流程，执行后直接汇合，不自动重试。失败时不能使用本框的输出。流程触发监控器返回后，等待等可恢复操作由后端重新判断。命令、写入、跳转和报错确认等操作失败时不保证重试，勿假定动作未发生。没有指定异常处理时沿用后端未连接错误出口的停机策略。预检有警告需核对路径，尤其检查零次循环、分支未赋值、数据类型、监控等待和超时。

## 模拟仪器验证

仅在用户要求验证模拟器时使用同目录下的 simulate.py。依赖 [模拟器环境](advanced.md) 中的可信本地源码及 Python 环境。单仪器模式每次调用新建一台独立模型，验证源码版本和窗口归属。只运行 --flow 指定的只读流程，可重复传参。双仪器验证、结果断言与诊断见 [联合实验](joint.md)。命令、输入、页面跳转、报错确认、邮件与通知不在运行范围内。遇到这类流程保留动作做预检，另建只读副本验证计算和分支，明确列出未测试的动作。

```powershell
$test = Join-Path $skillRoot "scripts/simulate.py"
& $py -B -X utf8 $test spectrometer experiment.json --lang zh-CN --source "virtual instruments/src" --backend backend --flow "峰位复测"
& $py -B -X utf8 $test magnet magnet.json --lang zh-CN --source "virtual instruments/src" --backend backend --flow "三次电流均值判定" --current 1.5
```

测试使用 InstrUser_VeloSpectra 执行引擎与后台窗口截图，关闭自动切换输入法，不向桌面发送键鼠事件。光谱仪每 1.25 秒刷新一次。MagCtrl 初始电流默认 0.5 A，--current 可设 -2 至 2 A 的值验证边界。每条流程使用独立引擎，--timeout 默认 60 秒。MagCtrl 模板中的 vs_amp、vs_volts 与光谱仪的标准数字结果框会逐次与独立模型显示值核对，comparisons 有不符时验证命令返回非零。对其他 ID 和光谱图仍需单独核实。检查返回的 status、寄存器值、监控触发次数和 events 执行顺序，按输出重算统计量，另用范围内和范围外数据覆盖双分支。仅有 finished 不足以证明结果正确。演练中的预期超时应在记录中明确标注。未测试前台键鼠或真实仪器时应如实说明。
