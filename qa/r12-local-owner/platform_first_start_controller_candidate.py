"""Private first-start controller candidate; no public endpoint, role or clinical JWT.
Requires independently admitted installation and encrypted local DB from caller.
Uses prior platform_owner_google_candidate verifier; no embedded credentials.
"""
from dataclasses import dataclass
import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode, urlsplit
from platform_owner_google_candidate import (
    SCHEMA as OWNER_SCHEMA, OwnerIdentity, Refused, require, digest, verify_google_owner,
)
AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
CALLBACK_PATH = "/platform-first-start/google/callback"
SESSION_SCOPE = "PLATFORM_FIRST_START_STATUS_ONLY"
ATTEMPT_TTL = 300
SESSION_TTL = 900
MIGRATION = (OWNER_SCHEMA[0],
    """CREATE TABLE dc_local_owner_attempt (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        installation_id TEXT NOT NULL,
        state_digest TEXT NOT NULL,
        nonce_digest TEXT NOT NULL,
        expires_at INTEGER NOT NULL,
        pkce_verifier TEXT NOT NULL
    )""",
    """CREATE TABLE dc_local_owner_session (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        installation_id TEXT NOT NULL,
        issuer TEXT NOT NULL,
        subject TEXT NOT NULL,
        token_digest TEXT NOT NULL,
        expires_at INTEGER NOT NULL
    )""",
    """CREATE TABLE dc_local_cabinet_intent (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        installation_id TEXT NOT NULL,
        issuer TEXT NOT NULL,
        subject TEXT NOT NULL,
        installation_reference TEXT NOT NULL,
        consent_version TEXT NOT NULL,
        consent_at INTEGER NOT NULL,
        state TEXT NOT NULL DEFAULT 'pending_review' CHECK(state IN ('pending_review','withdrawn'))
    )""",
)

@dataclass(frozen=True)
class Config:
    installation_id: str
    audience: str
    expected_email: str
    redirect_uri: str

def _config(cfg):
    require(type(cfg) is Config and bool(cfg.installation_id) and bool(cfg.audience) and
            cfg.expected_email.endswith("@gmail.com"), "PROTECTED_CONFIG_REQUIRED")
    uri = urlsplit(cfg.redirect_uri)
    require(uri.scheme in ("http","https") and uri.hostname=="127.0.0.1" and
            uri.username is None and uri.password is None and uri.port is not None and
            uri.path==CALLBACK_PATH and not uri.query and not uri.fragment, "LOOPBACK_CALLBACK_REQUIRED")

def _encrypted(db):
    result=db.execute("PRAGMA cipher_version").fetchone()
    require(result and result[0],"ENCRYPTED_STORE_REQUIRED")

def _challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()

def _begin(db,cfg,now):
    _config(cfg)
    state=secrets.token_urlsafe(32)
    nonce=secrets.token_urlsafe(32)
    verifier=secrets.token_urlsafe(48)
    require(not db.in_transaction,"TRANSACTION_REQUIRED")
    db.execute("BEGIN IMMEDIATE")
    try:
        row=db.execute("SELECT expires_at FROM dc_local_owner_attempt WHERE singleton=1").fetchone()
        require(row is None or row[0]<=now,"PENDING_ATTEMPT_EXISTS")
        db.execute("DELETE FROM dc_local_owner_attempt WHERE singleton=1")
        db.execute("INSERT INTO dc_local_owner_attempt VALUES(1,?,?,?,?,?)",
                   (cfg.installation_id,digest(state),digest(nonce),now+ATTEMPT_TTL,verifier))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return AUTHORIZE+"?"+urlencode({"client_id":cfg.audience,"redirect_uri":cfg.redirect_uri,
        "response_type":"code","scope":"openid email","state":state,"nonce":nonce,
        "code_challenge":_challenge(verifier),"code_challenge_method":"S256",
        "prompt":"select_account"})

def begin(db,cfg):
    """Only callable from independently admitted local first-start UI; no HTTP route."""
    _encrypted(db)
    return _begin(db,cfg,int(time.time()))

def _read_attempt(db,cfg,state,now):
    row=db.execute("SELECT installation_id,state_digest,nonce_digest,expires_at,pkce_verifier "
                   "FROM dc_local_owner_attempt WHERE singleton=1").fetchone()
    require(row is not None and row[0]==cfg.installation_id and row[3]>now and
            secrets.compare_digest(row[1],digest(state)),"ATTEMPT_REFUSED")
    return tuple(row)

def _complete_verified(db,cfg,state,attempt,identity,now):
    # Caller has verified actual Google ID token; internal method, no HTTP exposure.
    require(type(identity) is OwnerIdentity and identity.email==cfg.expected_email,"IDENTITY")
    token=secrets.token_urlsafe(32)
    require(not db.in_transaction,"TRANSACTION_REQUIRED")
    db.execute("BEGIN IMMEDIATE")
    try:
        require(_read_attempt(db,cfg,state,now)==attempt,"ATTEMPT_CHANGED")
        owner=db.execute("SELECT installation_id,issuer,subject,verified_email FROM dc_local_owner_identity "
                         "WHERE singleton=1").fetchone()
        expected=(cfg.installation_id,identity.issuer,identity.subject,identity.email)
        if owner is None:
            db.execute("INSERT INTO dc_local_owner_identity VALUES(1,?,?,?,?)",expected)
        else:
            require(tuple(owner)==expected,"OWNER_BINDING_REFUSED")
        db.execute("DELETE FROM dc_local_owner_session WHERE singleton=1")
        db.execute("INSERT INTO dc_local_owner_session VALUES(1,?,?,?,?,?)",
                   (cfg.installation_id,identity.issuer,identity.subject,digest(token),now+SESSION_TTL))
        require(db.execute("DELETE FROM dc_local_owner_attempt WHERE singleton=1").rowcount==1,
                "ATTEMPT_CONSUME_FAILED")
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return token

def complete(db,cfg,*,state,code,client_secret=None):
    """Candidate OAuth callback internals; caller must bind to exact local listener.
    Optional client_secret is protected app configuration, never a request field.
    """
    import httpx
    _encrypted(db)
    _config(cfg)
    attempt=_read_attempt(db,cfg,state,int(time.time()))
    require(type(code) is str and 1<=len(code)<=4096,"CODE_SCHEMA")
    form={"code":code,"client_id":cfg.audience,"redirect_uri":cfg.redirect_uri,
          "code_verifier":attempt[4],"grant_type":"authorization_code"}
    if client_secret is not None:
        form["client_secret"]=client_secret
    try:
        with httpx.Client(timeout=10,follow_redirects=False,trust_env=False) as client:
            response=client.post(TOKEN,data=form)
        require(response.status_code==200,"TOKEN_EXCHANGE")
        value=response.json().get("id_token")
        require(type(value) is str and 1<=len(value)<=16384,"ID_TOKEN_MISSING")
    except Exception:
        raise Refused("GOOGLE_EXCHANGE_REFUSED") from None
    identity=verify_google_owner(value,audience=cfg.audience,expected_email=cfg.expected_email,
                                 nonce_digest=attempt[2],now=int(time.time()))
    return _complete_verified(db,cfg,state,attempt,identity,int(time.time()))

def _status(db,cfg,token,now):
    row=db.execute("SELECT s.installation_id,s.issuer,s.subject,s.token_digest,s.expires_at,"
                   "o.installation_id,o.issuer,o.subject FROM dc_local_owner_session s "
                   "JOIN dc_local_owner_identity o ON o.singleton=s.singleton WHERE s.singleton=1").fetchone()
    require(row and row[0]==cfg.installation_id and tuple(row[:3])==tuple(row[5:8]) and
            row[4]>now and secrets.compare_digest(row[3],digest(token)),"PLATFORM_SESSION_REFUSED")
    return {"scope":SESSION_SCOPE,"owner_linked":True}

def status(db,cfg,token):
    """Status-only, never returns a User object or permits clinical operations."""
    _encrypted(db)
    _config(cfg)
    return _status(db,cfg,token,int(time.time()))

def _logout(db,cfg,token,now):
    require(not db.in_transaction,"TRANSACTION_REQUIRED")
    db.execute("BEGIN IMMEDIATE")
    try:
        _status(db,cfg,token,now)
        require(db.execute("DELETE FROM dc_local_owner_session WHERE singleton=1").rowcount==1,
                "SESSION_REVOKE_FAILED")
        db.commit()
    except BaseException:
        db.rollback()
        raise

def logout(db,cfg,token):
    _encrypted(db)
    _config(cfg)
    _logout(db,cfg,token,int(time.time()))

def record_cabinet_intent(db,cfg,token,*,installation_reference,consent_version):
    """Internal pending journal only; no public route, User, cabinet, licence or token.
    Caller must be the already admitted first-start controller with validated form consent.
    The reference records the external admission context; it is not authority by itself.
    """
    _encrypted(db)
    _config(cfg)
    require(type(installation_reference) is str and len(installation_reference)==64 and
            all(c in "0123456789abcdef" for c in installation_reference),"INSTALL_REFERENCE_REQUIRED")
    require(type(consent_version) is str and 0<len(consent_version)<=64,"CONSENT_VERSION_REQUIRED")
    require(not db.in_transaction,"TRANSACTION_REQUIRED")
    now=int(time.time())
    db.execute("BEGIN IMMEDIATE")
    try:
        _status(db,cfg,token,now)
        identity=db.execute("SELECT installation_id,issuer,subject FROM dc_local_owner_identity WHERE singleton=1").fetchone()
        require(identity is not None and identity[0]==cfg.installation_id,"PLATFORM_IDENTITY_REQUIRED")
        desired=tuple(identity)+(installation_reference,consent_version)
        previous=db.execute("SELECT installation_id,issuer,subject,installation_reference,consent_version,state FROM dc_local_cabinet_intent WHERE singleton=1").fetchone()
        if previous is None:
            db.execute("INSERT INTO dc_local_cabinet_intent VALUES(1,?,?,?,?,?,?,'pending_review')",desired+(now,))
        else:
            require(tuple(previous)==desired+("pending_review",),"EXISTING_INTENT_REVIEW_REQUIRED")
        db.commit()
        return {"state":"pending_review"}
    except BaseException:
        db.rollback()
        raise

def read_pending_owner_evidence(db,cfg,token,*,installation_reference):
    """Internal read-only evidence for pending cabinet review, never admission.
    No public route. Caller has rechecked the external installation receipt.
    The current platform-only receipt cannot authorize clinical provisioning.
    """
    _encrypted(db)
    _config(cfg)
    require(type(installation_reference) is str and len(installation_reference)==64 and
            all(c in "0123456789abcdef" for c in installation_reference),"INSTALL_REFERENCE_REQUIRED")
    require(not db.in_transaction,"TRANSACTION_REQUIRED")
    now=int(time.time())
    db.execute("BEGIN")
    try:
        _status(db,cfg,token,now)
        row=db.execute(
            "SELECT i.installation_id,i.issuer,i.subject,i.verified_email,"
            "c.installation_reference,c.consent_version,c.consent_at,c.state "
            "FROM dc_local_owner_identity i JOIN dc_local_cabinet_intent c ON c.singleton=i.singleton "
            "WHERE i.singleton=1 AND c.installation_id=i.installation_id "
            "AND c.issuer=i.issuer AND c.subject=i.subject"
        ).fetchone()
        require(row is not None and row[0]==cfg.installation_id and row[3]==cfg.expected_email and
                secrets.compare_digest(row[4],installation_reference) and
                row[5] and type(row[6]) is int and 0<row[6]<=now and row[7]=="pending_review",
                "PENDING_OWNER_EVIDENCE_REFUSED")
        result={"scope":"PLATFORM_PENDING_REVIEW_ONLY","installation_id":row[0],
                "issuer":row[1],"subject":row[2],"verified_email":row[3],
                "installation_reference":row[4],"consent_version":row[5],"consent_at":row[6]}
        db.commit()
        return result
    except BaseException:
        db.rollback()
        raise
