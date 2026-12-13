"""Hosted Windows only: independently started real backend under the SCM client SID.

Controller retains the read-only startup config outside the writable app DB root.
No HTTP provisioning endpoint, no inherited GitHub credentials, no live access.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import redirect_stdout,redirect_stderr

from scripts.j5_owner_broker import require,user_sid


def hosted():
    return (os.name=="nt" and os.getenv("GITHUB_ACTIONS")=="true"
            and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted")


def process_account(name):
    """Same disposable standard-user contract as the existing R9 account helper."""
    import secrets
    import win32con
    import win32net
    import win32netcon
    import win32security
    require(hosted() and name.startswith("dcb06a"),"PRODUCT_ACCOUNT_SCOPE")
    password="Aa9!"+secrets.token_hex(20)
    win32net.NetUserAdd(None,1,{"name":name,"password":password,"priv":win32netcon.USER_PRIV_USER,
        "flags":win32netcon.UF_SCRIPT|win32netcon.UF_DONT_EXPIRE_PASSWD})
    try:
        token=win32security.LogonUser(name,".",password,win32con.LOGON32_LOGON_INTERACTIVE,
                                      win32con.LOGON32_PROVIDER_DEFAULT)
        return token,password
    except BaseException:
        win32net.NetUserDel(None,name)
        raise


def launch_local_user(credentials,executable,command,env,cwd):
    """CreateProcessWithLogonW: interactive local account, no privilege grant.

    Ephemeral password stays in controller memory; not argv, env or files.
    No LOGON_NETCREDENTIALS_ONLY (that would retain the controller's local SID).
    """
    import ctypes
    from ctypes import wintypes as w
    import win32api
    import win32con
    import pywintypes

    class STARTUPINFO(ctypes.Structure):
        _fields_=[("cb",w.DWORD),("lpReserved",w.LPWSTR),("lpDesktop",w.LPWSTR),("lpTitle",w.LPWSTR),
                  ("dwX",w.DWORD),("dwY",w.DWORD),("dwXSize",w.DWORD),("dwYSize",w.DWORD),
                  ("dwXCountChars",w.DWORD),("dwYCountChars",w.DWORD),("dwFillAttribute",w.DWORD),
                  ("dwFlags",w.DWORD),("wShowWindow",w.WORD),("cbReserved2",w.WORD),
                  ("lpReserved2",ctypes.POINTER(ctypes.c_ubyte)),("hStdInput",w.HANDLE),
                  ("hStdOutput",w.HANDLE),("hStdError",w.HANDLE)]
    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_=[("hProcess",w.HANDLE),("hThread",w.HANDLE),("dwProcessId",w.DWORD),("dwThreadId",w.DWORD)]
    api=ctypes.WinDLL("advapi32",use_last_error=True).CreateProcessWithLogonW
    api.argtypes=[w.LPCWSTR,w.LPCWSTR,w.LPCWSTR,w.DWORD,w.LPCWSTR,w.LPWSTR,w.DWORD,
                  ctypes.c_void_p,w.LPCWSTR,ctypes.POINTER(STARTUPINFO),ctypes.POINTER(PROCESS_INFORMATION)]
    api.restype=w.BOOL
    info=STARTUPINFO()
    info.cb=ctypes.sizeof(info)
    result=PROCESS_INFORMATION()
    name,password=credentials
    pw=ctypes.create_unicode_buffer(password)
    block=ctypes.create_unicode_buffer("\0".join(k+"="+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+"\0\0")
    cmd=ctypes.create_unicode_buffer(command)
    try:
        ok=api(name,".",pw,0,executable,cmd,
               win32con.CREATE_NO_WINDOW|win32con.CREATE_UNICODE_ENVIRONMENT,
               ctypes.cast(block,ctypes.c_void_p),cwd,ctypes.byref(info),ctypes.byref(result))
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        ctypes.memset(ctypes.addressof(pw),0,ctypes.sizeof(pw))
        ctypes.memset(ctypes.addressof(block),0,ctypes.sizeof(block))
    return pywintypes.HANDLE(result.hProcess),pywintypes.HANDLE(result.hThread),result.dwProcessId


class ProcessBackend:
    def __init__(self,runner,lab,token,admin,credentials,*,desktop=False):
        require(hosted() and lab.parent==runner,"PRODUCT_PROCESS_SCOPE")
        self.runner,self.lab,self.token,self.admin=runner,lab,token,admin
        require(type(credentials) is tuple and len(credentials)==2,"PRODUCT_PROCESS_CREDENTIALS")
        self.credentials=credentials
        self.client=user_sid(token)
        require(self.client!=admin,"PRODUCT_PROCESS_SID")
        self.process=None
        self.control=None
        self.verified=False
        self.desktop=desktop
        self.review_capture=None
        self.build_head=os.environ.get("GITHUB_SHA") if desktop else None
        if desktop:
            require(self.build_head==subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                    "PRODUCT_DESKTOP_CONTROLLER_HEAD")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",8008 if desktop else 0))
            self.port=sock.getsockname()[1]
        self.url="http://127.0.0.1:"+str(self.port)

    def __enter__(self):
        from scripts.ci_j5_04c_native_broker import acl
        self.temp=tempfile.TemporaryDirectory(prefix="dc-b06-process-",dir=self.runner)
        self.control=Path(self.temp.name)
        try:
            full,rx=0x1f01ff,0x1200a9
            acl(self.control,[(self.admin,full),("S-1-5-18",full),(self.client,rx)])
            acl(self.lab,[(self.admin,full),("S-1-5-18",full),(self.client,full)])
            # Grant RX only on the disposable checkout and the job's isolated venv.
            workspace=Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
            prefix=Path(sys.prefix).resolve(strict=True)
            require(prefix.is_relative_to(self.runner) and sys.prefix!=sys.base_prefix,"PRODUCT_PROCESS_VENV")
            for path in (workspace,prefix):
                cmd=["icacls",str(path),"/grant","*"+self.client+":(OI)(CI)(RX)"]
                require(subprocess.run(cmd,capture_output=True,timeout=60).returncode==0,"PRODUCT_PROCESS_RX")
            self.workspace=workspace
            self.start(None)
            return self
        except BaseException:
            self.__exit__(*sys.exc_info())
            raise

    def start(self,binding):
        import win32api
        import win32con
        import win32process
        import win32security
        import win32event
        import httpx
        require(self.process is None,"PRODUCT_PROCESS_ALREADY_RUNNING")
        stop=self.control/"stop"
        stop.unlink(missing_ok=True)
        cfg=self.control/"startup.json"
        cfg.write_text(json.dumps({"sid":self.client,"port":self.port,"lab":str(self.lab),
                                   "binding":binding,"desktop":self.desktop,"build_head":self.build_head,"review_capture":self.review_capture}),encoding="utf-8")
        # Pass only runtime settings and the ephemeral rehearsal keys; never CI
        # job tokens, cloud credentials or the independent authority private key.
        names=("SystemRoot","WINDIR","COMSPEC","PATH","PATHEXT","OS","PROCESSOR_ARCHITECTURE",
               "GITHUB_ACTIONS","RUNNER_ENVIRONMENT","RUNNER_TEMP","DC_LAB_ROOT",
               "HOME","USERPROFILE","APPDATA","LOCALAPPDATA","ENVIRONMENT","ALLOWED_ORIGINS",
               "DATABASE_URL","MEDIA_ROOT","SECRET_KEY","CABINET_MASTER_KEY_HEX","SQLCIPHER_KEY_HEX",
               "MOBILE_PAIRING_KEY_HEX","DIGITALCROWN_ISOLATED_RUNTIME","DIGITALCROWN_ISOLATION_DB_FINGERPRINT",
               "TELEMETRY_ENABLED","GOOGLE_CLIENT_ID","GOOGLE_CLIENT_SECRET","SMTP_HOST",
               "PATIENT_COMPANION_RELAY_URL","PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET")
        env={k:os.environ[k] for k in names if k in os.environ}
        env.update(TEMP=str(self.lab),TMP=str(self.lab),PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1")
        command=subprocess.list2cmdline([sys.executable,"-B","-m","scripts.ci_lot06_b06_product_backend",str(cfg)])
        process,thread,pid=launch_local_user(self.credentials,sys.executable,command,env,str(self.workspace))
        print("B06_PRODUCT_LOCAL_LOGON_LAUNCH_PASS",flush=True)
        self.process=process
        thread.Close()
        actual=win32security.OpenProcessToken(process,win32con.TOKEN_QUERY)
        try:
            require(user_sid(actual)==self.client and pid!=os.getpid(),"PRODUCT_PROCESS_IDENTITY")
        finally:actual.Close()
        with httpx.Client(trust_env=False,timeout=2) as probe:
            deadline=time.monotonic()+90
            while time.monotonic()<deadline:
                require(win32event.WaitForSingleObject(process,0)==win32con.WAIT_TIMEOUT,
                        "PRODUCT_PROCESS_EXIT_"+str(win32process.GetExitCodeProcess(process)))
                try:
                    r=probe.get(self.url+"/api/health")
                    if r.status_code==200 and r.json().get("environment")=="e2e_install_rehearsal":
                        self.verified=True
                        print("B06_PRODUCT_REAL_HTTP_PROCESS_SID_PASS",flush=True)
                        return
                except (httpx.HTTPError,ValueError):pass
                time.sleep(.25)
        raise RuntimeError("PRODUCT_PROCESS_HEALTH_TIMEOUT")

    def bind(self,context,key,pipe):
        from cryptography.hazmat.primitives import serialization
        self.stop()
        self.start({"context":context,"public_key":key.public_bytes(
            serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex(),"pipe":pipe})

    def stop(self):
        if self.process is None:return
        import win32con
        import win32event
        import win32process
        process,self.process=self.process,None
        try:
            (self.control/"stop").touch()
            if win32event.WaitForSingleObject(process,20000)!=win32con.WAIT_OBJECT_0:
                win32process.TerminateProcess(process,1)
                win32event.WaitForSingleObject(process,5000)
                raise RuntimeError("PRODUCT_PROCESS_GRACEFUL_STOP_TIMEOUT")
            require(win32process.GetExitCodeProcess(process)==0,"PRODUCT_PROCESS_STOP_RC")
            print("B06_PRODUCT_PROCESS_STOP_PASS",flush=True)
        finally:process.Close()

    def __exit__(self,*exc):
        try:self.stop()
        finally:
            self.credentials=None
            self.temp.cleanup()


def child():
    import win32api
    import win32con
    import win32security
    require(hosted() and len(sys.argv)==2,"PRODUCT_PROCESS_CHILD_SCOPE")
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    cfg=Path(sys.argv[1]).resolve(strict=True)
    require(cfg.parent.parent==runner and cfg.name=="startup.json","PRODUCT_PROCESS_CONFIG")
    config=json.loads(cfg.read_text(encoding="utf-8"))
    require(set(config)=={"sid","port","lab","binding","desktop","build_head","review_capture"} and type(config["desktop"]) is bool,"PRODUCT_PROCESS_SCHEMA")
    lab=Path(config["lab"]).resolve(strict=True)
    require(lab.parent==runner and lab==Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True),
            "PRODUCT_PROCESS_LAB")
    tok=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
    try:require(user_sid(tok)==config["sid"],"PRODUCT_PROCESS_CHILD_SID")
    finally:tok.Close()
    # The controller directory is read-only to this process; test that no
    # writable handle can be obtained (do not truncate or modify anything).
    try:
        fd=os.open(cfg,os.O_WRONLY)
    except PermissionError:pass
    else:
        os.close(fd)
        raise RuntimeError("PRODUCT_PROCESS_CONFIG_WRITABLE")
    with (lab/"product-process.log").open("a",encoding="utf-8") as log, redirect_stdout(log),redirect_stderr(log):
        from backend.main import app
        from backend import database
        from backend.config import settings
        from backend.routers.imaging_acquisition_b06 import development_allowed,R9Binding
        from backend.services import imaging_acquisition_denial_proof_v15 as boundary
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        import uvicorn
        require(development_allowed() and settings.ENVIRONMENT=="e2e_install_rehearsal"
                and database.engine.dialect.driver=="pysqlcipher","PRODUCT_PROCESS_RUNTIME")
        if config["binding"] is not None:
            b=config["binding"]
            require(type(b) is dict and set(b)=={"context","public_key","pipe"},"PRODUCT_PROCESS_BINDING")
            app.state.b06_denial_authority=R9Binding.from_native_rehearsal(
                boundary.Context(**b["context"]),Ed25519PublicKey.from_public_bytes(bytes.fromhex(b["public_key"])),b["pipe"])
        if config["review_capture"] is not None:
            require(config["desktop"] and config["binding"] is not None,"PRODUCT_NATIVE_REVIEW_CONFIG")
            from backend.routers import imaging_acquisition_review_rebuild as review_router
            from backend.services.imaging_acquisition_review_rebuild import NativeSyntheticReviewQueue
            from backend.services.imaging_acquisition_native_client_v15 import SyntheticObservationReader
            os.environ["DC_B06_NATIVE_REVIEW_REHEARSAL"]="1"
            binding=app.state.b06_denial_authority
            app.state.b06_review_queue=NativeSyntheticReviewQueue(lab,binding.expected,
                SyntheticObservationReader(b["pipe"],binding.public_key),config["review_capture"])
            app.state.b06_synthetic_writer=database.engine
            app.include_router(review_router.router,prefix="/api/imaging/acquisition",tags=["B06 synthetic native review"])
        if config["desktop"]:
            # Serve only the exact rehearsal build, on the existing disposable HTTP process.
            # No route injection for business logic and no change to cabinet static resolution.
            from fastapi import HTTPException
            from fastapi.responses import FileResponse
            from fastapi.staticfiles import StaticFiles
            dist=(Path(__file__).resolve().parents[1]/"frontend"/"dist-rehearsal").resolve(strict=True)
            manifest=json.loads((dist/"build-manifest.json").read_text(encoding="utf-8"))
            require(config["port"]==8008 and manifest["mode"]=="rehearsal" and
                    isinstance(config["build_head"],str) and len(config["build_head"])==40 and
                    manifest["commit"]==config["build_head"],
                    "PRODUCT_DESKTOP_BUILD")
            require(not (dist.parent/"dist").exists() and (dist/"index.html").is_file(),"PRODUCT_DESKTOP_STATIC")
            app.mount("/assets",StaticFiles(directory=str(dist/"assets")),name="b06-rehearsal-assets")
            root_files={p.name for p in dist.iterdir() if p.is_file() and not p.is_symlink()}
            @app.get("/{full_path:path}",include_in_schema=False)
            async def rehearsal_spa(full_path: str):
                if full_path.startswith("api/"):
                    raise HTTPException(404,"API unavailable")
                return FileResponse(str(dist/(full_path if full_path in root_files else "index.html")))
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=config["port"],
                                             access_log=False,log_level="warning"))
        def watch():
            while not server.should_exit:
                if (cfg.parent/"stop").is_file():
                    server.should_exit=True
                    return
                time.sleep(.1)
        threading.Thread(target=watch,daemon=True).start()
        try:
            server.run()
            require(server.started,"PRODUCT_PROCESS_NOT_STARTED")
        finally:database.engine.dispose()


if __name__=="__main__":
    child()
