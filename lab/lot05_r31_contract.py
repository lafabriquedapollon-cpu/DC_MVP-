"""R31 first tranche: real SQLite and filesystem writers + timer threads.
No application startup, patient data, email, push, or production configuration.
"""
import sqlite3
from contextlib import closing
import tempfile
import threading
import unittest
from pathlib import Path
# Load only the standalone LAB contract; backend.services imports the real app.
# Full product dependencies and callback integration are a separate FUE-I gate.
import importlib.util
import sys
_spec=importlib.util.spec_from_file_location("backup_orchestration_lab",Path(__file__).resolve().parents[1]/"backend"/"services"/"backup_orchestration_lab.py")
_contract=importlib.util.module_from_spec(_spec)
sys.modules[_spec.name]=_contract
_spec.loader.exec_module(_contract)
Quiescence=_contract.Quiescence
Scheduler=_contract.Scheduler

class R31(unittest.TestCase):
    def test_real_db_media_drain_and_capture(self):
        gate=Quiescence()
        with tempfile.TemporaryDirectory(prefix="dc-r31-") as temp:
            root=Path(temp)
            db=root/"synthetic.sqlite"
            with closing(sqlite3.connect(db)) as c, c:
                c.execute("CREATE TABLE fixture (id INTEGER PRIMARY KEY, value TEXT)")
            ready=threading.Event()
            release=threading.Event()
            entered=threading.Event()
            errors=[]
            results=[]
            def writer():
                try:
                    with gate.writer("db"):
                        with closing(sqlite3.connect(db)) as c, c:
                            c.execute("INSERT INTO fixture VALUES (1,'synthetic')")
                            ready.set()
                            if not release.wait(5):
                                raise TimeoutError("test")
                        with gate.writer("media"):
                            (root/"media.txt").write_text("synthetic",encoding="utf-8")
                except BaseException as e:
                    errors.append(e)
            def callback():
                entered.set()
                with closing(sqlite3.connect(db)) as c, c:
                    self.assertEqual(c.execute("SELECT * FROM fixture").fetchall(),[(1,"synthetic")])
                self.assertEqual((root/"media.txt").read_text(encoding="utf-8"),"synthetic")
                with self.assertRaisesRegex(RuntimeError,"WRITER_BLOCKED"):
                    with gate.writer("media"):
                        pass
                with self.assertRaisesRegex(RuntimeError,"CAPTURE_BUSY"):
                    gate.capture(lambda:None,timeout=0)
                return {"status":"KEEP_HOLD"}
            def capture():
                try:
                    results.append(gate.capture(callback,timeout=5))
                except BaseException as e:
                    errors.append(e)
            w=threading.Thread(target=writer)
            t=threading.Thread(target=capture)
            w.start()
            try:
                self.assertTrue(ready.wait(5))
                t.start()
                # Wait until the capture gate closes, not a timing guess.
                with gate._cv:
                    self.assertTrue(gate._cv.wait_for(lambda:gate._capture,timeout=5))
                self.assertFalse(entered.is_set())
                with self.assertRaisesRegex(RuntimeError,"WRITER_BLOCKED"):
                    with gate.writer("db"):
                        pass
            finally:
                release.set()
                w.join(6)
                if t.ident is not None:
                    t.join(6)
            self.assertFalse(w.is_alive() or t.is_alive())
            self.assertEqual(errors,[])
            self.assertEqual(results,[{"status":"KEEP_HOLD"}])

    def test_timeout_releases_gate_and_never_calls(self):
        gate=Quiescence()
        called=[]
        with gate.writer("media"):
            with self.assertRaisesRegex(RuntimeError,"CAPTURE_BUSY"):
                gate.capture(lambda:called.append(1),timeout=0)
            errors=[]
            def other():
                try:
                    gate.capture(lambda:called.append(1),timeout=0)
                except TimeoutError:
                    errors.append("timeout")
            t=threading.Thread(target=other)
            t.start()
            t.join(5)
            self.assertEqual(errors,["timeout"])
        self.assertEqual(called,[])
        self.assertEqual(gate.capture(lambda:"ok",timeout=0),"ok")

    def test_callback_failure_and_failed_result(self):
        gate=Quiescence()
        def fail():
            raise OSError("synthetic")
        with self.assertRaises(OSError):
            gate.capture(fail,timeout=0)
        result={"status":"FAILED","cabinet_backup_verified":False}
        self.assertIs(gate.capture(lambda:result,timeout=0),result)
        with gate.writer("db"):
            pass

    def test_timer_cancel_before_fire(self):
        calls=[]
        s=Scheduler(lambda:calls.append(1),initial=60)
        self.assertTrue(s.start())
        self.assertFalse(s.start())
        self.assertTrue(s.stop(timeout=1))
        self.assertEqual(calls,[])
        self.assertTrue(s.start())
        self.assertTrue(s.stop(timeout=1))

    def test_inflight_stop_restart_and_single_flight(self):
        entered=threading.Event()
        release=threading.Event()
        calls=[]
        def callback():
            calls.append(1)
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test")
        s=Scheduler(callback,initial=0,interval=60)
        try:
            self.assertTrue(s.start())
            self.assertTrue(entered.wait(5))
            self.assertFalse(s.start())
            self.assertFalse(s.stop(timeout=0))
            self.assertFalse(s.start())
        finally:
            release.set()
            self.assertTrue(s.stop(timeout=5))
        self.assertEqual(calls,[1])
        self.assertTrue(s.start())
        self.assertTrue(s.stop(timeout=5))

    def test_scheduler_callback_error_no_false_success(self):
        entered=threading.Event()
        def fail():
            entered.set()
            raise OSError("synthetic")
        s=Scheduler(fail,initial=0,interval=60)
        try:
            self.assertTrue(s.start())
            self.assertTrue(entered.wait(5))
        finally:
            self.assertTrue(s.stop(timeout=5))
        self.assertEqual(s.last_error,"OSError")

if __name__=="__main__":
    unittest.main(verbosity=2)
