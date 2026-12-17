"""1.2.15 data blocks, stepping and event trace. No device access."""
import json
import math
import time
import unittest
from test_phase1 import engine, node, link, config
from test_1214 import simple
from velo import data_ops as ops, registers


class DataTests(unittest.TestCase):
    def test_operations(self):
        a, b = [1,2,3], [4,5,6]
        m = [a,b]
        cases = [
            ("创建数组", [3,2], [2,2,2]), ("数组长度",[a],3), ("取元素",[a,2],2),
            ("截取数组",[a,2,2],[2,3]), ("拼接数组",[a,b],a+b),
            ("插入元素",[a,4,9],a+[9]), ("删除元素",[a,2,2],[1]),
            ("创建表格",[2,2,3],[[3,3],[3,3]]), ("取元素",[m,2,3],6), ("提取行",[m,2],b), ("提取列",[m,2],[2,5]),
            ("转置",[m],[[1,4],[2,5],[3,6]]), ("纵向合并",[m,m],m+m),
            ("横向合并",[m,m],[a+a,b+b]), ("最大值",[a],3), ("最小值",[a],1),
            ("平均值",[a],2), ("标准差",[a],math.sqrt(2/3)), ("样本标准差",[a],1), ("求和",[a],6),
            ("AND",[True,False],False), ("OR",[True,False],True), ("XOR",[True,True],False),
            ("NOT",[True],False), ("选择",[False,1,9],9),
            ("拼接文本",["A","B"],"AB"), ("分割文本",["A,B",",",2],"B"),
            ("查找文本",["甲乙","乙"],2), ("替换文本",["甲乙甲","甲","丙"],"丙乙丙"),
            ("格式化",["{} V",1.5,2],"1.50 V"), ("数值转文本",[1],"1"),
            ("文本转数值",["001.5e1"],15), ("布尔转数值",[False],0), ("数值转布尔",[-2],True),
            ("时间差",[12,5],7), ("启动计时器",[],0), ("读取计时器",[],2)]
        timers={}
        for op,values,expected in cases:
            with self.subTest(op=op):
                t=next(t for t in ops.OPS if op in ops.OPS[t] and len(ops.OPS[t][op])==len(values)+1)
                d={"op":op}
                ops.validate(t,d,range(len(values)))
                result=ops.evaluate(t,d,values.__getitem__,timers,lambda:12 if op=="读取计时器" else 10)
                self.assertEqual(result,expected)
        self.assertGreater(ops.evaluate("time_op",{"op":"当前时间"},None,{},None),0)
        self.assertIn(":",ops.evaluate("time_op",{"op":"本地时间文本"},None,{},None))
        self.assertEqual(len(cases)+2,sum(map(len,ops.OPS.values())))

    def test_invalid(self):
        for op,values in [("取元素",[[1],0]), ("删除元素",[[1],1,2]), ("创建数组",[2.5,0]),
                          ("创建表格",[1000,1000,0]), ("提取列",[[[1]],2]), ("平均值",[[]]),
                          ("样本标准差",[[1]]), ("读取计时器",[]), ("替换文本",["a"*1000,"a","z"*1000]),
                          ("横向合并",[[[1]],[[1],[2]]]), ("分割文本",["X","",1]), ("文本转数值",["nan"])]:
            t=next(t for t in ops.OPS if op in ops.OPS[t])
            with self.subTest(op=op), self.assertRaises(ValueError):
                ops.evaluate(t,{"op":op},values.__getitem__,{},lambda:5)

    def test_select_requires_all_inputs(self):
        for k,x in [("数值",2),("文本","001"),("布尔",False),("数值数组",[1]),("数值表格",[[2]])]:
            seen=[]
            def read(i):
                seen.append(i)
                return True if i==0 else x
            self.assertEqual(ops.evaluate("select_value",{"resultType":k},read,{},None),x)
            self.assertEqual(seen,[0,1,2])

    def test_catalog(self):
        from pathlib import Path
        import re
        src=(Path(__file__).parents[2]/"frontend/index.html").read_text("utf8")
        for name,options in ops.OPS.items():
            data=re.search(r"^  "+name+r": (\{.*\}),?$",src,re.M)
            self.assertEqual(json.loads(data[1]),json.loads(json.dumps(options,ensure_ascii=False)))

    def test_end_to_end(self):
        cfg=simple()
        ns=cfg["flow"]["drawflow"]["F"]["data"]
        ns["4"]=node("array_op",op="创建数组",fixed0=True,arg0=3,fixed1=True,arg1=2,errmon="errorFlow")
        ns["5"]=node("stats",op="求和",errmon="errorFlow")
        ns["5"]["inputs"]["input_2"]=link(4)
        ns["2"]["inputs"]["input_2"]=link(5)
        e=engine.Engine()
        e._prepare(cfg,"F",None,False)
        e._run_chain("1")
        self.assertEqual(e.regs["r"],6)
        trace=e.snapshot()["trace"]
        self.assertTrue(any(row[2:]==("4","5","output_2","input_2") for row in trace))
        self.assertTrue(any(row[2:]==("1","2","output_1","input_1") for row in trace))
        ns["4"]["data"]["arg0"]=-3
        with self.assertRaisesRegex(RuntimeError,"长度"):
            e.preflight(cfg,"F")
        ns["4"]=node("const",valueType="文本",value="hello")
        ns["5"]["inputs"]["input_2"]=link(4,1)
        with self.assertRaisesRegex(RuntimeError,"需要数值数组"):
            e.preflight(cfg,"F")

    def test_error_exit(self):
        ns={"1":node("start",2),"2":node("convert",3,None,4,op="文本转数值",fixed0=True,arg0="abc",errmon="errorFlow"),
            "3":node("end"),"4":node("end")}
        ns["2"]["inputs"]["input_1"]=link(1,1)
        e=engine.Engine()
        e._prepare(config(ns),"F",None,False)
        e._run_chain("1")
        self.assertEqual(e.node,"4")
        self.assertIn("error",e.main_probes.snapshot()["points"][0])

    def test_note_signature(self):
        m=simple()["flow"]["drawflow"]["F"]
        before=registers.flow_signature(m)
        m["data"]["4"]["data"]["note"]="test"
        self.assertEqual(before,registers.flow_signature(m))


class DebugTests(unittest.TestCase):
    def wait(self,e,condition):
        deadline=time.monotonic()+3
        while not condition() and time.monotonic()<deadline:
            time.sleep(.005)
        self.assertTrue(condition(),e.snapshot())

    def start(self,nid):
        cfg=simple("数值",15)
        cfg["_breakpoints"]=[nid]
        e=engine.Engine()
        e.start(cfg,"F")
        self.addCleanup(e.stop)
        self.wait(e,lambda:e.status=="paused" and e.break_at==nid)
        self.assertEqual(e.regs["r"],0)
        return e

    def test_before_and_step(self):
        e=self.start("2")
        e.resume(True)
        self.wait(e,lambda:e.status=="paused" and e.regs["r"]==15)
        e.resume(False)
        self.wait(e,lambda:e.status=="finished")
        self.assertEqual(e.main_probes.snapshot()["points"][0]["count"],1)

    def test_lazy_break(self):
        e=self.start("4")
        self.assertEqual(e.main_probes.snapshot()["points"],[])
        e.resume(False)
        self.wait(e,lambda:e.status=="finished")
        self.assertEqual(e.regs["r"],15)

    def test_stop(self):
        e=self.start("2")
        e.stop()
        self.wait(e,lambda:e.status=="stopped")
        self.assertEqual(e.regs["r"],0)


if __name__=="__main__":
    unittest.main(verbosity=2)
