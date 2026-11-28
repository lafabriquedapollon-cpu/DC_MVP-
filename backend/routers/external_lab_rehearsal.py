"""Synthetic CI runtime only. Never imported or mounted by production main.

Mount via explicit isolated launcher, on HTTPS loopback. No clinical records
or generic user privileges returned. No new production migration.
"""
import os
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, HTMLResponse, Response
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy import select
from backend import database, models
from backend.config import settings
from backend.core.runtime_safety import assert_runtime_startup_allowed, REHEARSAL_MIGRATION_ONLY
from backend.routers.auth import get_current_user
from backend.routers.workstation_mode import _find_workstation
from backend.utils.rate_limit import check_rate_limit
from backend.services.pocket_external_lab_authority_candidate import stage_grant, stage_revoke, AuthorityRefused
from backend.services.pocket_external_lab_enrollment_candidate import stage_prepare, stage_recover, stage_complete, stage_revoke_enrollment
from backend.services.pocket_external_lab_session_candidate import stage_session_challenge, stage_issue_session, SessionRefused
from backend.services.pocket_external_lab_projection_candidate import stage_lab_projection, ProjectionRefused
from backend.services.pocket_external_device_candidate import stage_challenge, message
from backend.services.pocket_external_store_candidate import metadata, digest_token

ORIGIN="https://127.0.0.1:8443"
PREFIX="/api/external-lab-rehearsal"
CSP="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'none'"
def assert_lab():
    root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    target=root/"fresh-rehearsal.db"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or settings.ENVIRONMENT!="e2e_install_rehearsal"
        or root.parent!=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        or settings.DATABASE_URL!=f"sqlite:///{target}" or not target.is_file() or target.is_symlink()
        or database.engine.dialect.driver!="pysqlcipher"
        or assert_runtime_startup_allowed(settings)!=REHEARSAL_MIGRATION_ONLY):
        raise RuntimeError("isolated LAB required")

def create_router():
    assert_lab()
    router=APIRouter()
    def transport(request,*,post=True):
        if request.url.scheme!="https" or request.headers.get("host")!="127.0.0.1:8443" or request.client is None or request.client.host!="127.0.0.1":
            raise HTTPException(403,"LAB transport refused")
        if post and request.headers.get("origin")!=ORIGIN:
            raise HTTPException(403,"origin refused")
    def output(data,status=200):
        return JSONResponse(data,status_code=status,headers={"Cache-Control":"no-store","Content-Security-Policy":CSP,"Referrer-Policy":"no-referrer"})
    async def body(request,fields):
        transport(request)
        if request.headers.get("content-type","").split(";")[0]!="application/json":
            raise HTTPException(415,"JSON required")
        raw=bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>4096:raise HTTPException(413,"request too large")
        import json
        try:
            data=json.loads(raw)
        except (ValueError,UnicodeError):
            raise HTTPException(400,"invalid request")
        if type(data) is not dict or set(data)!=set(fields):
            raise HTTPException(400,"invalid request")
        if any(type(data[k]) is not t for k,t in fields.items()):
            raise HTTPException(400,"invalid request")
        return data
    def invoke(db,fn,**args):
        try:
            value=fn(db,**args)
            db.commit()
            return value
        except (AuthorityRefused,SessionRefused,ProjectionRefused,ValueError):
            db.rollback()
            raise HTTPException(403,"operation refused")
        except (IntegrityError,OperationalError):
            db.rollback()
            raise HTTPException(409,"transaction refused")
    def owner(request,db,user):
        transport(request)
        if user.employer_id is not None or user.role not in (models.UserRole.ADMIN,models.UserRole.DENTISTE):
            raise HTTPException(403,"owner required")
        if _find_workstation(request,db,user.id) is None:
            raise HTTPException(423,"workstation required")
        return dict(actor_id=user.id,cabinet_id=user.id)
    def challenge_payload(row):
        return {"nonce":row["nonce"],"message_hex":row["message"].hex()}
    @router.post("/owner/prepare")
    async def prepare(request:Request,db=Depends(database.get_db),user=Depends(get_current_user)):
        ctx=owner(request,db,user)
        check_rate_limit(request,"external-lab-owner-prepare",max_attempts=5)
        args=await body(request,{"lab_id":int,"public_key_hex":str,"verified_fingerprint":str,"password":str,"confirm":bool})
        row=invoke(db,stage_prepare,**ctx,**args)
        return output({**challenge_payload(row),"device_id":row["device_id"],"principal_id":row["principal_id"],"organization_id":row["organization_id"]})
    @router.post("/owner/recover")
    async def recover(request:Request,db=Depends(database.get_db),user=Depends(get_current_user)):
        ctx=owner(request,db,user)
        check_rate_limit(request,"external-lab-owner-recover",max_attempts=5)
        args=await body(request,{"lab_id":int,"public_key_hex":str,"verified_fingerprint":str,"password":str,"confirm":bool})
        row=invoke(db,stage_recover,**ctx,**args)
        return output({**challenge_payload(row),"device_id":row["device_id"],"principal_id":row["principal_id"],"organization_id":row["organization_id"]})
    @router.post("/owner/grant")
    async def grant(request:Request,db=Depends(database.get_db),user=Depends(get_current_user)):
        ctx=owner(request,db,user)
        check_rate_limit(request,"external-lab-owner-grant",max_attempts=5)
        args=await body(request,{"principal_id":str,"order_id":int,"password":str,"confirm":bool})
        invoke(db,stage_grant,**ctx,**args)
        return output({"ok":True})
    @router.post("/owner/revoke")
    async def revoke(request:Request,db=Depends(database.get_db),user=Depends(get_current_user)):
        ctx=owner(request,db,user)
        check_rate_limit(request,"external-lab-owner-revoke",max_attempts=5)
        args=await body(request,{"lab_id":int,"password":str,"confirm":bool})
        invoke(db,stage_revoke_enrollment,**ctx,**args)
        return output({"ok":True})
    @router.post("/enrollment/complete")
    async def complete(request:Request,db=Depends(database.get_db)):
        transport(request);check_rate_limit(request,"external-lab-complete",max_attempts=20)
        args=await body(request,{"nonce":str,"signature_hex":str})
        return output(invoke(db,stage_complete,**args))
    @router.post("/session/challenge")
    async def session_challenge(request:Request,db=Depends(database.get_db)):
        transport(request);check_rate_limit(request,"external-lab-session-challenge",max_attempts=30)
        args=await body(request,{"device_id":str,"cabinet_id":int})
        return output(challenge_payload(invoke(db,stage_session_challenge,**args)))
    @router.post("/session/issue")
    async def session_issue(request:Request,db=Depends(database.get_db)):
        transport(request);check_rate_limit(request,"external-lab-session-issue",max_attempts=30)
        args=await body(request,{"nonce":str,"signature_hex":str})
        return output(invoke(db,stage_issue_session,**args))
    @router.post("/read/challenge")
    async def read_challenge(request:Request,db=Depends(database.get_db)):
        transport(request);check_rate_limit(request,"external-lab-read-challenge",max_attempts=30)
        args=await body(request,{"raw_token":str,"device_id":str,"cabinet_id":int,"resource_id":int})
        nonce=invoke(db,stage_challenge,action="assigned-order.read",**args)
        if nonce is None:raise HTTPException(403,"operation refused")
        msg=message(session_digest=digest_token(args["raw_token"]),device_id=args["device_id"],action="assigned-order.read",cabinet_id=args["cabinet_id"],resource_id=args["resource_id"],nonce=nonce)
        return output({"nonce":nonce,"message_hex":msg.hex()})
    @router.post("/read/complete")
    async def read_complete(request:Request,db=Depends(database.get_db)):
        transport(request);check_rate_limit(request,"external-lab-read-complete",max_attempts=30)
        args=await body(request,{"raw_token":str,"device_id":str,"cabinet_id":int,"resource_id":int,"nonce":str,"signature_hex":str})
        return output(invoke(db,stage_lab_projection,**args))
    @router.get("/owner/availability")
    async def owner_availability(request:Request,db=Depends(database.get_db),user=Depends(get_current_user)):
        transport(request,post=False)
        if user.employer_id is not None or user.role not in (models.UserRole.ADMIN,models.UserRole.DENTISTE) or _find_workstation(request,db,user.id) is None:
            raise HTTPException(403,"owner workstation required")
        return output({"available":True,"mode":"synthetic-rehearsal"})
    @router.get("/desktop")
    async def desktop(request:Request,db=Depends(database.get_db),user=Depends(get_current_user)):
        transport(request,post=False)
        if user.employer_id is not None or user.role not in (models.UserRole.ADMIN,models.UserRole.DENTISTE) or _find_workstation(request,db,user.id) is None:
            raise HTTPException(403,"owner workstation required")
        return HTMLResponse("""<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Digital Crown Desktop — Accès laboratoire LAB</title><link rel="stylesheet" href="/api/external-lab-rehearsal/desktop.css"></head><body><main><header><p class="eyebrow">DIGITAL CROWN · DESKTOP · LAB SYNTHÉTIQUE</p><h1>Accès des laboratoires</h1><p>Le cabinet conserve l'autorité. Aucune donnée clinique n'est transmise.</p></header><div class="layout"><section aria-labelledby="device-title"><h2 id="device-title">1. Vérifier et inviter</h2><label>Laboratoire (identifiant)<input id="owner-lab" inputmode="numeric"></label><label>Clé publique du laboratoire<input id="owner-public" autocomplete="off"></label><label>Empreinte SHA-256 vérifiée indépendamment<input id="owner-fingerprint" autocomplete="off"></label><p>Comparer l'empreinte par un canal de confiance avant de confirmer.</p><button type="button" data-owner-action="prepare">Préparer l'invitation</button><button type="button" data-owner-action="recover">Récupérer après révocation</button><label>Invitation à transmettre au laboratoire<textarea id="handoff" readonly rows="4"></textarea></label></section><section aria-labelledby="authority-title"><h2 id="authority-title">2. Gérer les droits</h2><label>Identité laboratoire<input id="owner-principal" autocomplete="off"></label><label>Commande à attribuer<input id="owner-order" inputmode="numeric"></label><button type="button" data-owner-action="grant">Attribuer la commande</button><h3>Révocation</h3><p>Révoquer l'identité invalide ses sessions et ses droits. Une récupération exige une nouvelle clé et de nouvelles attributions.</p><button type="button" class="danger" data-owner-action="revoke">Révoquer le laboratoire</button></section></div><section aria-labelledby="confirm-title"><h2 id="confirm-title">Confirmation propriétaire</h2><label>Action à confirmer<select id="owner-action"><option value="">Choisir une action</option><option value="prepare">Préparer l’invitation</option><option value="recover">Récupérer après révocation</option><option value="grant">Attribuer une commande</option><option value="revoke">Révoquer le laboratoire</option></select></label><label>Mot de passe actuel<input id="owner-password" type="password" autocomplete="current-password"></label><label class="check"><input id="owner-confirm" type="checkbox">Je confirme cette action et la cible vérifiée.</label><p id="owner-state" role="status">Prêt · confirmation requise</p><button type="button" id="owner-clear">Effacer la confirmation</button></section></main><script type="module" src="/api/external-lab-rehearsal/desktop.mjs"></script></body></html>""",
          headers={"Content-Security-Policy":CSP,"Cache-Control":"no-store","Referrer-Policy":"no-referrer"})
    @router.get("/desktop.mjs")
    async def desktop_js(request:Request):
        transport(request,post=False)
        path=Path(__file__).resolve().parents[2]/"frontend/src/features/mobile/security/externalLabDesktopRehearsal.mjs"
        return Response(path.read_text(),media_type="text/javascript",headers={"Cache-Control":"no-store","Content-Security-Policy":CSP})
    @router.get("/desktop.css")
    async def desktop_css(request:Request):
        transport(request,post=False)
        return Response("body{margin:0;background:#f4f6f8;color:#172b3c;font:16px system-ui}main{max-width:1100px;margin:auto;padding:32px}header{margin-bottom:24px}h1{font-size:2rem;margin:8px 0}.eyebrow{font-size:.75rem;font-weight:700;letter-spacing:.08em;color:#365b70}.layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px}section{background:white;padding:24px;border:1px solid #d2dce2;border-radius:14px;margin:0 0 20px}h2{font-size:1.2rem}label{display:block;margin:12px 0}input:not([type=checkbox]),textarea,select{display:block;width:100%;box-sizing:border-box;padding:11px;border:1px solid #61798b;border-radius:7px;font:inherit}.check{display:flex;align-items:center;gap:10px}.check input{width:20px;height:20px}button{padding:12px 16px;margin:4px 4px 4px 0;border:0;border-radius:8px;background:#174c68;color:white;font:inherit;min-height:44px}button.danger{background:#982b33}button:disabled{opacity:.6}button:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible{outline:3px solid #b95300;outline-offset:2px}p{overflow-wrap:anywhere}textarea{resize:vertical}@media(max-width:760px){main{padding:16px}.layout{grid-template-columns:1fr}section{padding:16px}}",media_type="text/css",headers={"Cache-Control":"no-store","Content-Security-Policy":CSP})
    @router.get("/shell")
    async def shell(request:Request):
        transport(request,post=False)
        return HTMLResponse("""<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Crown Pocket — Laboratoire LAB</title><link rel="stylesheet" href="/api/external-lab-rehearsal/pocket.css"></head><body><main><header><p>Crown Pocket · LAB synthétique</p><h1>Accès laboratoire</h1><p>Uniquement les commandes attribuées par le cabinet.</p></header><section aria-labelledby="binding-title"><h2 id="binding-title">Appareil et liaison approuvée</h2><label>Identifiant local de clé<input data-binding id="key-id" autocomplete="off"></label><button type="button" data-action id="create-key">Créer une clé</button><p>Empreinte SHA-256 : <output id="key-fingerprint" aria-live="polite"></output></p><label>Clé publique vérifiée<input data-binding id="public-key" autocomplete="off"></label><details id="technical-binding"><summary>Identifiants techniques de liaison</summary><label>Appareil<input data-binding id="device-id" autocomplete="off"></label><label>Identité laboratoire<input data-binding id="principal-id" autocomplete="off"></label></details><label>Cabinet<input data-binding id="cabinet-id" inputmode="numeric"></label><label>Laboratoire<input data-binding id="lab-id" inputmode="numeric"></label><label>Invitation reçue du propriétaire vérifié<textarea id="received-invitation" rows="3" autocomplete="off"></textarea></label><button type="button" data-action id="preview-invitation">Vérifier l’invitation</button><p id="invitation-preview" role="status"></p><label class="check"><input type="checkbox" id="confirm-invitation">Je confirme le cabinet, le laboratoire et la clé vérifiés.</label><button type="button" data-action id="accept-invitation">Accepter l’invitation</button><button type="button" data-action id="connect">Ouvrir une session</button></section><section aria-labelledby="read-title"><h2 id="read-title">Commande attribuée</h2><label>Numéro de commande<input id="order-id" inputmode="numeric"></label><button type="button" data-action id="read-order">Consulter</button><p id="result" aria-live="polite"></p></section><section><h2>Sécurité</h2><p id="state" role="status">Verrouillé</p><button type="button" id="lock">Verrouiller</button><button type="button" data-action id="forget-key">Supprimer la clé locale</button></section></main><script type="module" src="/api/external-lab-rehearsal/pocket.mjs"></script></body></html>""",
            headers={"Content-Security-Policy":CSP,"Cache-Control":"no-store","Referrer-Policy":"no-referrer"})
    @router.get("/pocket.mjs")
    async def pocket(request:Request):
        transport(request,post=False)
        path=Path(__file__).resolve().parents[2]/"frontend/src/features/mobile/security/externalLabPocketRehearsal.mjs"
        return Response(path.read_text(),media_type="text/javascript",headers={"Cache-Control":"no-store","Content-Security-Policy":CSP})
    @router.get("/pocket.css")
    async def pocket_css(request:Request):
        transport(request,post=False)
        return Response("body{margin:0;background:#f4f6f8;color:#172b3c;font:16px system-ui}main{max-width:38rem;margin:auto;padding:20px}section{background:white;padding:18px;border:1px solid #d2dce2;border-radius:12px;margin:16px 0}h1{font-size:1.7rem}h2{font-size:1.15rem}label{display:block;margin:12px 0}input:not([type=checkbox]),textarea{display:block;width:100%;box-sizing:border-box;padding:12px;border:1px solid #61798b;border-radius:7px;font:inherit}button{padding:12px 16px;margin:4px 4px 4px 0;border:0;border-radius:8px;background:#174c68;color:white;font:inherit;min-height:44px}button:disabled{opacity:.6}button:focus-visible,input:focus-visible,textarea:focus-visible{outline:3px solid #b95300;outline-offset:2px}p{overflow-wrap:anywhere}.check{display:flex;gap:10px;align-items:center}.check input{width:20px;height:20px}textarea{resize:vertical}",media_type="text/css",headers={"Cache-Control":"no-store","Content-Security-Policy":CSP})
    @router.get("/client.mjs")
    async def client(request:Request):
        transport(request,post=False)
        path=Path(__file__).resolve().parents[2]/"frontend/src/features/mobile/security/externalLabDeviceKeyCandidate.mjs"
        return Response(path.read_text(),media_type="text/javascript",headers={"Cache-Control":"no-store","Content-Security-Policy":CSP})
    return router
