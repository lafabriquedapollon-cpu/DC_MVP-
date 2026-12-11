"""Native cross-process lock / service negative tests; no clinical DB or Apply."""
import os
import multiprocessing as mp
import queue
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

def worker(mode, root, rid, entered, release, results):
    from backend.core.paths import AppPaths
    from backend.services.guided_restore import GuidedRestoreService as S
    with patch.object(AppPaths,"get_user_data_dir",return_value=Path(root)):
        assert S.runtime_apply_supported() is False
        try:
            if mode=="holder":
                with S._interprocess_mutation_lock():
                    entered.set()
                    deadline=time.monotonic()+60
                    while not Path(release).exists():
                        assert time.monotonic()<deadline, 'holder release timeout'
                        time.sleep(0.05)
            elif mode=="timeout":
                S._mutation_timeout=0.3
                entered.set()
                S.cancel(rid,owner_employer_id=10)
            elif mode=="cancel":
                entered.set()
                S.cancel(rid,owner_employer_id=10)
            elif mode=="prepare":
                entered.set()
                S.prepare(rid,owner_employer_id=10)
            else:
                raise AssertionError("unknown mode")
            results.put((mode,os.getpid(),"ok"))
        except Exception as exc:
            results.put((mode,os.getpid(),type(exc).__name__))

def main():
    assert os.environ.get("GITHUB_ACTIONS")=="true"
    assert os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal"
    from filelock import FileLock, UnixFileLock, WindowsFileLock
    assert FileLock is (WindowsFileLock if os.name=="nt" else UnixFileLock)
    from backend.core.paths import AppPaths
    from backend.services.guided_restore import GuidedRestoreService as S
    ctx=mp.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="dc-j6-mp-",dir=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)) as tmp:
        root=Path(tmp)
        with patch.object(AppPaths,"get_user_data_dir",return_value=root):
            assert S.runtime_apply_supported() is False
            sentinel=root/"sentinel"
            sentinel.write_bytes(b"synthetic")
            rid="d"*32
            S._write_job(dict(restore_id=rid,owner_employer_id=10,status="preflight_ready",compatible=True))
            directory=S.job_dir(rid)
            original=(directory/"job.json").read_bytes()
            lockpath=root/"guided-restore.mutation.lock"
            assert not lockpath.exists()
            results=ctx.Queue()
            # A killed waiter can poison multiprocessing.Event's internal condition.
            # Use a per-run filesystem signal instead; no IPC waiters to wake on cleanup.
            release=root/'holder-release.signal'
            processes=[]
            def start(mode):
                entered=ctx.Event()
                p=ctx.Process(target=worker,args=(mode,tmp,rid,entered,str(release),results))
                p.start()
                processes.append(p)
                assert entered.wait(60), "child did not start"
                return p
            def result(p,mode,want):
                record=results.get(timeout=60)
                assert record==(mode,p.pid,want), record
                p.join(15)
                assert p.exitcode==0
            try:
                holder=start("holder")
                assert lockpath.is_file() and lockpath.parent==root
                t=start("timeout")
                result(t,"timeout","RuntimeError")
                assert (directory/"job.json").read_bytes()==original
                print("J6_MP_NATIVE_TIMEOUT_UNCHANGED_PASS",flush=True)
                # Both mutation paths must wait for the exact same OS lock.
                c=start("cancel")
                try:
                    results.get(timeout=2)
                    raise AssertionError("cancel bypassed lock")
                except queue.Empty:
                    pass
                assert (directory/"job.json").read_bytes()==original
                release.write_bytes(b'release')
                # Queue order after release is nondeterministic.
                expected={holder.pid:("holder","ok"),c.pid:("cancel","ok")}
                for _ in range(2):
                    mode,pid,state=results.get(timeout=60)
                    assert expected.pop(pid)==(mode,state)
                for p in (holder,c):
                    p.join(15)
                    assert p.exitcode==0
                assert not directory.exists()
                print("J6_MP_NATIVE_CANCEL_SERIALIZED_PASS",flush=True)
                release.unlink()
                holder=start("holder")
                p=start("prepare")
                try:
                    results.get(timeout=2)
                    raise AssertionError("prepare bypassed lock")
                except queue.Empty:
                    pass
                # Simulate abrupt owner exit; kernel must release lock.
                holder.terminate()
                holder.join(15)
                assert not holder.is_alive() and holder.exitcode!=0
                result(p,"prepare","FileNotFoundError")
                assert not directory.exists()
                print("J6_MP_NATIVE_CRASH_RELEASE_NO_RESURRECTION_PASS",flush=True)
                assert sentinel.read_bytes()==b"synthetic"
                assert S.runtime_apply_supported() is False
                print("J6_MP_NATIVE_SCOPE_HOLD_PASS",flush=True)
            finally:
                release.write_bytes(b'release')
                for p in processes:
                    p.join(5)
                    if p.is_alive():
                        p.terminate()
                        p.join(10)
                results.close()
                results.join_thread()
    print('J6_MP_NATIVE_CLEAN_EXIT_PASS',flush=True)
if __name__=="__main__":
    main()
