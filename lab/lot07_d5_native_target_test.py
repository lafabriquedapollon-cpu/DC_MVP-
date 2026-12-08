"""ALT-01: policy fixtures and real Win32 own-window capability.
No clinical or physical qualification. Native runner windows stay hidden."""
import dataclasses
import json
import os
from pathlib import Path
import sys
import unittest
from lot07_d5_native_target import Rect, Monitor, WindowState, Observation, TargetGate, NativeWindows

A = Monitor(1, Rect(0,0,1000,800), Rect(0,0,1000,760))
B = Monitor(2, Rect(-1200,0,0,900), Rect(-1200,0,0,860))
P = WindowState(11,7,1,Rect(10,10,800,700),96)
C = WindowState(12,7,2,Rect(-1100,20,-100,700),144)
GOOD = Observation((A,B),P,C)

class Policy(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.now = 10.0
        self.g = TargetGate(7,11,12,lambda:self.calls.append("clear"),
                            lambda x:self.calls.append(x),lambda:self.now)
    def begin(self, obs=GOOD, **kw):
        return self.g.begin(obs,explicit=kw.get("explicit",True),
                            authority=kw.get("authority",True),ttl=kw.get("ttl",2))
    def test_positive_and_no_reopen(self):
        self.assertTrue(self.begin())
        self.assertEqual(self.calls,[])
        self.assertTrue(self.g.publish(lambda:GOOD,authority=True))
        self.g.close()
        self.g.close()
        self.assertFalse(self.begin())
        self.assertEqual(self.calls,["SYNTHETIC LAB — NO PATIENT DATA","clear"])
    def test_no_explicit(self):
        self.assertFalse(self.begin(explicit=False))
        self.assertEqual(self.calls,["clear"])
    def test_no_authority(self):
        self.assertFalse(self.begin(authority=False))
    def test_excessive_ttl(self):
        self.assertFalse(self.begin(ttl=2.1))
    def test_one_monitor(self):
        self.assertFalse(self.begin(dataclasses.replace(GOOD,monitors=(A,))))
    def test_three_monitors(self):
        self.assertFalse(self.begin(dataclasses.replace(GOOD,monitors=(A,B,Monitor(3,Rect(1000,0,2000,800),Rect(1000,0,2000,800))))))
    def test_duplicate(self):
        self.assertFalse(self.begin(dataclasses.replace(GOOD,monitors=(A,A))))
    def test_overlap(self):
        self.assertFalse(self.begin(dataclasses.replace(GOOD,monitors=(A,Monitor(2,Rect(-100,0,1100,900),Rect(-100,0,1100,900))))))
    def test_wrong_pid(self):
        self.assertFalse(self.begin(dataclasses.replace(GOOD,recipient=dataclasses.replace(C,pid=8))))
    def test_wrong_handle(self):
        self.assertFalse(self.begin(dataclasses.replace(GOOD,recipient=dataclasses.replace(C,hwnd=13))))
    def test_same_screen(self):
        self.assertFalse(self.begin(dataclasses.replace(GOOD,recipient=dataclasses.replace(C,monitor=1,rect=P.rect))))
    def test_cross_boundary(self):
        self.assertFalse(self.begin(dataclasses.replace(GOOD,recipient=dataclasses.replace(C,rect=Rect(-100,0,100,500)))))
    def test_work_area(self):
        self.assertFalse(self.begin(dataclasses.replace(GOOD,recipient=dataclasses.replace(C,rect=Rect(-1000,0,-10,890)))))
    def test_unplug(self):
        self.assertTrue(self.begin())
        self.assertFalse(self.g.verify(dataclasses.replace(GOOD,monitors=(A,)),authority=True))
        self.assertFalse(self.g.verify(GOOD,authority=True))
        self.assertEqual(self.calls,["clear"])
    def test_dpi_change(self):
        self.assertTrue(self.begin())
        self.assertFalse(self.g.verify(dataclasses.replace(GOOD,recipient=dataclasses.replace(C,dpi=96)),authority=True))
    def test_parent_moved(self):
        self.assertTrue(self.begin())
        self.assertFalse(self.g.verify(dataclasses.replace(GOOD,practitioner=dataclasses.replace(P,rect=Rect(11,10,800,700))),authority=True))
    def test_recipient_moved_inside_target(self):
        self.assertTrue(self.begin())
        self.assertFalse(self.g.verify(dataclasses.replace(GOOD,recipient=dataclasses.replace(C,rect=Rect(-1090,20,-100,700))),authority=True))
    def test_revoke(self):
        self.assertTrue(self.begin())
        self.assertFalse(self.g.publish(lambda:GOOD,authority=False))
        self.assertEqual(self.calls,["clear"])
    def test_expiry(self):
        self.assertTrue(self.begin())
        self.now=12.0
        self.assertFalse(self.g.publish(lambda:GOOD,authority=True))
        self.assertEqual(self.calls,["clear"])
    def test_observation_failure(self):
        self.assertTrue(self.begin())
        def bad(): raise OSError("synthetic")
        self.assertFalse(self.g.publish(bad,authority=True))
        self.assertEqual(self.calls,["clear"])
    def test_change_before_draw(self):
        self.assertTrue(self.begin())
        self.assertFalse(self.g.publish(lambda:dataclasses.replace(GOOD,recipient=dataclasses.replace(C,dpi=96)),authority=True))
        self.assertEqual(self.calls,["clear"])
    def test_change_after_draw(self):
        self.assertTrue(self.begin())
        observations=iter([GOOD,dataclasses.replace(GOOD,recipient=dataclasses.replace(C,dpi=96))])
        self.assertFalse(self.g.publish(lambda:next(observations),authority=True))
        self.assertEqual(self.calls,["SYNTHETIC LAB — NO PATIENT DATA","clear"])
    def test_monitor_order_irrelevant(self):
        self.assertTrue(self.begin())
        self.assertTrue(self.g.publish(lambda:dataclasses.replace(GOOD,monitors=(B,A)),authority=True))

def native_probe(report):
    n = NativeWindows()
    try:
        ms=n.monitors()
        report["monitorCount"]=len(ms)
        # No monitor identities, labels or actual machine coordinates retained.
        a=ms[0].work
        if a.right-a.left<200 or a.bottom-a.top<200:
            raise RuntimeError("NATIVE_WORK_AREA_TOO_SMALL")
        r=Rect(a.left+10,a.top+10,a.left+110,a.top+110)
        p=n.create_hidden(r)
        c=n.create_hidden(Rect(a.left+120,a.top+10,a.left+190,a.top+100))
        initial=n.observe(p,c)
        assert initial.practitioner.pid==initial.recipient.pid==n.pid
        assert initial.practitioner.monitor==initial.recipient.monitor
        assert not n.u.IsWindowVisible(p) and not n.u.IsWindowVisible(c)
        report["ownHiddenWindows"]=True
        try:
            n.state(0)
        except ValueError:
            report["foreignHandleRefused"]=True
        else:
            raise AssertionError("foreign handle accepted")
        calls=[]
        def clear():
            calls.append("clear"); n.clear(c)
        def stage(marker):
            calls.append("stage"); n.stage_hidden_marker(c,marker)
        g=TargetGate(n.pid,p,c,clear,stage)
        assert not g.begin(initial,explicit=True,authority=True)
        assert calls==["clear"]
        report["sameScreenNativeDenied"]=True
        moved=Rect(a.left+20,a.top+120,a.left+120,a.top+190)
        n.move_hidden(c,moved)
        assert n.state(c).rect==moved
        assert not n.u.IsWindowVisible(c)
        report["nativeMoveReadback"]=True
        # Only if the runner already exposes exactly two distinct monitors.
        # No virtual driver installation, no physical screen qualification.
        if len(ms)==2 and not ms[0].bounds.overlaps(ms[1].bounds):
            b=ms[1].work
            if b.right-b.left>=200 and b.bottom-b.top>=200:
                n.move_hidden(c,Rect(b.left+10,b.top+10,b.left+110,b.top+110))
                calls.clear()
                g=TargetGate(n.pid,p,c,clear,stage)
                assert g.begin(n.observe(p,c),explicit=True,authority=True)
                assert g.publish(lambda:n.observe(p,c),authority=True)
                assert not n.u.IsWindowVisible(c)
                n.move_hidden(c,moved)
                assert not g.verify(n.observe(p,c),authority=True)
                assert calls==["stage","clear"]
                report["dualNativeHiddenRoundtrip"]="PASS"
            else:
                report["dualNativeHiddenRoundtrip"]="UNTESTABLE_WORK_AREA"
        else:
            report["dualNativeHiddenRoundtrip"]="UNTESTABLE_TOPOLOGY"
    finally:
        n.destroy_all()
        report["cleanup"]=True

if __name__=="__main__":
    report={"head":os.environ.get("GITHUB_SHA"),"scope":"NATIVE_HIDDEN_WINDOW_LAB",
            "clinicalAuthority":False,"physical":False,"visibleRendering":False}
    out=Path(os.environ.get("RUNNER_TEMP","."))/"d5-alt01-report.json"
    try:
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Policy))
        report["policy"]={"tests":result.testsRun,"failures":len(result.failures),"errors":len(result.errors),"skipped":len(result.skipped)}
        assert result.wasSuccessful() and result.testsRun==23 and not result.skipped
        print("D5_ALT01_POLICY_PASS 23/23",flush=True)
        if sys.platform=="win32":
            native_probe(report)
            print("D5_ALT01_NATIVE_PROBE",json.dumps(report,sort_keys=True),flush=True)
        else:
            raise RuntimeError("Windows runner required")
    finally:
        out.write_text(json.dumps(report,indent=2))
