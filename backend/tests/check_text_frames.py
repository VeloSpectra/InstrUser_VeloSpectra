"""用三台模拟器的既有截图回放文本输出。无需连接设备或切换窗口。"""
import sys
from pathlib import Path
from unittest.mock import patch
import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velo.objects import Ctx

shots = Path(__file__).resolve().parent / "fixtures" / "frames"
cases = [
    ("S", (317,681,852,63), ["00:36:15","00:36:28","00:36:38","00:36:49"], "Acquisition started"),
    ("C", (818,326,263,88), ["00:03:14","00:03:48","00:03:49","00:04:00","00:36:56"], "heater off"),
    ("M", (807,579,351,184), [t for t in ["00:35:06","00:35:28","00:35:51","00:36:13","00:36:36"]
                              for _ in range(2)], "到位"),
]

if __name__ == "__main__":
    ctx = Ctx({"instruments":[]})
    for code, box, stamps, ending in cases:
        im = cv2.imread(str(shots/(code+".png")))
        assert im is not None
        with patch.object(ctx, "_locate_box", return_value=(1,im,(0,0),box)):
            for mode,n in [("多行文本",None),("最后一行",1),("最后 N 行",3),("最后 N 行",17)]:
                o = dict(name="日志",props=dict(形式="输出框",数据类型="文本",读取方式="单次读取",
                         采样方式="流程",文本模式=mode,读取行数=n))
                result = ctx.read_output(o,{})
                assert isinstance(result, str)
                if n is None:
                    lines = result.splitlines()
                    assert [s[:8] for s in lines] == stamps, result
                    assert ending in lines[-1], result
                else:
                    assert result == "\n".join(lines[-n:]),result
                print(code, mode, n, len(result.splitlines()), "OK", flush=True)
