"""R31 LAB candidate: cooperative quiescence; never wired into live startup.
All writers must participate before a cabinet-wide guarantee can be made.
"""
import math
import threading
import time
from contextlib import contextmanager

def deadline(timeout):
    if isinstance(timeout,bool) or not isinstance(timeout,(int,float)) or not math.isfinite(timeout) or not 0 <= timeout <= 3600:
        raise ValueError("R31_TIMEOUT")
    return time.monotonic()+timeout

class Quiescence:
    def __init__(self):
        self._cv=threading.Condition()
        self._writers={}
        self._capture=False

    @contextmanager
    def writer(self,kind):
        if kind not in ("db","media"):
            raise ValueError("R31_WRITER_KIND")
        tid=threading.get_ident()
        with self._cv:
            # Existing writers can finish nested work, but new writers cannot enter.
            if self._capture and tid not in self._writers:
                raise RuntimeError("R31_WRITER_BLOCKED")
            self._writers[tid]=self._writers.get(tid,0)+1
        try:
            yield
        finally:
            with self._cv:
                self._writers[tid]-=1
                if self._writers[tid]==0:
                    del self._writers[tid]
                self._cv.notify_all()

    def capture(self,callback,*,timeout):
        end=deadline(timeout)
        with self._cv:
            if self._capture or threading.get_ident() in self._writers:
                raise RuntimeError("R31_CAPTURE_BUSY")
            self._capture=True
            self._cv.notify_all()
            try:
                while self._writers:
                    remaining=end-time.monotonic()
                    if remaining<=0:
                        raise TimeoutError("R31_DRAIN_TIMEOUT")
                    self._cv.wait(remaining)
            except BaseException:
                self._capture=False
                self._cv.notify_all()
                raise
        try:
            # Return the real result unchanged, including FAILED/HOLD.
            return callback()
        finally:
            with self._cv:
                self._capture=False
                self._cv.notify_all()

class Scheduler:
    """One timer or one callback at a time. stop cannot kill an executing callback."""
    def __init__(self,callback,*,initial=10,interval=86400):
        if not (math.isfinite(initial) and math.isfinite(interval) and initial>=0 and interval>0):
            raise ValueError("R31_INTERVAL")
        self._callback=callback
        self._initial=initial
        self._interval=interval
        self._cv=threading.Condition()
        self._timer=None
        self._enabled=False
        self._running=None
        self._epoch=0
        self.last_error=None

    def _arm(self,delay,epoch):
        timer=threading.Timer(delay,self._fire,args=(epoch,))
        timer.daemon=True
        self._timer=timer
        try:
            timer.start()
        except BaseException:
            self._timer=None
            self._enabled=False
            raise

    def start(self):
        with self._cv:
            if self._enabled or self._running is not None:
                return False
            self._enabled=True
            self._epoch+=1
            self._arm(self._initial,self._epoch)
            return True

    def _fire(self,epoch):
        with self._cv:
            if not self._enabled or epoch!=self._epoch or self._running is not None:
                return
            self._timer=None
            self._running=threading.get_ident()
        error=None
        try:
            self._callback()
        except Exception as exc:
            error=type(exc).__name__
        finally:
            with self._cv:
                self.last_error=error
                self._running=None
                try:
                    if self._enabled and epoch==self._epoch:
                        self._arm(self._interval,epoch)
                finally:
                    self._cv.notify_all()

    def stop(self,*,timeout):
        end=deadline(timeout)
        with self._cv:
            self._enabled=False
            self._epoch+=1
            if self._timer is not None:
                self._timer.cancel()
                self._timer=None
            if self._running==threading.get_ident():
                return False
            while self._running is not None:
                remaining=end-time.monotonic()
                if remaining<=0:
                    return False
                self._cv.wait(remaining)
            return True
