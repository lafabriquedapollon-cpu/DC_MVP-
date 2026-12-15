"""Actual Windows processes/standard pipes; only hidden synthetic marker.
No service, installation, network or clinical authority."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import time
import unittest
from lot07_d5_native_ipc import Inbox, send, CONTEXT, MAX

CHILD = str(Path(__file__).with_name("lot07_d5_native_ipc.py"))
SCRIPT = str(Path(__file__).resolve())

def spawn(mode, stdout=subprocess.PIPE):
    return subprocess.Popen([sys.executable,"-B",CHILD,"--child",mode],
                            stdin=subprocess.PIPE,stdout=stdout,
                            stderr=subprocess.DEVNULL,close_fds=True,
                            env={k:v for k,v in os.environ.items()
                                 if k.upper() in ("SYSTEMROOT","WINDIR","PATH","TEMP","TMP")})

class Peer:
    def __init__(self, mode="fixture", proxy=False):
        self.proxy = proxy
        self.p = (subprocess.Popen([sys.executable,"-B",SCRIPT,"--proxy"],
                                   stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL,close_fds=True)
                  if proxy else spawn(mode))
        self.box = Inbox(self.p.stdout)
        try:
            hello = self.get()
            assert hello["event"]=="hello" and len(hello["nonce"])==64
            if not proxy:
                assert hello["pid"]==self.p.pid and hello["mode"]==mode
            self.nonce = hello["nonce"]
            self.pid = hello["pid"]
        except BaseException:
            self.close()
            raise
    def get(self, timeout=5):
        return self.box.get(timeout)
    def frame(self, seq=1, op="arm", **changes):
        f = {"v":1,"nonce":self.nonce,"seq":seq,"context":CONTEXT,"op":op}
        f.update(changes)
        return f
    def write(self, seq=1, op="arm", **changes):
        send(self.p.stdin,self.frame(seq,op,**changes))
    def raw(self, data):
        try:
            self.p.stdin.write(data)
            self.p.stdin.flush()
        except (BrokenPipeError,OSError):
            pass
    def arm(self):
        self.write()
        assert self.get()=={"event":"armed","seq":1}
    def terminal(self, reason, staged=False, error=False):
        t = self.get()
        assert t["event"]=="terminal",t
        assert t["reason"]==reason,t
        assert t["staged"]==staged and t["cleanup"] is True,t
        assert t["failure"]==error,t
        if not error:
            assert t["cleared"] is True,t
        if not self.proxy:
            assert self.p.wait(timeout=5)==int(error)
        return t
    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(timeout=5)
        self.p.stdout.close()

class Transport(unittest.TestCase):
    def peer(self, mode="fixture", proxy=False):
        p=Peer(mode,proxy)
        self.addCleanup(p.close)
        return p
    def test_positive_revoke(self):
        p=self.peer();p.arm();p.write(2,"ping")
        self.assertEqual(p.get(),{"event":"ack","seq":2})
        p.write(3,"revoke");p.terminal("REVOKED",True)
    def test_wrong_nonce(self):
        p=self.peer();p.write(nonce="0"*64);p.terminal("INVALID_FRAME")
    def test_wrong_context(self):
        p=self.peer();p.write(context="0"*64);p.terminal("INVALID_FRAME")
    def test_sequence_gap(self):
        p=self.peer();p.write(2);p.terminal("INVALID_FRAME")
    def test_boolean_sequence(self):
        p=self.peer();p.write(True);p.terminal("INVALID_FRAME")
    def test_wrong_version(self):
        p=self.peer();p.write(v=2);p.terminal("INVALID_FRAME")
    def test_extra_field(self):
        p=self.peer();p.write(extra="synthetic");p.terminal("INVALID_FRAME")
    def test_replay(self):
        p=self.peer();p.arm();p.write();p.terminal("INVALID_FRAME",True)
    def test_second_arm(self):
        p=self.peer();p.arm();p.write(2);p.terminal("INVALID_STATE",True)
    def test_duplicate_key(self):
        p=self.peer();p.raw(b'{"v":1,"v":1}\n');p.terminal("INVALID_FRAME")
    def test_oversized(self):
        p=self.peer();p.raw(b"x"*(MAX+1)+b"\n");p.terminal("INVALID_FRAME")
    def test_truncated(self):
        p=self.peer();p.raw(b'{"v":1');p.p.stdin.close();p.terminal("INVALID_FRAME")
    def test_eof_before_arm(self):
        p=self.peer();p.p.stdin.close();p.terminal("EOF")
    def test_eof_after_arm(self):
        p=self.peer();p.arm();p.p.stdin.close();p.terminal("EOF",True)
    def test_target_loss(self):
        p=self.peer();p.arm();p.write(2,"loss");p.terminal("TARGET_OR_LEASE_LOST",True)
    def test_expiry_no_renewal(self):
        p=self.peer();p.arm();p.write(2,"ping")
        self.assertEqual(p.get(),{"event":"ack","seq":2})
        p.terminal("TARGET_OR_LEASE_LOST",True)
    def test_late_arm(self):
        p=self.peer();p.terminal("ARM_TIMEOUT")
        self.assertIsNotNone(p.p.poll())
    def test_native_same_screen(self):
        p=self.peer("native");p.write();p.terminal("TARGET_DENIED")
    def test_clear_error(self):
        p=self.peer("clearfail");p.arm();p.write(2,"revoke")
        t=p.terminal("CLEAR_ERROR",True,True)
        self.assertFalse(t["cleared"])
    def test_stalled_child_watchdog(self):
        p=self.peer("stall");p.arm();p.write(2,"stall")
        # Real blocked child, watchdog deadline enforced by parent.
        with self.assertRaises(queue.Empty):
            p.get(.5)
        p.p.kill();p.p.wait(timeout=5)
        self.assertNotEqual(p.p.returncode,0)
        # Forced termination is NOT proof of graceful clear or visible privacy.
        with self.assertRaises(EOFError):
            p.get(5)
    def test_parent_process_killed(self):
        p=self.peer(proxy=True)
        # Proxy owns the child's sole write-end. Kill it, then read child's
        # terminal record through its inherited stdout, not through proxy code.
        p.p.kill();p.p.wait(timeout=5)
        p.terminal("EOF")
        with self.assertRaises(EOFError):
            p.get(5)

def proxy():
    # The outer supervisor gets child's stdout directly. The proxy holds only
    # child's stdin writer; no duplicate writer is inherited by outer process.
    child=spawn("fixture",stdout=sys.stdout.buffer)
    child.wait(timeout=15)

if __name__=="__main__":
    if sys.argv[1:]==["--proxy"]:
        proxy()
        raise SystemExit(0)
    report={"head":os.environ.get("GITHUB_SHA"),"scope":"WINDOWS_HIDDEN_SYNTHETIC_IPC",
            "clinicalAuthority":False,"physical":False,"visibleRendering":False,
            "nativeDualTopology":False,"continuousVisibleUI":False}
    out=Path(os.environ["RUNNER_TEMP"])/"d5-alt02-report.json"
    try:
        if sys.platform!="win32":
            raise RuntimeError("WINDOWS_ONLY")
        # Record elevation rather than claim hosted runner is a standard user.
        import ctypes
        report["runnerIsAdmin"]=bool(ctypes.windll.shell32.IsUserAnAdmin())
        result=unittest.TextTestRunner(verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(Transport))
        report["tests"]={"run":result.testsRun,"failures":len(result.failures),
                         "errors":len(result.errors),"skipped":len(result.skipped)}
        assert result.wasSuccessful() and result.testsRun==21 and not result.skipped
        print("D5_ALT02_IPC_PASS 21/21",flush=True)
    finally:
        out.write_text(json.dumps(report,indent=2))
        print("D5_ALT02_REPORT",json.dumps(report,sort_keys=True),flush=True)
