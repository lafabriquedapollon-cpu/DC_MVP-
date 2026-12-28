"""Private candidate: Google OWNER link for clean platform-only first-start.
Not wired into any endpoint, launcher, migration or role/session mechanism.
Only a trusted local first-start controller may supply the installation reference.
"""
from dataclasses import dataclass
import hashlib
import hmac
import time

ISSUER = "https://accounts.google.com"
SCOPE = "PLATFORM_OWNER_ONLY"
SCHEMA = (
    """CREATE TABLE dc_local_owner_identity (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        installation_id TEXT NOT NULL,
        issuer TEXT NOT NULL,
        subject TEXT NOT NULL,
        verified_email TEXT NOT NULL,
        UNIQUE (issuer, subject)
    )""",
    """CREATE TABLE dc_local_owner_attempt (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        installation_id TEXT NOT NULL,
        state_digest TEXT NOT NULL,
        nonce_digest TEXT NOT NULL,
        expires_at INTEGER NOT NULL
    )""",
)

@dataclass(frozen=True)
class OwnerIdentity:
    issuer: str
    subject: str
    email: str

class Refused(ValueError):
    pass

def require(ok, reason):
    if not ok:
        raise Refused(reason)

def digest(value):
    require(type(value) is str and 16 <= len(value) <= 1024, "CHALLENGE_SCHEMA")
    return hashlib.sha256(value.encode()).hexdigest()

def _verified_claims(claims, *, audience, expected_email, nonce_digest, now):
    # Internal helper: caller must have verified provider signature via SDK.
    require(type(claims) is dict and claims.get("iss") in
            ("accounts.google.com", ISSUER), "ISSUER")
    require(bool(audience) and claims.get("aud") == audience and
            claims.get("azp", audience) == audience, "AUDIENCE")
    require(type(claims.get("exp")) is int and claims["exp"] > now and
            type(claims.get("iat")) is int and claims["iat"] <= now + 60, "TOKEN_TIME")
    require(claims.get("email_verified") is True and
            isinstance(expected_email, str) and expected_email.endswith("@gmail.com") and
            claims.get("email") == expected_email, "EXPECTED_VERIFIED_GMAIL")
    subject = claims.get("sub")
    require(type(subject) is str and 1 <= len(subject) <= 255, "SUBJECT")
    require(hmac.compare_digest(digest(claims.get("nonce")), nonce_digest), "NONCE")
    return OwnerIdentity(ISSUER, subject, expected_email)

def verify_google_owner(id_token_value, *, audience, expected_email, nonce_digest, now):
    """Official Google signature/audience/issuer/expiry verification, then strict claims.
    Never call with configuration or nonce supplied by a browser request.
    """
    from google.oauth2 import id_token
    from google.auth.transport import requests
    try:
        claims = id_token.verify_oauth2_token(
            id_token_value, requests.Request(), audience=audience)
    except Exception as exc:
        raise Refused("GOOGLE_VERIFICATION_FAILED") from None
    return _verified_claims(claims, audience=audience, expected_email=expected_email,
                            nonce_digest=nonce_digest, now=now)

def _attempt(db, installation_id, state, now):
    row = db.execute(
        "SELECT installation_id,state_digest,nonce_digest,expires_at FROM dc_local_owner_attempt WHERE singleton=1"
    ).fetchone()
    require(row is not None and row[0] == installation_id and row[3] > now and
            hmac.compare_digest(row[1], digest(state)), "ATTEMPT_REFUSED")
    return tuple(row)

def _bind_verified_identity(db, *, installation_id, state, expected_attempt, identity, now):
    # Internal persistence. No user/role/credential/session creation.
    require(not db.in_transaction, "EXCLUSIVE_TRANSACTION_REQUIRED")
    db.execute("BEGIN IMMEDIATE")
    try:
        require(_attempt(db, installation_id, state, now) == expected_attempt, "ATTEMPT_CHANGED")
        require(not db.execute("SELECT 1 FROM dc_local_owner_identity").fetchone(), "OWNER_ALREADY_BOUND")
        db.execute("INSERT INTO dc_local_owner_identity VALUES (1,?,?,?,?)",
                   (installation_id, identity.issuer, identity.subject, identity.email))
        result = db.execute("DELETE FROM dc_local_owner_attempt WHERE singleton=1")
        require(result.rowcount == 1, "ATTEMPT_CONSUME_FAILED")
        db.commit()
    except BaseException:
        db.rollback()
        raise

def enroll_verified_google_owner(db, *, installation_id, state, id_token_value,
                                expected_email, audience):
    """Candidate internal completion only; no HTTP route.
    Controller must be a legitimate independently admitted clean installation,
    with a locally created one-use attempt and protected config.
    """
    cipher = db.execute("PRAGMA cipher_version").fetchone()
    require(cipher and cipher[0], "ENCRYPTED_STORE_REQUIRED")
    now = int(time.time())
    attempt = _attempt(db, installation_id, state, now)
    identity = verify_google_owner(id_token_value, audience=audience,
                expected_email=expected_email, nonce_digest=attempt[2], now=now)
    _bind_verified_identity(db, installation_id=installation_id, state=state,
                  expected_attempt=attempt, identity=identity, now=int(time.time()))
    return SCOPE
