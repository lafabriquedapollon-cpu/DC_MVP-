"""R33-C: explicit operation ownership and timer boundary, not a live gate."""
import asyncio
import importlib.util
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

spec=importlib.util.spec_from_file_location("r33_operation_lab",Path(__file__).resolve().parents[1]/"backend"/"services"/"backup_orchestration_lab.py")
lab=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=lab
spec.loader.exec_module(lab)

class OperationContract(unittest.TestCase):
    def test_async_unrelated_task_cannot_enter_during_drain(self):
        gate=lab.OperationQuiescence()
        result=[]
        errors=[]
        async def main():
            with gate.writer("db") as lease:
                def capture():
                    try:
                        result.append(gate.capture(lambda:"HOLD",timeout=5))
                    except BaseException as e:
                        errors.append(type(e).__name__)
                t=threading.Thread(target=capture)
                t.start()
                try:
                    with gate._cv:
                        self.assertTrue(gate._cv.wait_for(lambda:gate._capture,timeout=5))
                    async def unrelated():
                        with self.assertRaisesRegex(RuntimeError,"WRITER_BLOCKED"):
                            with gate.writer("media"):
                                self.fail("admitted")
                    await asyncio.create_task(unrelated())
                    with gate.writer("media",lease=lease):
                        self.assertEqual(result,[])
                finally:
                    pass
            await asyncio.to_thread(t.join,6)
            self.assertFalse(t.is_alive())
        asyncio.run(main())
        self.assertEqual(errors,[])
        self.assertEqual(result,["HOLD"])

    def test_expired_and_foreign_lease(self):
        a,b=lab.OperationQuiescence(),lab.OperationQuiescence()
        with a.writer("db") as lease:
            with self.assertRaisesRegex(RuntimeError,"LEASE_INVALID"):
                with b.writer("media",lease=lease):
                    self.fail("foreign")
        with self.assertRaisesRegex(RuntimeError,"LEASE_INVALID"):
            with a.writer("db",lease=lease):
                self.fail("expired")

    def test_nested_lease_must_not_outlive_owner(self):
        gate=lab.OperationQuiescence()
        with gate.writer("db") as lease:
            child=gate.writer("media",lease=lease)
            child.__enter__()
        try:
            with self.assertRaisesRegex(RuntimeError,"LEASE_INVALID"):
                with gate.writer("db",lease=lease):
                    self.fail("closed owner")
            with self.assertRaises(TimeoutError):
                gate.capture(lambda:self.fail("premature capture"),timeout=0)
        finally:
            child.__exit__(None,None,None)
        self.assertEqual(gate.capture(lambda:7,timeout=0),7)

    def test_real_db_media_drain_and_scheduler(self):
        gate=lab.OperationQuiescence()
        ready=threading.Event()
        release=threading.Event()
        called=threading.Event()
        errors=[]
        results=[]
        with tempfile.TemporaryDirectory(prefix="dc-r33c-") as name:
            root=Path(name)
            db=root/"fixture.sqlite"
            media=root/"fixture.bin"
            with closing(sqlite3.connect(db)) as c,c:
                c.execute("CREATE TABLE fixture(id INTEGER PRIMARY KEY)")
            def writer():
                try:
                    with gate.writer("db") as lease:
                        with closing(sqlite3.connect(db)) as c,c:
                            c.execute("INSERT INTO fixture VALUES(1)")
                            ready.set()
                            if not release.wait(5):
                                raise TimeoutError("writer")
                        with gate.writer("media",lease=lease):
                            media.write_bytes(b"synthetic")
                except BaseException as e:
                    errors.append(type(e).__name__)
            expected={"status":"KEEP_HOLD","cabinet_backup_verified":False}
            def backup():
                with closing(sqlite3.connect(db)) as c:
                    self.assertEqual(c.execute("SELECT id FROM fixture").fetchall(),[(1,)])
                self.assertEqual(media.read_bytes(),b"synthetic")
                with self.assertRaisesRegex(RuntimeError,"WRITER_BLOCKED"):
                    with gate.writer("db"):
                        self.fail("write during capture")
                with self.assertRaisesRegex(RuntimeError,"CAPTURE_BUSY"):
                    gate.capture(lambda:None,timeout=0)
                called.set()
                return expected
            boundary=lab.BackupBoundary(gate,backup,drain_timeout=5,initial=0,interval=60,on_result=results.append)
            t=threading.Thread(target=writer)
            t.start()
            try:
                self.assertTrue(ready.wait(5))
                self.assertTrue(boundary.start())
                self.assertFalse(boundary.start())
                with gate._cv:
                    self.assertTrue(gate._cv.wait_for(lambda:gate._capture,timeout=5))
                self.assertFalse(called.is_set())
                self.assertFalse(boundary.stop(timeout=0))
                self.assertFalse(boundary.start())
            finally:
                release.set()
                t.join(6)
                self.assertTrue(boundary.stop(timeout=6))
            self.assertFalse(t.is_alive())
            self.assertEqual(errors,[])
            self.assertEqual(results,[expected])
            self.assertIs(results[0],expected)
            self.assertIsNone(boundary.last_error)

    def test_failed_status_and_exception_not_upgraded(self):
        gate=lab.OperationQuiescence()
        failed={"status":"FAILED","cabinet_backup_verified":False}
        results=[]
        b=lab.BackupBoundary(gate,lambda:failed,drain_timeout=0,on_result=results.append)
        self.assertIs(b.run_once(),failed)
        self.assertEqual(results,[failed])
        def bad():
            raise OSError("synthetic")
        b=lab.BackupBoundary(gate,bad,drain_timeout=0,on_result=results.append)
        with self.assertRaises(OSError):
            b.run_once()
        self.assertEqual(results,[failed])
        with gate.writer("media"):
            pass

    def test_independent_async_task_same_thread_no_implicit_nesting(self):
        gate=lab.OperationQuiescence()
        async def check():
            with gate.writer("db") as first:
                async def other():
                    with gate.writer("media") as second:
                        self.assertIsNot(first,second)
                await asyncio.create_task(other())
        asyncio.run(check())
        self.assertEqual(gate.capture(lambda:"done",timeout=0),"done")

    def test_failed_drain_reopens_gate(self):
        gate=lab.OperationQuiescence()
        with gate.writer("db"):
            with self.assertRaises(TimeoutError):
                gate.capture(lambda:self.fail("callback"),timeout=0)
            with gate.writer("media"):
                pass
        self.assertEqual(gate.capture(lambda:1,timeout=0),1)

if __name__=="__main__":
    unittest.main()
