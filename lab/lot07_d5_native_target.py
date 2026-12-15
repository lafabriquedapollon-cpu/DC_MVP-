"""ALT-01 laboratory only. No clinical callers, network, DB or browser bridge.
Native geometry is evaluated in a per-monitor-aware Windows process.
Fixture tests are not display hardware or OS compositor certification.
"""
from dataclasses import dataclass
import time

@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    def valid(self):
        return self.right > self.left and self.bottom > self.top

    def contains(self, other):
        return (self.valid() and other.valid() and self.left <= other.left
                and self.top <= other.top and self.right >= other.right
                and self.bottom >= other.bottom)

    def overlaps(self, other):
        return (max(self.left, other.left) < min(self.right, other.right)
                and max(self.top, other.top) < min(self.bottom, other.bottom))

@dataclass(frozen=True)
class Monitor:
    handle: int
    bounds: Rect
    work: Rect

@dataclass(frozen=True)
class WindowState:
    hwnd: int
    pid: int
    monitor: int
    rect: Rect
    dpi: int

@dataclass(frozen=True)
class Observation:
    monitors: tuple
    practitioner: WindowState
    recipient: WindowState

class TargetGate:
    """One-use, fail-closed guard. Authority here is a LAB boolean only.
    A trusted native caller would supply fresh bound observations and authority.
    Never persist handles, coordinates or payload. Never auto-reopen."""
    def __init__(self, owner_pid, practitioner_hwnd, recipient_hwnd,
                 clear, show, clock=time.monotonic, *, practitioner_pid=None):
        self.pid = owner_pid
        self.practitioner_pid = owner_pid if practitioner_pid is None else practitioner_pid
        self.parent = practitioner_hwnd
        self.child = recipient_hwnd
        self.clear = clear
        self.show = show
        self.clock = clock
        self.state = "NEW"
        self.binding = None
        self.deadline = None

    def close(self):
        if self.state == "CLOSED":
            return
        self.state = "CLOSED"
        self.binding = None
        self.deadline = None
        self.clear()

    def _binding(self, obs):
        ms = obs.monitors
        if len(ms) != 2 or len({m.handle for m in ms}) != 2:
            raise ValueError("DISPLAY_COUNT")
        if any(not m.handle or not m.bounds.contains(m.work) for m in ms):
            raise ValueError("DISPLAY_RECT")
        if ms[0].bounds.overlaps(ms[1].bounds):
            raise ValueError("DISPLAY_OVERLAP")
        p, c = obs.practitioner, obs.recipient
        if (not self.parent or not self.child or self.parent == self.child
                or p.hwnd != self.parent or c.hwnd != self.child
                or p.pid != self.practitioner_pid or c.pid != self.pid
                or p.monitor == c.monitor or min(p.dpi, c.dpi) <= 0):
            raise ValueError("WINDOW_IDENTITY")
        monitors = {m.handle: m for m in ms}
        if p.monitor not in monitors or c.monitor not in monitors:
            raise ValueError("WINDOW_MONITOR")
        if (not monitors[p.monitor].bounds.contains(p.rect)
                or not monitors[c.monitor].work.contains(c.rect)):
            raise ValueError("WINDOW_CONTAINMENT")
        return (tuple(sorted(ms, key=lambda m: m.handle)), p, c)

    def begin(self, obs, *, explicit, authority, ttl=2.0):
        if self.state != "NEW":
            return False
        try:
            if explicit is not True or authority is not True or not 0 < ttl <= 2.0:
                raise ValueError("NO_LAB_AUTHORITY")
            self.binding = self._binding(obs)
            self.deadline = self.clock() + ttl
            self.state = "ARMED"
            return True
        except Exception:
            self.close()
            return False

    def verify(self, obs, *, authority):
        if self.state not in ("ARMED", "VISIBLE"):
            return False
        try:
            if (authority is not True or self.clock() >= self.deadline
                    or self._binding(obs) != self.binding):
                raise ValueError("TARGET_LOST")
            return True
        except Exception:
            self.close()
            return False

    def publish(self, observe, *, authority):
        # The only content in this prototype is a constant synthetic marker.
        # Observe before AND after native drawing. This does not guarantee zero
        # frames during an OS move or between observations.
        if self.state != "ARMED":
            return False
        try:
            if not self.verify(observe(), authority=authority):
                return False
            self.show("SYNTHETIC LAB — NO PATIENT DATA")
            if not self.verify(observe(), authority=authority):
                return False
            self.state = "VISIBLE"
            return True
        except Exception:
            self.close()
            return False


class NativeWindows:
    """Own hidden Win32 STATIC windows only, no arbitrary external HWND access."""
    def __init__(self):
        import ctypes as ct
        from ctypes import wintypes as wt
        import os
        self.ct, self.wt, self.pid = ct, wt, os.getpid()
        self.u = ct.WinDLL("user32", use_last_error=True)
        self.k = ct.WinDLL("kernel32", use_last_error=True)
        self.handles = set()
        self._sig(self.u, "SetProcessDpiAwarenessContext", [ct.c_void_p], wt.BOOL)
        self._sig(self.u, "GetThreadDpiAwarenessContext", [], ct.c_void_p)
        self._sig(self.u, "AreDpiAwarenessContextsEqual",
                  [ct.c_void_p, ct.c_void_p], wt.BOOL)
        pmv2 = ct.c_void_p(-4)
        self.u.SetProcessDpiAwarenessContext(pmv2)
        if not self.u.AreDpiAwarenessContextsEqual(
                self.u.GetThreadDpiAwarenessContext(), pmv2):
            raise RuntimeError("PER_MONITOR_V2_UNAVAILABLE")
        self._sig(self.k, "GetModuleHandleW", [wt.LPCWSTR], wt.HMODULE)
        self._sig(self.u, "CreateWindowExW",
                  [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                   ct.c_int, ct.c_int, ct.c_int, ct.c_int,
                   wt.HWND, wt.HMENU, wt.HINSTANCE, ct.c_void_p], wt.HWND)
        self._sig(self.u, "DestroyWindow", [wt.HWND], wt.BOOL)
        self._sig(self.u, "GetWindowRect", [wt.HWND, ct.POINTER(wt.RECT)], wt.BOOL)
        self._sig(self.u, "GetWindowThreadProcessId",
                  [wt.HWND, ct.POINTER(wt.DWORD)], wt.DWORD)
        self._sig(self.u, "MonitorFromWindow", [wt.HWND, wt.DWORD], wt.HMONITOR)
        self._sig(self.u, "GetDpiForWindow", [wt.HWND], wt.UINT)
        self._sig(self.u, "IsWindowVisible", [wt.HWND], wt.BOOL)
        self._sig(self.u, "SetWindowPos",
                  [wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int,
                   wt.UINT], wt.BOOL)
        self._sig(self.u, "SetWindowTextW", [wt.HWND, wt.LPCWSTR], wt.BOOL)
        self._sig(self.u, "ShowWindow", [wt.HWND, ct.c_int], wt.BOOL)
        class Info(ct.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT),
                        ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]
        self.Info = Info
        self.callback = ct.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC,
                                       ct.POINTER(wt.RECT), wt.LPARAM)
        self._sig(self.u, "EnumDisplayMonitors",
                  [wt.HDC, ct.POINTER(wt.RECT), self.callback, wt.LPARAM], wt.BOOL)
        self._sig(self.u, "GetMonitorInfoW",
                  [wt.HMONITOR, ct.POINTER(Info)], wt.BOOL)

    @staticmethod
    def _sig(dll, name, args, result):
        f = getattr(dll, name)
        f.argtypes, f.restype = args, result

    @staticmethod
    def _rect(r):
        return Rect(r.left, r.top, r.right, r.bottom)

    def monitors(self):
        found = []
        failed = []
        @self.callback
        def collect(hmon, _dc, _rect, _param):
            info = self.Info()
            info.cbSize = self.ct.sizeof(info)
            if not self.u.GetMonitorInfoW(hmon, self.ct.byref(info)):
                failed.append(True)
                return False
            found.append(Monitor(int(hmon), self._rect(info.rcMonitor),
                                 self._rect(info.rcWork)))
            return True
        if not self.u.EnumDisplayMonitors(None, None, collect, 0) or failed or not found:
            raise RuntimeError("NATIVE_MONITOR_ENUM_FAILED")
        return tuple(sorted(found, key=lambda m: m.handle))

    def create_hidden(self, rect):
        if not rect.valid():
            raise ValueError("INVALID_WINDOW_RECT")
        # WS_POPUP, deliberately without WS_VISIBLE. No activation or payload.
        hwnd = self.u.CreateWindowExW(
            0, "STATIC", "", 0x80000000, rect.left, rect.top,
            rect.right-rect.left, rect.bottom-rect.top, None, None,
            self.k.GetModuleHandleW(None), None)
        if not hwnd:
            raise self.ct.WinError(self.ct.get_last_error())
        self.handles.add(int(hwnd))
        return int(hwnd)

    def state(self, hwnd):
        if hwnd not in self.handles:
            raise ValueError("NOT_OWNED")
        return self._read_state(hwnd, self.pid)

    def _read_state(self, hwnd, expected_pid):
        pid = self.wt.DWORD()
        rect = self.wt.RECT()
        if (not self.u.GetWindowThreadProcessId(hwnd, self.ct.byref(pid))
                or pid.value != expected_pid
                or not self.u.GetWindowRect(hwnd, self.ct.byref(rect))):
            raise RuntimeError("NATIVE_WINDOW_LOST")
        monitor = self.u.MonitorFromWindow(hwnd, 0)  # no nearest-monitor fallback
        dpi = self.u.GetDpiForWindow(hwnd)
        if not monitor or not dpi:
            raise RuntimeError("NATIVE_TARGET_UNAVAILABLE")
        return WindowState(hwnd, pid.value, int(monitor), self._rect(rect), dpi)

    def observe(self, parent, child):
        return Observation(self.monitors(), self.state(parent), self.state(child))

    def move_hidden(self, hwnd, rect):
        self.state(hwnd)
        if self.u.IsWindowVisible(hwnd) or not rect.valid():
            raise ValueError("MOVE_NOT_HIDDEN")
        if not self.u.SetWindowPos(hwnd, None, rect.left, rect.top,
                rect.right-rect.left, rect.bottom-rect.top, 0x0014):
            raise self.ct.WinError(self.ct.get_last_error())

    def clear(self, hwnd):
        if hwnd in self.handles:
            self.u.ShowWindow(hwnd, 0)
            self.u.SetWindowTextW(hwnd, "")

    def stage_hidden_marker(self, hwnd, marker):
        # The actual native CI surface remains hidden. No physical display use.
        self.state(hwnd)
        if self.u.IsWindowVisible(hwnd):
            raise RuntimeError("NATIVE_LAB_SURFACE_VISIBLE")
        if marker != "SYNTHETIC LAB — NO PATIENT DATA":
            raise ValueError("NON_LAB_MARKER")
        if not self.u.SetWindowTextW(hwnd, marker):
            raise RuntimeError("NATIVE_MARKER_FAILED")

    def destroy_all(self):
        failures = []
        for hwnd in tuple(self.handles):
            self.clear(hwnd)
            if not self.u.DestroyWindow(hwnd):
                failures.append(hwnd)
            self.handles.discard(hwnd)
        if failures:
            raise RuntimeError("NATIVE_WINDOW_CLEANUP_FAILED")

class PractitionerAnchor:
    """Read-only, lifetime-pinned external HWND. Never mutates browser windows.
    The supervisor must independently establish browser ownership; this class
    checks the actual OS process/window identity and same Windows session."""
    def __init__(self, native, hwnd, pid):
        if type(hwnd) is not int or type(pid) is not int or min(hwnd,pid)<=0:
            raise ValueError("PRACTITIONER_ID")
        self.n,self.hwnd,self.pid=native,hwnd,pid
        n=native; ct,wt=n.ct,n.wt
        n._sig(n.k,"OpenProcess",[wt.DWORD,wt.BOOL,wt.DWORD],wt.HANDLE)
        n._sig(n.k,"CloseHandle",[wt.HANDLE],wt.BOOL)
        n._sig(n.k,"WaitForSingleObject",[wt.HANDLE,wt.DWORD],wt.DWORD)
        n._sig(n.k,"ProcessIdToSessionId",[wt.DWORD,ct.POINTER(wt.DWORD)],wt.BOOL)
        n._sig(n.u,"GetAncestor",[wt.HWND,wt.UINT],wt.HWND)
        self.handle=n.k.OpenProcess(0x00101000,False,pid) # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not self.handle:raise RuntimeError("PRACTITIONER_PROCESS_UNAVAILABLE")
        try:
            a,b=wt.DWORD(),wt.DWORD()
            if not n.k.ProcessIdToSessionId(pid,ct.byref(a)) or not n.k.ProcessIdToSessionId(n.pid,ct.byref(b)) or a.value!=b.value:
                raise RuntimeError("PRACTITIONER_SESSION_MISMATCH")
            self.state()
        except BaseException:
            self.close()
            raise

    def state(self):
        n=self.n
        if (not self.handle or n.k.WaitForSingleObject(self.handle,0)!=258 or
                not n.u.IsWindowVisible(self.hwnd) or
                n.u.GetAncestor(self.hwnd,2)!=self.hwnd):
            raise RuntimeError("PRACTITIONER_WINDOW_LOST")
        return n._read_state(self.hwnd,self.pid)

    def close(self):
        if self.handle:
            self.n.k.CloseHandle(self.handle)
            self.handle=None
