"""Candidate local platform-only ASGI app. Not imported by R12 main/run.py.
Trusted launcher must provide authenticated installation context and encrypted store.
"""
import html
import secrets
from urllib.parse import parse_qs, urlsplit
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from platform_owner_google_candidate import Refused
from platform_first_start_controller_candidate import (
    begin, complete, status, logout, _config, CALLBACK_PATH, record_cabinet_intent, read_pending_owner_evidence
)
BASE="/platform-first-start"
SESSION_COOKIE="dc_platform_first_start"
STATE_COOKIE="dc_platform_oauth_state"
CSRF_COOKIE="dc_platform_csrf"

class RealController:
    def __init__(self,cfg,open_db,installation_reference,client_secret=None):
        self.cfg=cfg
        self.open_db=open_db
        self.client_secret=client_secret
        self.installation_reference=installation_reference
    def begin(self):
        with self.open_db() as db:return begin(db,self.cfg)
    def complete(self,state,code):
        with self.open_db() as db:
            return complete(db,self.cfg,state=state,code=code,client_secret=self.client_secret)
    def status(self,token):
        with self.open_db() as db:return status(db,self.cfg,token)
    def logout(self,token):
        with self.open_db() as db:return logout(db,self.cfg,token)

    def request_cabinet(self,token):
        with self.open_db() as db:
            record_cabinet_intent(db,self.cfg,token,installation_reference=self.installation_reference,
                                  consent_version="pending-cabinet-v1")
        from backend.core.oidc_fresh_clinical_bootstrap import provision_pending_cabinet
        return provision_pending_cabinet(token)
    def pending_review(self,token):
        with self.open_db() as db:
            evidence=read_pending_owner_evidence(db,self.cfg,token,installation_reference=self.installation_reference)
            return evidence.get("scope")=="PLATFORM_PENDING_REVIEW_ONLY"

def production_app(cfg,open_db,installation_reference,client_secret=None):
    """Only called by independently admitted launcher; no HTTP config or test injection."""
    return _app(cfg,RealController(cfg,open_db,installation_reference,client_secret))

def _app(cfg,controller):
    _config(cfg)
    u=urlsplit(cfg.redirect_uri)
    origin=f"{u.scheme}://{u.netloc}"
    secure=u.scheme=="https"
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    def cookie(response,name,value,path=BASE,max_age=900,samesite="strict"):
        response.set_cookie(name,value,path=path,max_age=max_age,httponly=True,
                            secure=secure,samesite=samesite)
    def clear(response,name,path=BASE,samesite="strict"):
        response.delete_cookie(name,path=path,httponly=True,secure=secure,samesite=samesite)
    @app.middleware("http")
    async def local_only(req,call_next):
        if (req.client is None or req.client.host!="127.0.0.1" or
            req.headers.get("host")!=u.netloc or req.url.scheme!=u.scheme or
            any(k in req.headers for k in ("forwarded","x-forwarded-for","x-forwarded-host","x-forwarded-proto"))):
            return Response(status_code=403)
        r=await call_next(req)
        r.headers["Cache-Control"]="no-store"
        r.headers["Referrer-Policy"]=("same-origin" if req.method=="GET" and req.url.path==BASE+"/" and r.status_code==200 else "no-referrer")
        r.headers["X-Content-Type-Options"]="nosniff"
        r.headers["Content-Security-Policy"]="default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        return r
    async def post_ok(req):
        if req.headers.get("origin")!=origin:return False
        if req.headers.get("content-type","").split(";")[0]!="application/x-www-form-urlencoded":return False
        try:
            if int(req.headers.get("content-length","0"))>1024:return False
            raw=bytearray()
            async for chunk in req.stream():
                if len(raw)+len(chunk)>1024:return False
                raw.extend(chunk)
            got=parse_qs(raw.decode("ascii"),strict_parsing=True).get("csrf",[])
            expected=req.cookies.get(CSRF_COOKIE,"")
            return len(got)==1 and bool(expected) and secrets.compare_digest(expected,got[0])
        except (ValueError,UnicodeError):return False
    @app.get(BASE+"/")
    async def page(req:Request):
        token=req.cookies.get(SESSION_COOKIE,"")
        linked=False
        try:linked=controller.status(token).get("owner_linked") is True
        except Refused:pass
        csrf=secrets.token_urlsafe(24)
        target=BASE+("/logout" if linked else "/begin")
        action="Se déconnecter" if linked else "Vérifier mon compte Google"
        message="Propriétaire plateforme vérifié" if linked else "Installation vierge – propriétaire"
        pending_html=""
        if linked:
            pending=False
            try:pending=controller.pending_review(token)
            except Refused:pass
            if pending:
                pending_html=("<p>Demande de cabinet en attente. Aucun accès clinique ni licence active.</p>"
                    "<form method='post' action='"+BASE+"/request-cabinet'>"
                    "<input type='hidden' name='csrf' value='"+html.escape(csrf,quote=True)+"'>"
                    "<button>Afficher la référence du cabinet</button></form>")
            else:
                pending_html=("<p>Créer une demande de cabinet personnel. Aucune activation clinique automatique.</p>"
                    "<form method='post' action='"+BASE+"/request-cabinet'>"
                    "<input type='hidden' name='csrf' value='"+html.escape(csrf,quote=True)+"'>"
                    "<button>Créer mon cabinet (demande)</button></form>")
        response=HTMLResponse("<!doctype html><html lang='fr'><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>Digital Crown – configuration locale</title>"
            "<style>body{font:18px system-ui;background:#f4f6f8;color:#17354b;margin:12vh auto;max-width:520px;padding:24px}"
            "main{background:white;border-radius:18px;padding:28px}button{padding:12px;border-radius:10px;background:#17354b;color:white;border:0}</style>"
            "<main><h1>Digital Crown</h1><h2>"+html.escape(message)+"</h2>"
            "<p>Espace plateforme uniquement. Aucune donnée clinique.</p><form method='post' action='"+target+"'>"
            "<input type='hidden' name='csrf' value='"+html.escape(csrf,quote=True)+"'>"
            "<button>"+action+"</button></form>"+pending_html+"</main></html>")
        cookie(response,CSRF_COOKIE,csrf,max_age=300)
        return response
    @app.post(BASE+"/begin")
    async def start(req:Request):
        if not await post_ok(req):return Response(status_code=403)
        try:
            target=controller.begin()
            parsed=urlsplit(target)
            if parsed.scheme!="https" or parsed.netloc!="accounts.google.com" or parsed.path!="/o/oauth2/v2/auth":
                raise Refused("UNEXPECTED_AUTHORIZE_ORIGIN")
            state=parse_qs(parsed.query)["state"][0]
        except (Refused,KeyError,ValueError):return Response(status_code=403)
        response=HTMLResponse("<!doctype html><html lang='fr'><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>Digital Crown – vérification Google</title>"
            "<style>body{font:18px system-ui;background:#f4f6f8;color:#17354b;margin:12vh auto;max-width:520px;padding:24px}"
            "main{background:white;border-radius:18px;padding:28px}a{display:inline-block;padding:12px;border-radius:10px;background:#17354b;color:white}</style>"
            "<main><h1>Digital Crown</h1><h2>Continuer avec Google</h2>"
            "<p>Vérifiez votre compte propriétaire sur la page officielle Google.</p>"
            "<a href='"+html.escape(target,quote=True)+"' rel='noreferrer' referrerpolicy='no-referrer'>Continuer avec Google</a></main></html>")
        cookie(response,STATE_COOKIE,state,path=CALLBACK_PATH,max_age=300,samesite="lax")
        return response
    @app.get(CALLBACK_PATH)
    async def callback(req:Request):
        states=req.query_params.getlist("state")
        codes=req.query_params.getlist("code")
        state=states[0] if len(states)==1 else ""
        expected=req.cookies.get(STATE_COOKIE,"")
        code=codes[0] if len(codes)==1 else ""
        response=Response(status_code=403)
        if (state and expected and not req.query_params.get("error") and
                secrets.compare_digest(state,expected) and code):
            try:
                token=controller.complete(state,code)
                response=HTMLResponse("<!doctype html><html lang='fr'><meta charset='utf-8'>"
                    "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                    "<title>Digital Crown – compte vérifié</title>"
                    "<h1>Digital Crown</h1><p>Compte propriétaire vérifié.</p>"
                    "<a href='"+BASE+"/' rel='noreferrer' referrerpolicy='no-referrer'>Ouvrir Digital Crown</a></html>")
                cookie(response,SESSION_COOKIE,token,max_age=900)
            except Refused:pass
        clear(response,STATE_COOKIE,path=CALLBACK_PATH,samesite="lax")
        return response
    @app.get(BASE+"/status")
    async def state(req:Request):
        try:return JSONResponse(controller.status(req.cookies.get(SESSION_COOKIE,"")))
        except Refused:return Response(status_code=401)
    @app.post(BASE+"/request-cabinet")
    async def request_cabinet(req:Request):
        if not await post_ok(req):return Response(status_code=403)
        try:
            pending=controller.request_cabinet(req.cookies.get(SESSION_COOKIE,""))
            if pending.get("state")!="pending_review" or pending.get("clinical_access") is not False:
                raise Refused("PENDING_REVIEW_REQUIRED")
            import re
            clinic_id=pending.get("cabinet_public_id")
            if type(clinic_id) is not str or re.fullmatch(r"[a-f0-9]{16}",clinic_id) is None:
                raise Refused("CABINET_REF_REQUIRED")
        except (Refused,RuntimeError,OSError,ValueError):return Response(status_code=403)
        return HTMLResponse("<!doctype html><html lang='fr'><meta charset='utf-8'>"
            "<title>Digital Crown – cabinet en attente</title><h1>Cabinet en attente</h1>"
            "<p>Référence du cabinet : "+html.escape(clinic_id)+"</p>"
            "<p>Aucune licence ni autorisation clinique active.</p><a href='"+BASE+"/'>Retour</a></html>")
    @app.post(BASE+"/logout")
    async def exit_session(req:Request):
        if not await post_ok(req):return Response(status_code=403)
        try:controller.logout(req.cookies.get(SESSION_COOKIE,""))
        except Refused:return Response(status_code=401)
        response=RedirectResponse(BASE+"/",status_code=303)
        clear(response,SESSION_COOKIE)
        return response
    return app

def serve_pending_admitted(cfg,open_db,installation_reference,client_secret=None):
    """Actual local ASGI listener candidate; trusted launcher invokes after admission.
    Not an executable entrypoint, and no debug/access logs or proxy headers.
    """
    import uvicorn
    uri=urlsplit(cfg.redirect_uri)
    if uri.scheme!="http":
        raise Refused("HTTPS_CONFIGURATION_MUST_USE_REVIEWED_LOCAL_TLS_LAUNCHER")
    uvicorn.run(production_app(cfg,open_db,installation_reference,client_secret),host="127.0.0.1",
                port=uri.port,access_log=False,proxy_headers=False,log_level="warning")
