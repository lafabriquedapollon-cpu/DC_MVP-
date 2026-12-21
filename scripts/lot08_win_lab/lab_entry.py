"""Windows-hosted non-clinical frozen entrypoint, no public/release installer."""
import os
from pathlib import Path
import re
import sys

from lab_scope import current_scope, need, ordinary

def no_egress(event, args):
    if event in {"socket.connect","socket.bind","socket.sendto"}:
        # Any attempted socket endpoint must be IPv4/IPv6 loopback.
        address = args[1]
        if not isinstance(address,tuple) or address[0] not in {"127.0.0.1","::1"}:
            raise PermissionError("LAB_EGRESS_REFUSED")
    elif event in {"socket.getaddrinfo","socket.gethostbyname","socket.gethostbyname_ex"}:
        if args[0] not in {"127.0.0.1","::1","localhost",None}:
            raise PermissionError("LAB_DNS_REFUSED")
    elif event in {"subprocess.Popen","os.system","os.startfile","os.spawn","os.exec"}:
        raise PermissionError("LAB_PROCESS_REFUSED")

def main():
    s=current_scope() # the first step; no import of product on refusal
    need(__debug__,"LAB_ASSERTIONS_MUST_BE_ACTIVE")
    current=Path.cwd().resolve(strict=True)
    need(current==s.profile,"LAB_WORKING_DIR_REFUSED")
    keys={k:os.getenv(k,"") for k in ("DC_LAB_SESSION_SECRET","DC_LAB_CIPHER_SEED","DC_LAB_FIXTURE_SECRET")}
    need(all(re.fullmatch(r"[a-f0-9]{64}",k) for k in keys.values()),"LAB_SYNTHETIC_SECRETS_REQUIRED")
    pe=Path(sys.executable)
    native=pe.parent/"native"
    need(ordinary(native) and native==native.resolve(),"LAB_NATIVE_PAYLOAD_REQUIRED")
    os.environ.clear()
    os.environ.update(s.env)
    os.environ.update(SECRET_KEY=keys["DC_LAB_SESSION_SECRET"],SQLCIPHER_KEY_HEX=keys["DC_LAB_CIPHER_SEED"])
    # Negative checks are in-process and do not send any packets.
    sys.addaudithook(no_egress)
    import socket
    with socket.socket() as probe:
        try: probe.connect(("192.0.2.1",9))
        except PermissionError as exc: need(str(exc)=="LAB_EGRESS_REFUSED","UNEXPECTED_EGRESS_RESULT")
        else: raise RuntimeError("LAB_EGRESS_GUARD_NOT_ACTIVE")
    from ci_r02_relocated_native_probe import verify, verify_single_ffi
    verify(native)
    bin_dir=native/"bin"
    os.environ["WEASYPRINT_DLL_DIRECTORIES"]=str(bin_dir)
    os.environ["MAGIC"]=str(native/"share"/"misc"/"magic.mgc")
    os.environ["PATH"]=str(bin_dir)+os.pathsep+os.environ["PATH"]
    with os.add_dll_directory(str(bin_dir)):
        verify_single_ffi(True)
        import sqlcipher3
        with sqlcipher3.connect(":memory:") as cipher:
            need(bool(cipher.execute("PRAGMA cipher_version").fetchone()),"LAB_SQLCIPHER_REQUIRED")
        if s.mode=="on" and s.stage!="prepare":
            with (s.profile/"iam-synthetic.sqlite").open("rb") as iam:
                header=iam.read(16)
            need(len(header)==16 and header!=b"SQLite format 3\x00","LAB_PLAINTEXT_IAM_REFUSED")
        from backend.core.runtime_safety import database_target_fingerprint
        os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(os.environ["DATABASE_URL"])
        from lab_cases import case_off, case_on, case_restart, prepare
        if s.mode=="off":
            case_off(s.profile)
        elif s.stage=="prepare":
            prepare(s.profile,keys["DC_LAB_FIXTURE_SECRET"])
            print("LAB_FUE_FIXTURE_READY",flush=True)
        elif s.stage=="check":
            case_on(s.profile,keys["DC_LAB_FIXTURE_SECRET"])
            print("LAB_FUE_ON_PASS",flush=True)
        else:
            case_restart(s.profile)

if __name__=="__main__":
    main()
