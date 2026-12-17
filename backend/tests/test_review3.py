"""三查 03–06。使用内存流程、虚拟时钟和模拟读数，不访问仪器或邮件服务器。"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_phase1 import node, link, config, engine
from test_1212 import reg, branch
from test_1216 import nodes, prepare
from test_1217 import wires
from test_paths import cond
import test_monitor_rules as monitors
from velo import registers, validation, window


def diamonds(count):
    ns = {"1": node("start", 2)}
    for j in range(count):
        k = 2 + 4*j
        ns[str(k)] = node("branch", k+1, k+2, cond=cond(), errmon="errorFlow")
        for p in (1, 2):
            ns[str(k+p)] = node("calc", k+3, op="加 A+B", a="1", b=str(p), errmon="errorFlow")
            wires(ns, k+p, (k,p))
        join = ns[str(k+3)] = node("reg_set", k+4, ref="r", errmon="errorFlow")
        wires(ns, k+3, (k+1,1), (k+2,1))
        join["inputs"]["input_2"] = link(k+1)
        join["inputs"]["input_2"]["connections"] += link(k+2)["connections"]
    ns[str(2+4*count)] = node("end")
    return dict(config(ns), registers=[reg("r", "数值", 0)])


class PathChecks(unittest.TestCase):
    def test_dead_results_do_not_multiply_paths(self):
        cfg = diamonds(10)
        # 用校验次数代替依赖机器性能的时间上限。
        check = validation.InputPlan.missing
        with patch.object(validation.InputPlan, "missing", autospec=True, side_effect=check) as calls:
            prepare(cfg)
        self.assertLessEqual(calls.call_count, len(nodes(cfg)) * 2)

    def test_later_lazy_use_needs_both_alternatives(self):
        cfg = diamonds(4)
        ns = nodes(cfg)
        # 最后一个汇合点改为按需引用第一组分支的结果。
        ns["20"] = node("calc", b="1", errmon="errorFlow")
        ns["20"]["inputs"]["input_2"] = ns["5"]["inputs"]["input_2"]
        ns["17"]["inputs"]["input_2"] = link(20)
        prepare(cfg)
        ns["20"]["inputs"]["input_2"]["connections"].pop()
        with self.assertRaisesRegex(RuntimeError, "尚未执行"):
            prepare(cfg)

    def test_signature_and_initialization_follow_data_order_only(self):
        ns = {"1": node("start", 2), "2": node("reg_set", 3, ref="r", errmon="errorFlow"),
              "3": node("end"), "4": node("const", value="10", valueType="数值"),
              "5": node("const", value="20", valueType="数值")}
        port = ns["2"]["inputs"]["input_2"] = link(4, 1)
        port["connections"] += link(5, 1)["connections"]
        cfg = dict(config(ns), registers=[reg("r", "数值", 0)])
        cfg["registers"][0]["props"]["初始化方式"] = "首次运行流程初始化"
        e = prepare(cfg)
        e._run_chain("1")
        self.assertEqual(e.regs["r"], 10)
        e._prepare(cfg, "F", None, False)
        self.assertEqual(e.regs["r"], 10)
        port["connections"].reverse()
        e._prepare(cfg, "F", None, False)
        self.assertEqual(e.regs["r"], 0)
        e._run_chain("1")
        self.assertEqual(e.regs["r"], 20)
        module = diamonds(1)["flow"]["drawflow"]["F"]
        before = registers.flow_signature(module)
        module["data"]["5"]["inputs"]["input_1"]["connections"].reverse()
        self.assertEqual(registers.flow_signature(module), before)


class GraphTiming(unittest.TestCase):
    def setup_graph(self, ms, stable):
        cfg = monitors.example()
        monitors.ReviewAndQueue.output(cfg, "谱图")
        cfg["instruments"][0]["output"][0]["props"].update({"采样间隔(ms)": ms, "稳定时间(秒)": stable})
        nodes(cfg)["5"]["data"].update(trig="图形稳定", ref="o")
        return monitors.started(cfg)

    def test_no_early_or_duplicate_hits_and_no_stale_sample(self):
        e = self.setup_graph(5000, 2)
        m = e.mons[0]
        e.ctx.graph_frame = Mock(side_effect=[1, 1, None, 1, 1])
        for t in (0, 1, 2, 4.99, 5, 5.01, 10, 10.5, 15, 19, 20):
            with patch.object(e, "clock", return_value=t):
                self.assertEqual(bool(e._mon_hit(m, False)), t in (5, 20))
        self.assertEqual(e.ctx.graph_frame.call_count, 5)

    def sample_during_wait(self, e):
        e.nodes["2"]["data"]["sec"] = 1.1
        # 末帧异步返回，留出一个独立于监控范围的主流程等待框。
        e.nodes["3"] = node("wait", 4, sec=.15, errmon="errorFlow")
        samples = []
        def frame(*args):
            samples.append(e.clock())
            return 1
        e.ctx.graph_frame = frame
        e.mons[0]["max"] = 6
        e._run_chain("1")
        # 最后一帧由区间结束主动读取，只有此前的定时采样遵守周期。
        periodic = samples[:-1]
        self.assertGreaterEqual(len(periodic), 4)
        self.assertLessEqual(len(periodic), 5)
        self.assertTrue(all(b-a >= .24 for a,b in zip(periodic,periodic[1:])), samples)
        self.assertGreaterEqual(samples[-1]-samples[0], 1.04)
        return samples

    def test_subsecond_sampling_during_wait(self):
        self.sample_during_wait(self.setup_graph(250, 10))

    def test_slow_graph_handler_allows_main_clock_to_progress(self):
        e = self.setup_graph(250, 0.25)
        e.nodes["6"] = node("wait", 8, sec=0.5, errmon="errorFlow")
        samples = self.sample_during_wait(e)
        self.assertEqual(e.mons[0]["count"], len(samples)-1)


class TextEquality(unittest.TestCase):
    def test_lamp_direct_and_wire(self):
        for ref in ("o", "@1"):
            for cmp, target in (("等于", "4"), ("不等于", "3")):
                cfg = branch(dict(ref=ref, cmp=cmp, value="RUN"))
                monitors.ReviewAndQueue.output(cfg, "指示灯")
                if ref == "@1":
                    nodes(cfg)["8"] = node("read_output", ref="o")
                    nodes(cfg)["2"]["inputs"]["input_2"] = link(8)
                e = prepare(cfg)
                e.ctx.read_output = Mock(return_value="Run")
                e._run_chain("1")
                self.assertEqual(e.node, target)

    def test_names_and_process(self):
        cfg = {"registers": [reg("A", "文本", ""), reg("a", "文本", "")]}
        self.assertEqual(len(registers.definitions(cfg)), 2)
        w = SimpleNamespace(process="Test.exe", title="仪器", cls="Main")
        self.assertTrue(window._matches(w, window.match_rule(w)))
        self.assertFalse(window._matches(w, dict(window.match_rule(w), process="TEST.exe")))

    def test_remote_dispatch_exact_subject_and_sender(self):
        keys = [("1", "Run"), ("2", "RUN")]
        ns = {k: node("mail_recv", 3, recv=k) for k, _ in keys}
        ns["3"] = node("end")
        cfg = {"settings": {"imap_from": "Tester@example.invalid"},
               "flow": {"drawflow": {engine.MAIL_FLOW: {"data": ns}}},
               "notifies": [{"id": k, "name": c, "props": {"方向": "接收", "命令": c}} for k, c in keys]}
        e = engine.Engine()
        with patch.object(engine.mailer, "Inbox") as inbox, patch.object(engine.threading, "Thread") as thread:
            code = e.remote_on(cfg)
            message = dict(subject="Run", body=code, **{"from": "Tester@example.invalid"})
            inbox.return_value.poll.return_value = [dict(message, subject="run"),
                                                   dict(message, **{"from": "tester@example.invalid"}), message]
            e._enqueue = Mock()
            with patch.object(e.remote["stop"], "wait", side_effect=[False, True]):
                thread.call_args.kwargs["target"]()
            e._enqueue.assert_called_once()
            self.assertEqual(e._enqueue.call_args.args[0][0], "1")
            e.remote_off()


if __name__ == "__main__":
    unittest.main(verbosity=2)
