import os
import sys
import time
import asyncio
import logging
import contextlib
from datetime import datetime
from pathlib import Path
from backend.env_loader import load_backend_env

# Charger l'env backend explicitement avant toute lecture de os.getenv().
# Les variables injectées par l'OS/l'orchestrateur gardent la priorité dans tous
# les environnements. Un fichier local ne doit jamais remplacer silencieusement une
# cible explicitement isolée ou un secret de runtime.
load_backend_env(override=False)
from fastapi import FastAPI, Request, HTTPException, Response
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import OperationalError

from backend.core.runtime_safety import (
    DEV_BOOTSTRAP,
    REHEARSAL_MIGRATION_ONLY,
    assert_runtime_startup_allowed,
)
from backend.core.schema_runtime import assert_database_at_current_head
from backend.config import settings as app_settings

# Resolve and enforce the startup policy before importing ``backend.database``.
# That module performs SQLite/SQLCipher preparation during import, so the
# anti-accident gate must happen before it can ever inspect or mutate a path.
_IMPORT_BOOT_POLICY = assert_runtime_startup_allowed(app_settings)

from backend import models, database
from backend.services.sync_manager import sync_manager
from backend.services.panoramic_service import panoramic_engine
from backend.core.media_paths import get_media_root
from backend.core.paths import AppPaths
from backend.services.license_service import LicenseService
import sentry_sdk

sentry_dsn = os.getenv("SENTRY_DSN")
if sentry_dsn and app_settings.TELEMETRY_ENABLED:
    # Cloud observability is opt-in, like every other cabinet egress path.
    # Error reporting remains useful without exporting request traces/profiles.
    sentry_sdk.init(
        dsn=sentry_dsn,
        traces_sample_rate=0.0,
        profiles_sample_rate=0.0,
        send_default_pii=False,
    )

# --- CONFIGURATION LOGGING ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- CONFIGURATION CHEMINS ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
# Static assets are read-only; never create directories inside the packaged code root.

# --- CACHE LICENCES PER-USER ---
# Structure : {email: (is_ok: bool, reason: str, cached_at: float)}
# TTL = 60s — après expiration, SQLite est re-consulté
_license_cache: dict[str, tuple[bool, str, float]] = {}
_CACHE_TTL = 60  # secondes
_SUPERADMIN_EMAIL = app_settings.SUPERADMIN_EMAIL.lower().strip()
if not _SUPERADMIN_EMAIL:
    logger.warning(
        "SUPERADMIN_EMAIL non défini. Les vérifications superadmin seront désactivées. "
        "Définissez SUPERADMIN_EMAIL dans votre fichier .env."
    )


def invalidate_license_cache(email: str) -> None:
    """Supprime l'entrée du cache pour forcer une re-vérification immédiate."""
    _license_cache.pop(email, None)


from fastapi.concurrency import run_in_threadpool


def _effective_user_license_status(db, user):
    """Combine l'état propre du compte avec la licence source-of-truth du cabinet."""
    if not user:
        return (False, "USER_NOT_FOUND")
    if getattr(user, "principal_kind", "legacy") != "legacy":
        return (False, "SUSPENDED")
    from backend.services import signup_email_otp_rehearsal as signup_otp
    if signup_otp.superadmin_allowed(user):
        return (True, "OK")
    if user.is_suspended:
        return (False, "SUSPENDED")
    if user.is_archived:
        return (False, "ARCHIVED")

    license_owner = user
    if user.employer_id is not None:
        license_owner = db.query(models.User).filter(models.User.id == user.employer_id).first()
        if not license_owner:
            return (False, "USER_NOT_FOUND")
        if license_owner.is_suspended:
            return (False, "SUSPENDED")
        if license_owner.is_archived:
            return (False, "ARCHIVED")

    if not license_owner.is_licensed:
        return (False, "NOT_LICENSED")
    if license_owner.license_expires_at and datetime.utcnow() > license_owner.license_expires_at:
        return (False, "LICENSE_EXPIRED")
    return (True, "OK")


def _legacy_reserved_subject_sync(email: str) -> bool:
    with database.SessionLocal() as db:
        user = db.query(models.User).filter(models.User.email == email).first()
        return user is not None and getattr(user, "principal_kind", "legacy") == "legacy"


def _get_user_status_sync(email: str):
    with database.SessionLocal() as db:
        user = db.query(models.User).filter(models.User.email == email).first()
        return _effective_user_license_status(db, user)

async def get_user_license_status(email: str) -> tuple[bool, str]:
    """Vérifie la licence d'un utilisateur depuis SQLite avec cache TTL 60s.
    Retourne (is_ok, reason). Une panne DB ne peut jamais accorder implicitement
    une licence : elle passe en lecture seule avec LICENSE_STATUS_UNAVAILABLE.
    """
    now = time.time()
    cached = _license_cache.get(email)
    if cached and (now - cached[2]) < _CACHE_TTL:
        return cached[0], cached[1]

    try:
        result = await run_in_threadpool(_get_user_status_sync, email)
    except Exception as e:
        logger.error(f"Erreur vérification licence pour {email}: {e}")
        # Fail-closed : une panne de la source locale de vérité ne doit jamais
        # transformer une licence inconnue en licence valide.
        result = (False, "LICENSE_STATUS_UNAVAILABLE")

    # An unavailable authority is a transient fail-closed result, not a license decision.
    if result[1] != "LICENSE_STATUS_UNAVAILABLE":
        _license_cache[email] = (*result, now)
    return result



def _get_mobile_user_status_sync(user_id: int):
    with database.SessionLocal() as db:
        user = db.query(models.User).filter(models.User.id == int(user_id)).first()
        return _effective_user_license_status(db, user)

async def get_mobile_user_license_status(user_id: int) -> tuple[bool, str]:
    """Résout un JWT mobile par user_id sans confondre son sub numérique avec un email."""
    cache_key = f"mobile-user:{int(user_id)}"
    now = time.time()
    cached = _license_cache.get(cache_key)
    if cached and (now - cached[2]) < _CACHE_TTL:
        return cached[0], cached[1]
    try:
        result = await run_in_threadpool(_get_mobile_user_status_sync, int(user_id))
    except Exception as e:
        logger.error("Erreur vérification licence mobile user_id=%s: %s", user_id, e)
        result = (False, "LICENSE_STATUS_UNAVAILABLE")
    if result[1] != "LICENSE_STATUS_UNAVAILABLE":
        _license_cache[cache_key] = (*result, now)
    return result

def validate_environment_invariants(cfg) -> list[str]:
    """Invariants de démarrage par environnement — retourne la liste des erreurs bloquantes.

    - production : DEBUG interdit, SQLite interdit (PostgreSQL exigé), pas de
      wildcard CORS.
    - cabinet (on-premise, production-like) : mêmes invariants QUE production
      SAUF SQLite — le mode cabinet solo repose sur SQLite/SQLCipher local
      (chiffré AES-256, cf. database.py), qui y est donc explicitement autorisé.
    - development/local/test : aucun invariant bloquant (la vérification
      SECRET_KEY reste appliquée séparément, dans tous les environnements).
    """
    env = str(cfg.ENVIRONMENT).lower()
    if env not in ("production", "cabinet"):
        return []

    errors = []
    if cfg.DEBUG:
        errors.append(f"DEBUG=True interdit en {env} (fuite de stack traces).")
    if env == "production" and cfg.DATABASE_URL.strip().lower().startswith("sqlite"):
        errors.append("DATABASE_URL pointe sur SQLite — la production exige PostgreSQL.")
    if "*" in cfg.ALLOWED_ORIGINS:
        errors.append("ALLOWED_ORIGINS contient un wildcard '*' (incompatible avec allow_credentials).")
    return errors


# --- LIFESPAN ---
@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Demarrage de Digital Crown API...")

    # Sécurité : refuser le démarrage si la clé secrète par défaut est utilisée
    from backend.config import settings as _cfg
    _weak_keys = {"SET_A_REAL_SECRET_KEY_IN_ENV", "dev_only_secret_key_change_me", "changeme", "secret"}
    if _cfg.SECRET_KEY in _weak_keys or len(_cfg.SECRET_KEY) < 32:
        raise RuntimeError(
            "SECURITE : SECRET_KEY non configurée. "
            "Ajoutez SECRET_KEY=<clé_aléatoire_longue> dans votre fichier .env avant de démarrer."
        )

    # S9 : invariants PRODUCTION/CABINET — fail-fast pour éviter d'exposer des
    # données patients réelles avec une config non durcie. N'affecte pas le
    # mode développement.
    _prod_errors = validate_environment_invariants(_cfg)
    if _prod_errors:
        raise RuntimeError(
            "SECURITE : démarrage refusé. " + " ".join(_prod_errors)
        )

    firebase_sync_task = None
    patient_relay_task = None
    station_ttl_cleanup_task = None
    preview_cleanup_task = None
    try:
        boot_policy = assert_runtime_startup_allowed(_cfg)

        if boot_policy == DEV_BOOTSTRAP:
            # Resolve all required development seeds before any schema/data write.
            # Rehearsal and certified runtime do not execute development seeds.
            from backend.seed_templates import run_full_seed
            from backend.seed_user import seed_admin_user
            from backend.seed_clinical import seed_clinical_data
            from backend.seed_catalog import seed_catalog

            # Tests/dev are allowed to use create_all only after the explicit
            # isolation guard above has passed. Cabinet and rehearsal never enter
            # this branch.
            models.Base.metadata.create_all(bind=database.engine)
            database.migrate_appointment_columns()
            database.migrate_actes_columns()
            database.migrate_patient_columns()
            database.migrate_proactive_alert_columns()
            database.migrate_cabinet_config_columns()
            database.migrate_zka_pairing_token_columns()

            with database.SessionLocal() as db:
                run_full_seed(db)
                seed_clinical_data(db)
                seed_catalog(db)

            seed_admin_user()
        else:
            # Cabinet/production/rehearsal schemas are created only by the
            # explicitly versioned Alembic workflow. This check is read-only.
            assert_database_at_current_head(database.engine)

        # The rehearsal must not launch observers, seeds, FTS indexing, schedulers
        # or remote licence synchronization that could mutate its fixture while the
        # schema contract is being measured.
        if boot_policy != REHEARSAL_MIGRATION_ONLY:
            sync_manager.start_listening()

        # 2. Vérification des licences Firebase (par cabinet via public_id)
        #    Chaque CabinetConfig.public_id est l'identifiant unique du document Firestore
        if boot_policy != REHEARSAL_MIGRATION_ONLY:
            await _sync_all_licenses_from_firebase()

        # 3. Initialisation asynchrone du moteur panoramique (OPG)
        await panoramic_engine.initialize()

        # Ghost Hub — FTS5 bulk index au démarrage (background)
        if boot_policy != REHEARSAL_MIGRATION_ONLY:
            import threading
            def _bulk_index():
                try:
                    from backend.services.fts_indexer import bulk_index_unindexed_patients
                    with database.SessionLocal() as idx_db:
                        bulk_index_unindexed_patients(idx_db)
                except Exception as _e:
                    logger.warning("FTS bulk index startup failed: %s", _e)
            threading.Thread(target=_bulk_index, daemon=True).start()

        # E1 — Scheduler quotidien alertes proactives
        from backend.services.daily_scheduler import start_daily_scheduler
        if boot_policy != REHEARSAL_MIGRATION_ONLY:
            start_daily_scheduler()

        # 4. Tâche background : re-synchronisation Firebase toutes les 6h
        firebase_sync_task = (
            asyncio.create_task(_periodic_firebase_sync())
            if boot_policy != REHEARSAL_MIGRATION_ONLY
            else None
        )
        relay_url_configured = bool(_cfg.PATIENT_COMPANION_RELAY_URL.strip())
        relay_secret_configured = bool(_cfg.PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET.strip())
        if relay_url_configured != relay_secret_configured:
            logger.warning(
                "Patient Companion relay disabled: URL/bootstrap configuration is incomplete."
            )
        patient_relay_task = (
            asyncio.create_task(_periodic_patient_companion_relay())
            if (
                boot_policy != REHEARSAL_MIGRATION_ONLY
                and relay_url_configured
                and relay_secret_configured
            )
            else None
        )
        # 04.6: regular identity retention cleanup must not depend on a future
        # patient/kiosk HTTP request. Test and migration-only boot never mutate
        # fixture databases through a background observer.
        station_ttl_cleanup_task = (
            asyncio.create_task(_periodic_station_session_cleanup())
            if boot_policy != REHEARSAL_MIGRATION_ONLY
            and str(_cfg.ENVIRONMENT).lower() in {"cabinet", "production"}
            else None
        )
        preview_cleanup_task = (
            asyncio.create_task(_periodic_cycle_preview_cleanup())
            if boot_policy != REHEARSAL_MIGRATION_ONLY
            and str(_cfg.ENVIRONMENT).lower() in {"cabinet", "production"}
            else None
        )

    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.error(f"Erreur Initialisation : {e}")
        raise

    yield

    if firebase_sync_task is not None:
        firebase_sync_task.cancel()
    if patient_relay_task is not None:
        patient_relay_task.cancel()
    if station_ttl_cleanup_task is not None:
        station_ttl_cleanup_task.cancel()
    if preview_cleanup_task is not None:
        preview_cleanup_task.cancel()
    logger.info("Arret de l'API...")


async def _sync_all_licenses_from_firebase() -> None:
    """Vérifie Firebase pour chaque CabinetConfig et met à jour users.is_licensed.
    CLINIC_ID = cabinet_config.public_id (UUID hex 16 chars, unique par cabinet).
    """
    license_service = LicenseService()
    try:
        with database.SessionLocal() as db:
            configs = db.query(models.CabinetConfig).all()
            if not configs:
                logger.warning("Aucun cabinet trouvé en DB. Vérification Firebase ignorée.")
                return

            for config in configs:
                public_id = config.public_id
                clinic_id = config.clinic_id if config.clinic_id else public_id
                owner = db.query(models.User).filter(models.User.id == config.owner_id).first()
                if not owner:
                    continue
                if getattr(owner, "principal_kind", "legacy") != "legacy":
                    continue  # Pending OIDC has no license authority in this candidate.

                # SuperAdmin : toujours licencié, jamais bloqué
                if owner.email == _SUPERADMIN_EMAIL:
                    if not owner.is_licensed:
                        owner.is_licensed = True
                        owner.license_expires_at = None
                        db.commit()
                    continue

                # Vérification Firebase avec le clinic_id
                firebase_result = await license_service.validate_license_with_expiry(clinic_id)
                license_ok = firebase_result["active"]
                expiry = firebase_result.get("expiration_date")

                # active=None → Firebase injoignable : on CONSERVE l'état local.
                # La grace period 72h (coffre local, validate_license) reste le
                # mécanisme hors-ligne ; ce sync ne doit jamais écraser l'état
                # connu quand la source de vérité n'a pas répondu.
                if license_ok is None:
                    logger.warning(
                        f"Licence cabinet '{clinic_id}' (user: {owner.email}) : "
                        "Firebase injoignable — état local conservé."
                    )
                    continue

                # Mise à jour SQLite depuis Firebase
                owner.is_licensed = license_ok
                if expiry:
                    owner.license_expires_at = expiry
                db.commit()

                # Invalider le cache pour forcer re-vérification
                invalidate_license_cache(owner.email)

                status = "✅ ACTIVE" if license_ok else "❌ EXPIRÉE/INVALIDE"
                logger.info(f"Licence cabinet '{clinic_id}' (public_id: {public_id}, user: {owner.email}) : {status}")

    except Exception as e:
        logger.error(f"Erreur sync licences Firebase : {e}")


def _poll_patient_companion_relay_sync() -> dict[str, int]:
    from backend.services.patient_companion_relay_worker import poll_relay_bindings_once
    with database.SessionLocal() as db:
        return poll_relay_bindings_once(
            db,
            bootstrap_secret=app_settings.PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET.strip(),
        )


async def _periodic_patient_companion_relay() -> None:
    interval = max(2, min(int(app_settings.PATIENT_COMPANION_RELAY_POLL_SECONDS), 60))
    while True:
        try:
            await asyncio.sleep(interval)
            result = await run_in_threadpool(_poll_patient_companion_relay_sync)
            if result.get("failed"):
                logger.warning(
                    "Patient Companion relay poll: %s binding(s) failed; retry scheduled.",
                    result["failed"],
                )
        except asyncio.CancelledError:
            break
        except Exception:
            logger.exception("Patient Companion relay poll failed; retry scheduled.")


def _station_ttl_sweep_once() -> int:
    from backend.services.station_session_cleanup import (
        STATION_SESSION_SWEEP_BATCH_SIZE,
        purge_expired_station_sessions,
    )
    total = 0
    with database.SessionLocal() as cleanup_db:
        # Bounded catch-up after startup, for sessions expired while power was off.
        for _ in range(10):
            cleaned = purge_expired_station_sessions(cleanup_db)
            total += cleaned
            if cleaned < STATION_SESSION_SWEEP_BATCH_SIZE:
                break
    return total


def _cycle_preview_sweep_once(*, now=None) -> int:
    from pathlib import Path
    from backend.services.cycle_preview_retention import purge_expired_previews

    with database.SessionLocal() as db:
        def referenced(path):
            return db.query(models.DocumentArchive.id).filter(
                models.DocumentArchive.file_path == path
            ).first() is not None
        return purge_expired_previews(Path(MEDIA_DIR) / "documents", now=now, is_referenced=referenced)


async def _periodic_cycle_preview_cleanup() -> None:
    from backend.services.cycle_preview_retention import SWEEP_INTERVAL_SECONDS
    while True:
        try:
            await run_in_threadpool(_cycle_preview_sweep_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Cycle preview cleanup failed; will retry.")
        await asyncio.sleep(SWEEP_INTERVAL_SECONDS)


async def _periodic_station_session_cleanup() -> None:
    from backend.services.station_session_cleanup import STATION_SESSION_SWEEP_INTERVAL_SECONDS
    while True:
        try:
            cleaned = await run_in_threadpool(_station_ttl_sweep_once)
            if cleaned:
                logger.info("Station TTL cleanup scrubbed %d expired session(s).", cleaned)
            await asyncio.sleep(STATION_SESSION_SWEEP_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Station TTL cleanup failed; will retry without granting access.")
            await asyncio.sleep(STATION_SESSION_SWEEP_INTERVAL_SECONDS)


async def _periodic_firebase_sync() -> None:
    """Tâche background : re-vérifie Firebase toutes les 6 heures."""
    while True:
        try:
            await asyncio.sleep(6 * 3600)
            logger.info("🔄 Re-synchronisation périodique des licences depuis Firebase...")
            await _sync_all_licenses_from_firebase()
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"Erreur sync périodique licences : {e}")

app = FastAPI(
    title="Digital Crown API - SANINOVA Edition",
    version="1.2.0",
    lifespan=lifespan
)

# --- EXCEPTION HANDLERS ---
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.error(f"Validation Error: {str(exc.errors())}")
    return JSONResponse(status_code=422, content={"detail": exc.errors()})

@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )

@app.exception_handler(OperationalError)
async def sql_busy_clinical_handler(request: Request, exc: OperationalError):
    """Fail closed with an actionable conflict for encrypted DB writer contention.

    Never return a success or expose SQL/medical details. On an uncertain
    transaction outcome the user must inspect Agenda before another attempt.
    """
    reason = str(getattr(exc, "orig", exc)).lower()
    if "locked" in reason or "busy" in reason:
        logger.warning("Clinical database busy; request declined safely")
        return JSONResponse(
            status_code=409,
            content={"detail": "Agenda occupé par une autre opération. Vérifiez le rendez-vous avant de réessayer."},
        )
    logger.error("Clinical database unavailable: %s", type(exc).__name__)
    return JSONResponse(
        status_code=503,
        content={"detail": "Base clinique temporairement indisponible. Réessayez après vérification."},
    )


# --- MIDDLEWARES ---
# CORS is added further down after HTTP middlewares

@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    duration_ms = round((time.time() - start) * 1000)
    # Ne pas logger les assets statiques pour éviter le bruit
    if not request.url.path.startswith(("/static", "/api/static")):
        user_agent = request.headers.get("user-agent", "")[:40]
        logger.info(
            f"{request.method} {request.url.path} → {response.status_code} ({duration_ms}ms)"
        )
    return response

@app.middleware("http")
async def license_check_middleware(request: Request, call_next):
    # Routes toujours autorisées (Statique, Auth, Setup Wizard)
    allowed_prefixes = (
        "/static", "/api/static", "/assets",
        "/api/auth", "/api/clinics/recheck-license", "/api/clinics/license-status",
        "/api/clinics/init-status",  # Route publique : vérif setup wizard
        "/health", "/api/ortho/presenter-window"
    )
    if request.url.path.startswith(allowed_prefixes) or request.method == "OPTIONS":
        return await call_next(request)

    # Extraire et décoder le JWT (cookie-first, fallback Authorization header)
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header.split(" ")[1]

    if not token:
        # Pas de token → laisser FastAPI gérer l'auth (il renverra 401)
        return await call_next(request)
    try:
        from jose import jwt
        from backend.security import SECRET_KEY, ALGORITHM
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        token_type = payload.get("type")
        subject: str = payload.get("sub", "")
    except Exception as e:
        err_str = str(e).lower()
        if "expired" in err_str or "signature" in err_str:
            logger.warning(f"JWT Expiré (Normal): {e}")
            return JSONResponse(
                status_code=401,
                content={"detail": "TOKEN_EXPIRED", "message": "Session expirée. Veuillez vous reconnecter."}
            )
        # Token invalide/corrompu → laisser FastAPI gérer
        logger.error(f"JWT Decode error in middleware: {e}")
        return await call_next(request)

    # Le JWT mobile porte un user_id numérique dans sub ; les JWT web portent un email.
    # Ne jamais interpréter l'un comme l'autre : cela bloquerait toutes les mutations mobiles.
    if token_type == "mobile":
        try:
            mobile_user_id = int(subject)
        except (TypeError, ValueError):
            return JSONResponse(status_code=401, content={"detail": "TOKEN_INVALID"})
        is_ok, reason = await get_mobile_user_license_status(mobile_user_id)
    elif token_type == "patient_companion":
        try:
            patient_tenant_id = int(payload["tenant_id"])
        except (TypeError, ValueError, KeyError):
            return JSONResponse(status_code=401, content={"detail": "TOKEN_INVALID"})
        is_ok, reason = await get_mobile_user_license_status(patient_tenant_id)
    elif token_type == "dc_local_clinic_access":
        # Never interpret this reserved future clinical type as legacy email.
        # No admission provider is enabled in this candidate.
        return JSONResponse(status_code=401, content={"detail": "TOKEN_INVALID"})
    else:
        email = subject
        # SuperAdmin : bypass total, jamais bloqué
        from backend.services import signup_email_otp_rehearsal as signup_otp
        if not signup_otp.enabled() and email.lower() == _SUPERADMIN_EMAIL:
            try:
                if await run_in_threadpool(_legacy_reserved_subject_sync, email):
                    return await call_next(request)
            except Exception:
                return JSONResponse(status_code=401, content={"detail": "TOKEN_INVALID"})
        is_ok, reason = await get_user_license_status(email)
    if not is_ok:
        if request.method in ["POST", "PUT", "PATCH", "DELETE"]:
            messages = {
                "NOT_LICENSED": "Mode lecture seule : Votre cabinet n'a pas de licence active.",
                "LICENSE_EXPIRED": "Mode lecture seule : Votre licence a expiré.",
                "SUSPENDED": "Votre accès a été suspendu.",
                "ARCHIVED": "Ce compte est archivé.",
                "USER_NOT_FOUND": "Compte introuvable. Veuillez vous reconnecter.",
                "LICENSE_STATUS_UNAVAILABLE": "Mode lecture seule : état de licence indisponible temporairement.",
            }
            # Utilise 403 au lieu de 402 pour éviter le Hard-Lock global de l'UI
            return JSONResponse(
                status_code=403,
                content={
                    "detail": reason,
                    "message": messages.get(reason, "Accès refusé. Vérifiez votre licence.")
                }
            )

    return await call_next(request)

_MAX_URLENCODED_BODY_BYTES = 64 * 1024
_MAX_PUBLIC_JSON_BODY_BYTES = 64 * 1024
_BOUNDED_PUBLIC_JSON_PATHS = {
    "/api/auth/signup",
    "/api/auth/refresh",
    "/api/public/demo-request",
    "/api/public/activate-trial",
    "/api/mobile/claim-token",
    "/api/mobile/refresh-token",
    "/api/patient-companion/pair",
}


@app.middleware("http")
async def public_json_body_limit_middleware(request: Request, call_next):
    """Reject oversized/chunked auth-public JSON before FastAPI parses it."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if request.url.path in _BOUNDED_PUBLIC_JSON_PATHS and content_type == "application/json":
        raw_length = request.headers.get("content-length")
        if raw_length is None:
            return JSONResponse(
                status_code=411,
                content={"detail": "Content-Length requis pour ce type de requête"},
            )
        try:
            content_length = int(raw_length)
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Content-Length invalide"})
        if content_length < 0 or content_length > _MAX_PUBLIC_JSON_BODY_BYTES:
            return JSONResponse(status_code=413, content={"detail": "Corps JSON trop volumineux"})

    return await call_next(request)


@app.middleware("http")
async def urlencoded_body_limit_middleware(request: Request, call_next):
    """Bound Starlette's legacy urlencoded form parser before endpoint parsing."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type == "application/x-www-form-urlencoded":
        raw_length = request.headers.get("content-length")
        if raw_length is None:
            return JSONResponse(
                status_code=411,
                content={"detail": "Content-Length requis pour ce type de requête"},
            )
        try:
            content_length = int(raw_length)
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Content-Length invalide"})
        if content_length < 0 or content_length > _MAX_URLENCODED_BODY_BYTES:
            return JSONResponse(status_code=413, content={"detail": "Corps de formulaire trop volumineux"})

    return await call_next(request)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    # Preserve the explicitly stricter route policy; never inherit a weaker value.
    if response.headers.get("Referrer-Policy") != "no-referrer":
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

# --- INCLUSION DES ROUTERS ---
from backend.config import settings as _settings
ALLOWED_ORIGINS = [o.strip() for o in _settings.ALLOWED_ORIGINS.split(",") if o.strip()]
_RUNTIME_ENV = str(_settings.ENVIRONMENT).strip().lower()


def _is_j4d_isolated_rehearsal() -> bool:
    """Expose the candidate digest only inside the sealed synthetic J4-D lab."""
    if (
        _RUNTIME_ENV != "lot07_dev_projection_rehearsal"
        or os.environ.get("DC_LOT07_DESKTOP_REHEARSAL") != "true"
        or os.environ.get("DC_LOT07_J4D_ISOLATED_REHEARSAL") != "true"
        or os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME") != "true"
        or _IMPORT_BOOT_POLICY != REHEARSAL_MIGRATION_ONLY
    ):
        return False
    try:
        raw_root = Path(os.environ["DC_LOT07_DEV_V2_ROOT"])
        runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        root = raw_root.resolve(strict=True)
        media = Path(os.environ["MEDIA_ROOT"]).resolve(strict=True)
        database_url = f"sqlite:///{root / 'study.db'}"
        # The SQLCipher file is intentionally absent during this module import;
        # this guard authorizes its later creation only at the exact isolated URL.
        return (
            raw_root.is_absolute()
            and root == raw_root
            and root.parent == runner
            and root.name.startswith("lot07-dev-v2-")
            and "rehearsal" in root.name
            and root.stat().st_mode & 0o077 == 0
            and app_settings.DATABASE_URL == database_url
            and media == root / "media"
        )
    except (OSError, KeyError, ValueError):
        return False


_CORS_EXPOSE_HEADERS = [
    "X-Total-Count",
    "X-Cephalo-Analysis-Id",
    "X-Cephalo-Revision",
    "X-Cephalo-Archive-Replayed",
    "Content-Disposition",
]
if _is_j4d_isolated_rehearsal():
    # Browser-side digest verification is available only in the sealed J4-D lab.
    _CORS_EXPOSE_HEADERS.append("X-DC-Candidate-SHA256")


_DEV_LAN_ORIGIN_REGEX = (
    r"https?://((192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}):5173"
    if _RUNTIME_ENV in {"development", "local", "test"}
    else None
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    # Broad private-LAN CORS is a development convenience only. Cabinet mobile
    # access is same-origin HTTPS on :8005 and must not trust arbitrary LAN origins.
    allow_origin_regex=_DEV_LAN_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Platform-Approval"],
    expose_headers=_CORS_EXPOSE_HEADERS,
)
from backend.routers import (
    auth, clinics, patients, ia, documents, stats, admin,
    appointments, templates, prescriptions, accounting, team,
    intelligence, clinical_data, mobile, installments, lab_jobs, stock,
    bot, catalog, motifs, verification, analytics, agenda_settings, agenda_resources, medications, frontdesk, partner_orders, partner_catalog, workstation_mode, station_patient_session
)
from backend.routers import ai_feedback as ai_feedback_router
from backend.routers import legacy_migration_v15 as legacy_migration_router

app.include_router(legacy_migration_router.router, prefix="/api/migration", tags=["Migration — construction"])
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
# LOT08 R4B.3: synthetic DEV only, disabled unless explicitly opted in.
# Lazy import keeps the normal app unchanged when Queue is absent or OFF.
if os.environ.get("DC_LOT08_QUEUE_SYNTHETIC_DEV") == "true":
    from queue_core.integration.desktop_mount import mount_desktop_queue_dev
    mount_desktop_queue_dev(app)

app.include_router(clinics.router, prefix="/api/clinics", tags=["Clinics"])
app.include_router(workstation_mode.router, prefix="/api/workstation", tags=["Workstation Mode"])
from backend.routers import r5_preferences
app.include_router(r5_preferences.router, prefix="/api/workstation/r5-preferences", tags=["LOT07 R5 DEV Preferences"])
app.include_router(station_patient_session.router, prefix="/api/workstation", tags=["Station Patient Session"])
app.include_router(patients.router, prefix="/api/patients", tags=["Patients"])
# APP-FIRST-01: mount B06 in the real development backend only.
if _IMPORT_BOOT_POLICY in (DEV_BOOTSTRAP, REHEARSAL_MIGRATION_ONLY):
    from backend.routers import imaging_acquisition_b06
    if imaging_acquisition_b06.development_allowed():
        app.include_router(imaging_acquisition_b06.router, prefix="/api/imaging/acquisition", tags=["B06 development denial"])
        from backend.routers import imaging_acquisition_review_rebuild
        if imaging_acquisition_review_rebuild.allowed():
            app.include_router(imaging_acquisition_review_rebuild.router, prefix="/api/imaging/acquisition", tags=["B06 synthetic review"])
# LOT07 B10: public empty shell only; data enters via isolated MessagePort.
from backend.routers import ortho_presenter_sandbox
app.include_router(ortho_presenter_sandbox.router, prefix="/api/ortho", tags=["Opaque Patient Presenter"])
app.include_router(ia.router, prefix="/api/ia", tags=["IA & Analysis"])
app.include_router(documents.router, prefix="/api/documents", tags=["Documents"])
app.include_router(verification.router, prefix="/api/documents", tags=["Vérification publique"])
app.include_router(stats.router, prefix="/api/stats", tags=["Statistiques"])
app.include_router(analytics.router, prefix="/api/analytics", tags=["Analytics & Finance"])
from backend.routers import station_print_config_admin as station_print_config_admin
app.include_router(station_print_config_admin.router, prefix="/api/admin", tags=["Station Print Configuration"])
app.include_router(admin.router, prefix="/api/admin", tags=["Admin"])
app.include_router(appointments.router, prefix="/api/appointments", tags=["Agenda"])
app.include_router(frontdesk.router, prefix="/api", tags=["Frontdesk"])
app.include_router(agenda_settings.router, prefix="/api", tags=["Agenda Settings"])
app.include_router(agenda_resources.router, prefix="/api/agenda", tags=["Agenda Resources"])
app.include_router(templates.router, prefix="/api/templates", tags=["Templates"])
app.include_router(prescriptions.prescription_router, prefix="/api/prescriptions", tags=["Prescriptions"])
app.include_router(prescriptions.actes_router, prefix="/api/actes", tags=["Actes Cliniques"])
app.include_router(accounting.router, prefix="/api/accounting", tags=["Accounting & Payments"])
app.include_router(team.router, prefix="/api/team", tags=["Team Management"])
app.include_router(intelligence.router, prefix="/api/intelligence", tags=["Elite Intelligence"])
app.include_router(clinical_data.router, prefix="/api/clinical-data", tags=["Données Cliniques"])
app.include_router(mobile.router, prefix="/api/mobile", tags=["Mobile ZKA"])
app.include_router(ai_feedback_router.router, prefix="/api/ai", tags=["Ghost Hub Feedback"])
app.include_router(installments.router, prefix="/api/installments", tags=["Installments"])
app.include_router(lab_jobs.router, prefix="/api/lab-jobs", tags=["Lab Jobs"])
app.include_router(stock.router, prefix="/api/stock", tags=["Stock"])
app.include_router(partner_orders.router, prefix="/api/partner-orders", tags=["Partner Orders"])
app.include_router(partner_catalog.router, prefix="/api/partner-catalog", tags=["Partner Catalog"])
app.include_router(bot.router, prefix="/api/bot", tags=["Crown Bot"])
# CB-02: separate double-flagged, tenant-scoped, non-executable preview.
from backend.routers import bot_guided_nlu_cb02
app.include_router(bot_guided_nlu_cb02.router, prefix="/api/bot", tags=["CB-02 French Preview"])
from backend.routers import bot_cb03_safe_actions
app.include_router(bot_cb03_safe_actions.router, prefix="/api/bot", tags=["CB-03 G1-A Prepare Only"])
from backend.routers import bot_cb03_status_prepare
app.include_router(bot_cb03_status_prepare.router, prefix="/api/bot", tags=["CB-03 G1-B Status Prepare Only"])
from backend.routers import bot_cb03_confirm_g2
app.include_router(bot_cb03_confirm_g2.router, prefix="/api/bot", tags=["CB-03 G2 Confirm + Reconcile"])
app.include_router(catalog.router, prefix="/api/catalog", tags=["Catalog"])
app.include_router(motifs.router, prefix="/api/motifs", tags=["Consultation Motifs"])
app.include_router(medications.router, prefix="/api/medications", tags=["Medications"])

from backend.routers import superadmin
app.include_router(superadmin.router, prefix="/api/superadmin", tags=["Super Admin"])

from backend.routers import public as public_router
app.include_router(public_router.router, prefix="/api/public", tags=["Public"])

from backend.routers import patient_companion
app.include_router(patient_companion.router, prefix="/api/patient-companion", tags=["Patient Companion"])

# --- HEALTH CHECK ---
@app.get("/health", include_in_schema=False)
async def health_check():
    try:
        with database.SessionLocal() as db:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))
        return {"status": "ok", "db": "ok", "instance_id": os.getenv("DIGITALCROWN_INSTANCE_ID", "")}
    except Exception:
        logger.exception("Root health database probe failed")
        return JSONResponse(status_code=503, content={"status": "degraded", "db": "error"})


def _get_app_version() -> str:
    """Retourne le SHA certifié du runtime, avec Git en fallback de développement."""
    marker = Path(BASE_DIR).parent / ".digitalcrown-release-sha"
    try:
        sha = marker.read_text(encoding="utf-8-sig").strip().lower()
        if len(sha) == 40 and all(char in "REDACTED_PHONEabcdef" for char in sha):
            return sha[:12]
    except (OSError, UnicodeError):
        pass

    try:
        import subprocess
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=BASE_DIR, stderr=subprocess.DEVNULL, timeout=2,
        ).decode().strip()
    except Exception:
        return "unknown"


_APP_VERSION = _get_app_version()


@app.get("/api/health", include_in_schema=False)
async def api_health_check():
    """Health check pré-prod/prod — statut app + DB + environnement + version déployée."""
    db_status = "ok"
    try:
        with database.SessionLocal() as db:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Health database probe failed")
        db_status = "error"

    payload = {
        "status": "ok" if db_status == "ok" else "degraded",
        "database": db_status,
        "environment": str(app_settings.ENVIRONMENT),
        "version": _APP_VERSION,
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }
    return JSONResponse(status_code=200 if db_status == "ok" else 503, content=payload)


@app.get("/api/health/topology", include_in_schema=False)
async def api_health_topology():
    """Diagnostic installateur non-secret du transport et des rôles topologiques."""
    from backend.core.cabinet_topology import resolve_cabinet_network

    try:
        return {"status": "ok", **resolve_cabinet_network().diagnostics()}
    except RuntimeError as exc:
        return JSONResponse(
            status_code=503,
            content={"status": "error", "detail": str(exc)},
        )


@app.get("/api/health/db", include_in_schema=False)
async def api_health_db():
    """Vérifie uniquement la connexion DB (SELECT 1)."""
    try:
        with database.SessionLocal() as db:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception:
        logger.exception("Database health probe failed")
        return JSONResponse(status_code=503, content={"status": "error", "detail": "Database unavailable"})


@app.get("/api/health/storage", include_in_schema=False)
async def api_health_storage():
    """Vérifie que le dossier de stockage média est accessible en écriture."""
    try:
        media_dir = get_media_root()
        media_dir.mkdir(parents=True, exist_ok=True)
        probe = media_dir / ".health_probe"
        probe.write_text("ok")
        probe.unlink()
        return {"status": "ok"}
    except Exception:
        logger.exception("Storage health probe failed")
        return JSONResponse(status_code=503, content={"status": "error", "detail": "Storage unavailable"})

# --- STATIC FILES & UI ---

@app.get('/favicon.ico', include_in_schema=False)
async def favicon():
    return Response(status_code=204)

# 1. Dossier Static des Médias (Photos patients, etc.)
# En prod, on utilise un dossier dans %APPDATA%. MEDIA_ROOT permet d'isoler
# une instance de test/rehearsal (jamais défini en cabinet réel -> comportement inchangé).
MEDIA_DIR = get_media_root()
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

# Legacy read fallback only. Mutable imaging uses get_imaging_root() outside the bundle.
# Preserve historic lookup paths without creating or moving any clinical files.
UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads")

# --- P0.2 : PROTECTION DES FICHIERS PATIENTS ---------------------------------
# Avant ce correctif, l'imagerie patient (panoramiques, céphalo) et les
# documents (ordonnances, notes — avec le nom du patient dans le fichier)
# étaient servis PUBLIQUEMENT via les mounts StaticFiles ci-dessous.
#
# On enregistre ici des routes AUTHENTIFIÉES pour les seuls sous-chemins
# sensibles. Starlette évalue les routes dans l'ordre d'enregistrement
# (premier match gagnant) : ces routes étant déclarées AVANT les mounts,
# elles interceptent les fichiers patients tandis que les mounts ne servent
# plus que le branding/logo/polices/modèles (assets non sensibles, publics).
#
# Les URLs sont INCHANGÉES → aucune modification frontend : le navigateur
# joint automatiquement le cookie `access_token` aux balises <img>.
from fastapi import Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from backend.routers.auth import get_current_user, has_permission
from backend import database, models

def _serve_protected_file(base_dir: str, rel_path: str) -> FileResponse:
    """Sert un fichier sous base_dir avec protection contre le path traversal."""
    safe_root = os.path.realpath(base_dir)
    abs_path = os.path.realpath(os.path.join(safe_root, rel_path))
    if not abs_path.startswith(safe_root + os.sep) and abs_path != safe_root:
        raise HTTPException(status_code=400, detail="Chemin de fichier invalide")
    if not os.path.isfile(abs_path):
        raise HTTPException(status_code=404, detail="Fichier introuvable")
    return FileResponse(abs_path)

def _assert_media_tenant(db: Session, employer_id: int, model_cls, path_col_name: str, path_fragment: str, current_user=None, *, allow_missing: bool = False) -> bool:
    """Fail closed unless DB provenance proves ownership; optionally report a missing row."""
    path_col = getattr(model_cls, path_col_name)
    records = (
        db.query(model_cls)
        .filter(path_col.like(f"%{path_fragment}"))
        .join(models.Patient, getattr(model_cls, "patient_id") == models.Patient.id)
        .all()
    )
    if not records:
        if allow_missing:
            return False
        raise HTTPException(status_code=404, detail="Fichier non référencé")

    owner_ids = {record.patient.employer_id for record in records}
    if owner_ids != {employer_id}:
        if current_user is not None:
            from backend.services.audit_service import audit_service
            audit_service.log(
                db=db, user_id=current_user.id, employer_id=employer_id,
                action="MEDIA_ACCESS_DENIED", resource_type=model_cls.__name__, resource_id=path_fragment,
                severity="WARNING", details="Accès média refusé : ownership cabinet non démontrée",
            )
        raise HTTPException(status_code=403, detail="Accès refusé")

# Imagerie patient (radios) — AUTH + tenant requis.
@app.get("/api/static/uploads/panoramic/{rel_path:path}", include_in_schema=False)
@app.get("/static/uploads/panoramic/{rel_path:path}", include_in_schema=False)
async def serve_panoramic(
    rel_path: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    _assert_media_tenant(db, current_user.get_employer_id(), models.PanoramicAnalysis, "image_path", f"panoramic/{rel_path}", current_user)
    from backend.core.media_paths import get_imaging_root
    try:
        return _serve_protected_file(str(get_imaging_root() / "panoramic"), rel_path)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        return _serve_protected_file(os.path.join(UPLOAD_DIR, "panoramic"), rel_path)

@app.get("/api/static/uploads/radios/{rel_path:path}", include_in_schema=False)
@app.get("/static/uploads/radios/{rel_path:path}", include_in_schema=False)
async def serve_radios(
    rel_path: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    # Cephalometric source images require the clinical role, not only tenant
    # ownership. Mirrors /api/documents permission for official cephalo PDFs.
    if not has_permission(current_user, "cephalo"):
        raise HTTPException(status_code=403, detail="Accès refusé. Permission requise : cephalo.")
    _assert_media_tenant(db, current_user.get_employer_id(), models.CephaloAnalysis, "image_original_path", f"radios/{rel_path}", current_user)
    from backend.core.media_paths import get_imaging_root
    try:
        return _serve_protected_file(str(get_imaging_root() / "radios"), rel_path)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        return _serve_protected_file(os.path.join(UPLOAD_DIR, "radios"), rel_path)

# Documents patients archivés (ordonnances, notes…) — AUTH + tenant requis.
@app.get("/api/static/archives/{rel_path:path}", include_in_schema=False)
async def serve_archives(
    rel_path: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    _assert_media_tenant(db, current_user.get_employer_id(), models.DocumentArchive, "file_path", rel_path, current_user)
    # Exactly one active row must authorize this concrete URL. A suffix match
    # alone is insufficient provenance; a trashed file must not be downloadable.
    archive_rows = (
        db.query(models.DocumentArchive)
        .join(models.Patient, models.DocumentArchive.patient_id == models.Patient.id)
        .filter(
            models.DocumentArchive.file_path == "static/archives/" + rel_path,
            models.Patient.employer_id == current_user.get_employer_id(),
        ).all()
    )
    if not archive_rows:
        raise HTTPException(status_code=404, detail="Archive non référencée")
    if len(archive_rows) != 1:
        raise HTTPException(status_code=409, detail="Chemin d'archive ambigu")
    doc = archive_rows[0]
    if doc.status != models.DocumentStatus.ACTIF:
        raise HTTPException(status_code=404, detail="Archive non active")
    # A known archive URL must not bypass per-document business permissions.
    # Import lazily to avoid importing document router at module startup.
    from backend.routers.documents import require_document_permission
    require_document_permission(
        doc.document_type.value if hasattr(doc.document_type, "value") else str(doc.document_type),
        current_user,
    )
    if doc.document_type == models.DocumentType.RAPPORT_CEPHALO:
        from backend.services.cephalo_document_lock import verified_official_archive_bytes
        return Response(
            content=verified_official_archive_bytes(doc, db),
            media_type="application/pdf",
        )
    return _serve_protected_file(os.path.join(str(MEDIA_DIR), "archives"), rel_path)

@app.get("/api/static/documents/{rel_path:path}", include_in_schema=False)
async def serve_documents(
    rel_path: str,
    request: Request,
    current_user=Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    employer_id = current_user.get_employer_id()
    owned = _assert_media_tenant(
        db,
        employer_id,
        models.DocumentArchive,
        "file_path",
        rel_path,
        current_user,
        allow_missing=True,
    )
    # DEC-R2-01: a typed historical BILAN cannot bypass its dedicated
    # owner/admin R entitlement through a generic static documents URL.
    # Even its owner must use /api/documents/bilan/{id}/view.
    linked_bilans = db.query(models.DocumentArchive).filter(
        models.DocumentArchive.file_path == "static/documents/" + rel_path,
        models.DocumentArchive.document_type == models.DocumentType.BILAN,
    ).first()
    if linked_bilans is not None:
        raise HTTPException(status_code=403, detail="Lecture BILAN via route dédiée uniquement.")
    if not owned:
        from backend.services.document_preview_token import verify_document_preview_token

        preview_token = request.query_params.get("preview_token")
        if not verify_document_preview_token(preview_token, employer_id, rel_path):
            raise HTTPException(status_code=404, detail="Fichier non référencé")
    # Authorization and all ORM reads are complete. Do not hold the shared
    # request DB connection while FileResponse asynchronously streams bytes:
    # concurrent downloads must not exhaust the SQLCipher QueuePool.
    response = _serve_protected_file(os.path.join(str(MEDIA_DIR), "documents"), rel_path)
    db.close()
    return response

# Pièces jointes d'actes — AUTH, permission clinique et référence exacte.
@app.get("/api/static/uploads/actes/{filename}", include_in_schema=False)
async def serve_acte_attachment(
    filename: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    from backend.services.acte_attachment_access import authorize_attachment, legacy_attachment_path

    binding = authorize_attachment(db, current_user, filename)
    from backend.services.acte_attachment_storage import is_canonical, read_attachment
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if is_canonical(filename):
        content, mime = read_attachment(binding, filename)
        response = Response(content=content, media_type=mime, headers=headers)
    else:
        path = legacy_attachment_path(UPLOAD_DIR, filename)
        response = FileResponse(str(path), headers=headers)
    db.close()
    return response

# Branding cabinet (logos, en-têtes) — AUTH requise, pas de contrôle patient.
@app.get("/api/static/uploads/clinics/{rel_path:path}", include_in_schema=False)
@app.get("/static/uploads/clinics/{rel_path:path}", include_in_schema=False)
async def serve_clinic_asset(
    rel_path: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    config = (
        db.query(models.CabinetConfig)
        .filter(models.CabinetConfig.owner_id == current_user.get_employer_id())
        .first()
    )
    if config is None:
        raise HTTPException(status_code=404, detail="Cabinet non configuré")

    normalized = rel_path.replace("\\", "/").strip("/")
    parts = [part for part in normalized.split("/") if part]
    public_id = str(config.public_id or "").strip()
    if (
        not public_id
        or len(parts) < 2
        or parts[0] != public_id
        or any(part in {".", ".."} for part in parts)
    ):
        raise HTTPException(status_code=403, detail="Accès refusé")

    return _serve_protected_file(
        str(MEDIA_DIR / "clinics" / public_id),
        "/".join(parts[1:]),
    )

# --- SECURITE P0 : mounts StaticFiles publics supprimés ----------------------
# Tous les chemins patients (panoramic, radios, archives, documents, actes, clinics)
# sont couverts par des routes authentifiées ci-dessus.
# Tout chemin non couvert retourne 404 (comportement sûr par défaut).

# 2. Servage du Frontend React (SPA)
FRONTEND_DIST = AppPaths.get_static_dir()

if FRONTEND_DIST.exists():
    from fastapi.responses import FileResponse

    # Assets statiques (JS, CSS, images, sw.js, manifest.json…)
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="frontend_assets")

    # Fichiers à la racine du dist (sw.js, manifest.json, logo_gold.png…)
    _dist_root_files = {p.name for p in FRONTEND_DIST.iterdir() if p.is_file()}

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str, request: Request):
        if full_path.startswith("api/"):
            if not full_path.endswith("/"):
                from fastapi.responses import RedirectResponse
                return RedirectResponse(url=f"/{full_path}/", status_code=307)
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="API Route Not Found")
            
        # Fichier statique connu à la racine du dist → le servir directement
        if full_path in _dist_root_files:
            return FileResponse(str(FRONTEND_DIST / full_path))
        # Toute autre route SPA → index.html (React Router gère)
        return FileResponse(str(FRONTEND_DIST / "index.html"))

    logger.info(f"Frontend servit depuis : {FRONTEND_DIST}")
else:
    @app.get("/")
    def root():
        return {"status": "online", "message": "API Active (Frontend non trouve)"}
