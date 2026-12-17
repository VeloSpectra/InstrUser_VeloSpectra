"""回放 FiveLab 的实际帧，不点击桌面，不向仪器写入。"""
import json
import sys
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from velo import objects, graph_samples, vision
from velo.diagnostics import graph_data

screens = Path(__file__).resolve().parent / "fixtures" / "frames"


def read(key, box, **props):
    im=cv2.imread(str(screens/(key+".png")))
    assert im is not None
    ctx=objects.Ctx({"instruments":[]})
    o=dict(name=key,props=dict(坐标轴="手动填写范围",**props))
    with patch.object(ctx,"_locate_box",return_value=(1,im,(0,0),box)):
        c=(ctx._curve_once if key=="S" else ctx._contour_once)(o,{})
    s=graph_samples.samples(c,o['props'])
    diag=graph_data(c,props=o['props'])
    json.dumps(diag,allow_nan=False)
    assert diag['sampled']['x']==s['x'] and diag['sampled']['y']==s['y']
    return c,s,diag["sampled"]

if __name__=='__main__':
    # 使用图上 0、40000 刻度所在行，保持绘图区 X 左右边界为 200、1100 nm。
    c,s,preview=read("S",(383,129,775,464),曲线颜色="#0050c8",曲线颜色容差=10,
                   X最小=200,X最大=1100,Y最小=0,Y最大=40000,X采样点数=128)
    assert len(s['x'])==len(s['y'])==128
    peak=vision.curve_stats(c['x'],c['y'],'峰位')
    print('光谱仪',len(c['x']),len(s['x']),round(peak,3),round(max(c['y']),2))
    assert abs(peak-674.19)<10 and abs(max(c['y'])-37986)<500
    # 光斑仪 Y 随屏幕行向下递增，读屏时按实际方向标定。
    c,s,preview=read("B",(17,114,600,450),X最小=0,X最大=1094.5,Y最小=819.5,Y最大=0,
        色表="读取图中的色条",框位置_ticks={"cb":dict(dx=615,dy=1,w=12,h=448)},
        色条刻度="手动填写范围",Z最小=0,Z最大=4095,X采样点数=64,Y采样点数=48,
        无效像素处理="填指定值",无效填充值="-1")
    z=np.array(preview['z'])
    assert z.shape==(48,64) and len(s['x'])==64 and len(s['y'])==48
    assert np.array_equal(z==-1,~np.isfinite(s['z']))
    r,j=np.unravel_index(z.argmax(),z.shape)
    print('光斑仪',c['z'].shape,z.shape,round(s['x'][j],2),round(s['y'][r],2),round(z.max(),2),preview['missing'])
    assert abs(z.max()-2373)<150 and abs(s['x'][j]-605.2)<40 and abs(s['y'][r]-478.9)<40
