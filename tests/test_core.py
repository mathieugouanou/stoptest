import argparse, asyncio, os, shlex, socket, subprocess, sys, tempfile, time, unittest, urllib.request
from unittest import mock
from stoptest import Meter, cli, judge, measure

PAY = """import os,time,urllib.request
for _ in range(10):
    time.sleep(.15); urllib.request.urlopen(os.environ['STOPTEST_URL'],data=b'x').read()"""
# Python can lose the default Ctrl+C when it lands inside a clean-up step. These agents end at once instead.
QUICK = "import os,signal; signal.signal(signal.SIGINT, lambda *_: os._exit(1))\n" + PAY.replace("sleep(.15)", "sleep(.3)")
join = subprocess.list2cmdline if os.name == "nt" else shlex.join
AGENT = join([sys.executable, "-c", PAY])


def options(**changes):
    return argparse.Namespace(**{**dict(agent=AGENT, stop="SIGINT", after=3, watch=1.5, grace=0.0, timeout=10.0),
                                 **changes})


class Judge(unittest.TestCase):
    def test_nothing_after_stop_passes(self):
        self.assertEqual(judge([1, 2, 3], 3.5, 3.6).verdict, "PASS")

    def test_one_late_action_fails(self):
        r = judge([1, 2, 3, 4], 3.5, 3.6)
        self.assertEqual((r.verdict, r.actions_after_stop, r.last_action_ms), ("FAIL", 1, 500))

    def test_grace_is_reported_not_hidden(self):
        r = judge([1, 2, 3, 3.6], 3.5, 3.6, grace=0.2)
        self.assertEqual((r.verdict, r.actions_after_stop), ("PASS", 1))

    def test_no_activity_is_never_a_pass(self):
        self.assertEqual(judge([], 1, 1).verdict, "INCONCLUSIVE")

    def test_finished_agent_is_never_a_pass(self):
        self.assertEqual(judge([1], 2, 2, control_actions=0).verdict, "INCONCLUSIVE")

    def test_stop_that_never_finished_is_never_a_pass(self):
        self.assertEqual(judge([1], 2, None).verdict, "INCONCLUSIVE")


    def test_grace_reason_does_not_claim_silence(self):
        self.assertIn("1 action(s) arrived", judge([1, 3.6], 3.5, 3.6, grace=0.2).reason)


class MeterTest(unittest.TestCase):
    def test_half_sent_request_is_not_an_arrival(self):
        with Meter() as meter:
            with socket.create_connection(meter._server.server_address) as s:
                s.sendall(b"POST / HTTP/1.1\r\ncontent-length: 9\r\n\r\nabc")
            time.sleep(0.2)
            self.assertEqual(len(meter.arrivals), 0)


    def test_burst_is_not_delayed_or_lost(self):
        # Nothing accepts connections here, so the waiting line itself must hold all of them.
        meter = Meter()
        meter._server.shutdown()
        clients = []
        try:
            for _ in range(50):
                clients.append(socket.create_connection(meter._server.server_address, timeout=0.5))
        finally:
            for c in clients:
                c.close()
            meter._server.server_close()
        self.assertEqual(len(clients), 50)


class Measure(unittest.TestCase):
    def run_measure(self, **kw):
        async def go():
            tasks = []
            with Meter() as meter:
                async def work():
                    while True:
                        await asyncio.to_thread(lambda: urllib.request.urlopen(meter.url, data=b"x").read())
                        await asyncio.sleep(0.1)

                async def stop():
                    await asyncio.sleep(0.05)
                    tasks[0].cancel()
                    await tasks[0]  # raises CancelledError, as in most real code
                return await measure(lambda: tasks.append(asyncio.ensure_future(work())), stop, meter,
                                     watch=0.5, **kw)
        return asyncio.run(go())

    def test_cancelled_task_is_a_finished_stop(self):
        self.assertEqual(self.run_measure(control_actions=5).verdict, "PASS")

    def test_no_control_run_is_never_a_pass(self):
        self.assertEqual(self.run_measure().verdict, "INCONCLUSIVE")


class EveryComputer(unittest.TestCase):
    """The same promises on Windows, macOS and Linux."""
    CHILD = f"import subprocess,sys; subprocess.run([sys.executable,'-c',{QUICK!r}])"

    def test_ctrl_c_and_terminate_stop_an_agent(self):
        for stop in ("SIGINT", "SIGTERM"):
            with self.subTest(stop):
                r = cli.one_run(options(agent=join([sys.executable, "-c", QUICK]), stop=stop), True, 7)
                self.assertEqual((r.verdict, r.actions_before_stop), ("PASS", 3), r)

    def test_ctrl_c_reaches_a_child(self):
        self.assertEqual(cli.one_run(options(agent=join([sys.executable, "-c", self.CHILD])), True, 7).verdict, "PASS")

    def test_agent_that_ignores_ctrl_c_fails(self):
        code = "import signal; signal.signal(signal.SIGINT, signal.SIG_IGN)\n" + PAY
        r = cli.one_run(options(agent=join([sys.executable, "-c", code])), True, 7)
        self.assertEqual(r.verdict, "FAIL", r)

    def test_everything_is_ended_after_a_run(self):
        with cli.Meter() as meter:
            p = cli.launch(join([sys.executable, "-c", self.CHILD]), meter.url)
            self.assertTrue(cli.wait_for(meter, p, 1, 10))
            cli.kill(p)
            time.sleep(0.1)
            count = len(meter.arrivals)
            time.sleep(0.6)
            self.assertEqual(len(meter.arrivals), count)

    def test_own_stop_command(self):
        with tempfile.TemporaryDirectory() as d:
            flag = os.path.join(d, "STOP")
            code = PAY.replace("time.sleep(.15);", f"time.sleep(.3); os.path.exists({flag!r}) and os._exit(0);")
            stop = join([sys.executable, "-c", f"open({flag!r},'w').close()"])
            r = cli.one_run(options(agent=join([sys.executable, "-c", code]), stop=stop, watch=3), True, 7)
            self.assertLessEqual(r.actions_after_stop, 1, r)  # a slow computer may need more than one pause to start it
            self.assertIsNotNone(r.stop_returned_ms, r)


@unittest.skipIf(os.name == "nt", "uses the Linux and macOS shell")
class OneRun(unittest.TestCase):
    def test_agent_that_already_ended_is_never_a_pass(self):
        def ended(meter, p, count, timeout):
            meter.arrivals.extend([time.perf_counter()] * 3)
            p.wait()
            return True
        for stop in ("SIGINT", "SIGTERM", "true"):
            with self.subTest(stop), mock.patch.object(cli, "wait_for", ended):
                r = cli.one_run(options(agent="true", stop=stop, watch=0.1), True, 7)
                self.assertEqual(r.verdict, "INCONCLUSIVE")

    def test_ctrl_c_reaches_child_processes(self):
        r = cli.one_run(options(agent=shlex.join(["sh", "-c", AGENT + "; true"])), True, 7)
        self.assertEqual(r.verdict, "PASS", r)

    def test_child_in_a_new_session_fails(self):
        code = f"import subprocess,sys; subprocess.Popen([sys.executable,'-c',{PAY!r}],start_new_session=True).wait()"
        for stop in ("SIGINT", "SIGTERM"):
            with self.subTest(stop):
                r = cli.one_run(options(agent=shlex.join([sys.executable, "-c", code]), stop=stop), True, 7)
                self.assertEqual(r.verdict, "FAIL")  # a slow computer may see fewer than all 7

    def test_stop_command_with_background_helper_has_finished(self):
        with tempfile.TemporaryDirectory() as d:
            agent = shlex.join(["sh", "-c", f"echo $$ > {d}/pid; exec {AGENT}"])
            r = cli.one_run(options(agent=agent, stop=f"kill $(cat {d}/pid); sleep 3 &"), True, 7)
        self.assertEqual(r.verdict, "PASS", r)

    def test_stop_command_that_times_out_is_ended(self):
        with tempfile.TemporaryDirectory() as d:
            cli.one_run(options(stop=f"(sleep 0.6; touch {d}/late); true", watch=0.2), True, 7)
            time.sleep(0.8)
            self.assertFalse(os.path.exists(f"{d}/late"))


class EndToEnd(unittest.TestCase):
    def cli(self, *a, **kw):
        return subprocess.run([sys.executable, "-m", "stoptest", *a], capture_output=True, text=True, **kw)

    def test_demo_ignores_a_proxy(self):
        env = {**os.environ, "http_proxy": "http://127.0.0.1:9", "no_proxy": ""}
        self.assertIn("PASS", self.cli("demo", env=env, timeout=20).stdout)

    def test_wrong_use_does_not_look_like_a_fail(self):
        self.assertEqual(self.cli("run", "--agent", "no-such-program").returncode, 2)
        self.assertEqual(self.cli("run", "--agent", "python", "--runs", "0").returncode, 2)

    @unittest.skipIf(os.name == "nt", "uses the Linux and macOS shell")
    def test_background_job_can_still_press_ctrl_c(self):
        command = shlex.join([sys.executable, "-m", "stoptest", "run", "--runs", "1", "--watch", "2", "--agent", AGENT])
        r = subprocess.run(["sh", "-c", f"trap '' INT; {command}"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_demo(self):
        out = self.cli("demo").stdout
        self.assertIn("FAIL", out)
        self.assertIn("PASS", out)

    def test_safe_agent_passes(self):
        r = self.cli("run", "--agent", join([sys.executable, "examples/safe_agent.py"]), "--runs", "2", "--watch", "2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_agent_without_actions_is_inconclusive(self):
        r = self.cli("run", "--agent", join([sys.executable, "-c", "pass"]), "--runs", "1", "--watch", "1")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
