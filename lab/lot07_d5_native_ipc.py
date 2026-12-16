"""ALT02 isolated process transport LAB. Never accepts clinical content.
Only inherited standard pipes; no listener, DB, credential, or product integration."""
import hashlib
import json
import os
import queue
import secrets
import sys
import threading
import time
from lot07_d5_native_target import Rect, Monitor, WindowState, Observation, TargetGate, NativeWindows, PractitionerAnchor

MAX = 16384
LEASE = 2.0
CONTEXT = hashlib.sha256(b"ALT02 synthetic context only").hexdigest()
MARKER = "SYNTHETIC LAB — NO PATIENT DATA"

def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("DUPLICATE_KEY")
        result[k] = v
    return result

def decode(line):
    if not line:
        raise EOFError("EOF")
    if len(line) > MAX or not line.endswith(b"\n"):
        raise ValueError("FRAME_SIZE_OR_TRUNCATED")
    def bad_constant(_):
        raise ValueError("INVALID_CONSTANT")
    value = json.loads(line.decode("ascii"), object_pairs_hook=unique,
                       parse_constant=bad_constant)
    if type(value) is not dict:
        raise ValueError("FRAME_TYPE")
    return value

def send(stream, value):
    wire = json.dumps(value, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("ascii") + b"\n"
    if len(wire) > MAX:
        raise ValueError("FRAME_SIZE")
    stream.write(wire)
    stream.flush()

class Inbox:
    def __init__(self, stream):
        self.q = queue.Queue(maxsize=8)
        self.failed = threading.Event()
        # A daemon blocked on BufferedReader.readline can retain its lock
        # during interpreter shutdown. Read raw pipe bytes instead, bounding
        # the pending frame and queue; never share buffered reads on this FD.
        fd = stream.fileno()
        if sys.platform == "win32":
            import msvcrt
            msvcrt.setmode(fd, os.O_BINARY)
        def enqueue(line):
            try:
                self.q.put_nowait(line)
                return True
            except queue.Full:
                self.failed.set()
                return False
        def read():
            pending = bytearray()
            try:
                while True:
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        enqueue(bytes(pending))
                        return
                    for byte in chunk:
                        pending.append(byte)
                        if len(pending)>MAX:
                            enqueue(bytes(pending))
                            return
                        if byte == 10:
                            if not enqueue(bytes(pending)):
                                return
                            pending.clear()
            except Exception:
                self.failed.set()
        threading.Thread(target=read, daemon=True).start()

    def get(self, timeout):
        if self.failed.is_set():
            raise ValueError("INBOX_FAILED")
        line = self.q.get(timeout=timeout)
        if self.failed.is_set():
            raise ValueError("INBOX_FAILED")
        return decode(line)

def valid_frame(value, nonce, seq):
    if (set(value) != {"v","nonce","seq","context","op"} or
            type(value["v"]) is not int or value["v"] != 1 or
            type(value["seq"]) is not int or value["seq"] != seq or
            type(value["nonce"]) is not str or value["nonce"] != nonce or
            value["context"] != CONTEXT or
            value["op"] not in ("arm","ping","revoke","loss","stall")):
        raise ValueError("FRAME_CONTRACT")
    return value["op"]

class Surface:
    """Real hidden native windows; dual display observations are LAB fixtures only."""
    def __init__(self, mode):
        self.mode = mode
        self.n = NativeWindows()
        self.cleared = False
        self.staged = False
        self.loss = False
        try:
            a = self.n.monitors()[0].work
            if a.right-a.left < 200 or a.bottom-a.top < 200:
                raise RuntimeError("WORK_AREA")
            self.parent = self.n.create_hidden(Rect(a.left+10,a.top+10,a.left+100,a.top+100))
            self.child = self.n.create_hidden(Rect(a.left+110,a.top+10,a.left+190,a.top+100))
            self.real = self.n.observe(self.parent,self.child)
            if self.real.practitioner.monitor != self.real.recipient.monitor:
                raise RuntimeError("LAB_SAME_SCREEN_EXPECTED")
        except Exception:
            self.n.destroy_all()
            raise

    def observe(self):
        current = self.n.observe(self.parent,self.child)
        if current != self.real:
            raise RuntimeError("REAL_NATIVE_CHANGE")
        if self.mode == "native":
            return current
        # Explicitly artificial topology, bound to actual own-process HWNDs.
        # No native dual-screen PASS can be inferred from these coordinates.
        a = Monitor(1,Rect(0,0,1000,800),Rect(0,0,1000,760))
        b = Monitor(2,Rect(-1200,0,0,900),Rect(-1200,0,0,860))
        p = WindowState(self.parent,self.n.pid,1,Rect(10,10,800,700),96)
        c = WindowState(self.child,self.n.pid,2,Rect(-1100,20,-100,700),
                        96 if self.loss else 144)
        return Observation((a,b),p,c)

    def stage(self, marker):
        self.n.stage_hidden_marker(self.child,marker)
        self.staged = True

    def clear(self):
        if self.mode == "clearfail":
            raise RuntimeError("INJECTED_CLEAR_FAILURE")
        self.n.clear(self.child)
        self.cleared = True

    def destroy(self):
        self.n.destroy_all()

def bound_child(*, logical_fixture=False):
    """R3: private inherited pipe, real external practitioner HWND, hidden recipient.
    The caller is the trusted synthetic supervisor; no browser-provided HWND or
    clinical payload is accepted. Positive rendering stays out of scope."""
    n=NativeWindows()
    out=sys.stdout.buffer
    inbox=Inbox(sys.stdin.buffer)
    nonce=secrets.token_hex(32)
    anchor=gate=recipient=None
    reason="ERROR"; staged=False; cleanup=False; failure=False
    marker_readback=False; clear_readback=False
    mode="bound-logical-fixture" if logical_fixture else "bound"
    def text_is(hwnd, expected):
        buf=n.ct.create_unicode_buffer(128)
        n.u.GetWindowTextW(hwnd,buf,len(buf))
        return buf.value==expected and not n.u.IsWindowVisible(hwnd)
    if logical_fixture:
        n._sig(n.u,"GetWindowTextW",[n.wt.HWND,n.wt.LPWSTR,n.ct.c_int],n.ct.c_int)
    try:
        send(out,{"event":"hello","pid":os.getpid(),"nonce":nonce,"mode":mode})
        frame=inbox.get(10)
        if (set(frame)!={"v","nonce","seq","op","hwnd","pid"} or
            type(frame["v"]) is not int or frame["v"]!=2 or
            type(frame["seq"]) is not int or frame["seq"]!=1 or
            frame["nonce"]!=nonce or frame["op"]!="arm"):
            reason="INVALID_FRAME"
        else:
            try:
                anchor=PractitionerAnchor(n,frame["hwnd"],frame["pid"])
                p=anchor.state()
                ms=n.monitors()
                other=[m for m in ms if m.handle!=p.monitor]
                selected=other[0] if len(ms)==2 and len(other)==1 else next(m for m in ms if m.handle==p.monitor)
                a=selected.work
                recipient=n.create_hidden(Rect(a.left+10,a.top+10,a.left+100,a.top+100))
                def real_observe():
                    return Observation(n.monitors(),anchor.state(),n.state(recipient))
                if logical_fixture:
                    # Explicitly artificial topology only. No production caller,
                    # no visible rendering, no native dual authority or fallback.
                    baseline=real_observe()
                    if len(baseline.monitors)!=1 or baseline.practitioner.monitor!=baseline.recipient.monitor:
                        raise RuntimeError("LOGICAL_FIXTURE_REQUIRES_MONO_NATIVE")
                    if not text_is(recipient,""):raise RuntimeError("FIXTURE_NOT_EMPTY_HIDDEN")
                    fm=(Monitor(1,Rect(0,0,1000,800),Rect(0,0,1000,760)),
                        Monitor(2,Rect(-1200,0,0,900),Rect(-1200,0,0,860)))
                    def observe():
                        # The actual authenticated browser and child HWNDs must
                        # remain stable. Only the monitor geometry is artificial.
                        live=real_observe()
                        if live!=baseline or n.u.IsWindowVisible(recipient):
                            raise RuntimeError("FIXTURE_REAL_NATIVE_CHANGE")
                        return Observation(fm,WindowState(live.practitioner.hwnd,live.practitioner.pid,1,Rect(10,10,800,700),96),
                            WindowState(live.recipient.hwnd,live.recipient.pid,2,Rect(-1100,20,-100,700),144))
                else:observe=real_observe
                def stage(marker):
                    nonlocal staged,marker_readback
                    n.stage_hidden_marker(recipient,marker)
                    staged=True
                    if logical_fixture:
                        marker_readback=text_is(recipient,MARKER)
                        if not marker_readback:raise RuntimeError("FIXTURE_MARKER_READBACK")
                def clear():
                    nonlocal clear_readback
                    n.clear(recipient)
                    if logical_fixture:
                        clear_readback=text_is(recipient,"")
                        if not clear_readback:raise RuntimeError("FIXTURE_CLEAR_READBACK")
                gate=TargetGate(n.pid,anchor.hwnd,recipient,clear,stage,practitioner_pid=anchor.pid)
                if not gate.begin(observe(),explicit=True,authority=True):
                    reason="TARGET_DENIED"
                elif not gate.publish(observe,authority=True):
                    reason="PUBLISH_DENIED"
                else:
                    send(out,{"event":"armed","seq":1})
                    while gate.verify(observe(),authority=True):
                        try: msg=inbox.get(.025)
                        except queue.Empty:continue
                        except EOFError:
                            reason="EOF";break
                        if logical_fixture and msg=={"v":2,"nonce":nonce,"seq":2,"op":"move-hidden"}:
                            # Actual hidden HWND movement on the single native
                            # screen, not a forged topology or visible frame.
                            old=n.state(recipient).rect
                            n.move_hidden(recipient,Rect(old.left+1,old.top,old.right+1,old.bottom))
                            try:observe()
                            except RuntimeError:gate.close();reason="REAL_NATIVE_CHANGE"
                            else:raise RuntimeError("FIXTURE_MOVE_NOT_DETECTED")
                        else:reason="REVOKED" if msg=={"v":2,"nonce":nonce,"seq":2,"op":"revoke"} else "INVALID_FRAME"
                        break
                    else:reason="TARGET_OR_LEASE_LOST"
            except (ValueError,RuntimeError,StopIteration,OSError):
                reason="ANCHOR_OR_TARGET_DENIED"
    except (EOFError,queue.Empty,ValueError):
        reason="NO_VALID_ARM"
    except Exception:
        failure=True
        reason="SUPERVISOR_ERROR"
    finally:
        try:
            if gate:gate.close()
        finally:
            if anchor:anchor.close()
            n.destroy_all()
            cleanup=True
        terminal={"event":"terminal","reason":reason,"staged":staged,"cleanup":cleanup,"failure":failure}
        if logical_fixture:terminal.update(logicalFixture=True,markerReadback=marker_readback,clearReadback=clear_readback)
        send(out,terminal)
    return int(failure)

def child(mode):
    if sys.platform != "win32":
        raise RuntimeError("WINDOWS_ONLY")
    if mode=="bound":return bound_child()
    if mode=="bound-logical-fixture":return bound_child(logical_fixture=True)
    surface = Surface(mode)
    nonce = secrets.token_hex(32)
    out = sys.stdout.buffer
    inbox = Inbox(sys.stdin.buffer)
    gate = TargetGate(os.getpid(),surface.parent,surface.child,
                      surface.clear,surface.stage)
    reason = "ERROR"
    cleanup = False
    failure = False
    try:
        send(out,{"event":"hello","pid":os.getpid(),"nonce":nonce,"mode":mode})
        start = time.monotonic()
        seq = 1
        armed = False
        while True:
            # Poll the actual own-window state plus fixture topology every 25ms.
            # This is not a visible UI message loop or a physical display test.
            if armed and not gate.verify(surface.observe(),authority=True):
                reason = "TARGET_OR_LEASE_LOST"
                break
            if not armed and time.monotonic()-start >= LEASE:
                reason = "ARM_TIMEOUT"
                break
            try:
                frame = inbox.get(.025)
            except queue.Empty:
                continue
            except EOFError:
                reason = "EOF"
                break
            except Exception:
                reason = "INVALID_FRAME"
                break
            try:
                op = valid_frame(frame,nonce,seq)
            except Exception:
                reason = "INVALID_FRAME"
                break
            seq += 1
            if not armed:
                if op != "arm":
                    reason = "INVALID_STATE"
                    break
                if not gate.begin(surface.observe(),explicit=True,authority=True,ttl=LEASE):
                    reason = "TARGET_DENIED"
                    break
                if not gate.publish(surface.observe,authority=True):
                    reason = "PUBLISH_DENIED"
                    break
                armed = True
                send(out,{"event":"armed","seq":seq-1})
            elif op == "ping":
                # Acknowledgement never extends the fixed local lease.
                send(out,{"event":"ack","seq":seq-1})
            elif op == "revoke":
                reason = "REVOKED"
                break
            elif op == "loss":
                surface.loss = True
            elif op == "stall" and mode == "stall":
                # Deliberate LAB fault, hidden window only. Parent must kill.
                time.sleep(30)
            else:
                reason = "INVALID_STATE"
                break
    except Exception:
        failure = True
        reason = "SUPERVISOR_ERROR"
    finally:
        try:
            gate.close()
        except Exception:
            failure = True
            reason = "CLEAR_ERROR"
        try:
            surface.destroy()
            cleanup = True
        except Exception:
            failure = True
            reason = "DESTROY_ERROR"
        send(out,{"event":"terminal","reason":reason,"staged":surface.staged,
                  "cleared":surface.cleared,"cleanup":cleanup,"failure":failure})
    return 1 if failure else 0

if __name__ == "__main__":
    if len(sys.argv)!=3 or sys.argv[1]!="--child" or sys.argv[2] not in (
            "fixture","native","stall","clearfail","bound","bound-logical-fixture"):
        raise SystemExit("LAB_ONLY")
    raise SystemExit(child(sys.argv[2]))
