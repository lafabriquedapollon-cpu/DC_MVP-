"""Real HTTP over ephemeral loopback only. Disposable synthetic fixtures."""
import contextlib
import importlib.util
import pathlib
import socket
import sys
import threading
import time
import httpx
import uvicorn
from fastapi import FastAPI

ROOT=pathlib.Path(__file__).resolve().parents[1]


def load_router():
    spec=importlib.util.spec_from_file_location("b06_http_gateway",
        ROOT/"backend/routers/imaging_acquisition_unassigned_v15.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextlib.contextmanager
def loopback(*,boundary,expected,key,authority,clock=time.time):
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    app.include_router(load_router().make_lab_router(mode="B06_SYNTHETIC_ONLY",
        boundary=boundary,expected=expected,key=key,authority=authority,clock=clock))
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1",0))
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",
            port=sock.getsockname()[1],log_level="error",access_log=False,lifespan="off"))
        thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            deadline=time.monotonic()+10
            while not server.started:
                if not thread.is_alive() or time.monotonic()>deadline:
                    raise RuntimeError("B06_HTTP_START")
                time.sleep(.025)
            with httpx.Client(base_url="http://127.0.0.1:"+str(sock.getsockname()[1]),
                              trust_env=False,timeout=15) as client:
                yield client
        finally:
            server.should_exit=True
            thread.join(15)
            if thread.is_alive():
                raise RuntimeError("B06_HTTP_STOP")
