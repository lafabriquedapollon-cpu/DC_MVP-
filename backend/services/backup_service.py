import hashlib
import json
import logging
import os
import shutil
import sqlite3
import stat
from tempfile import TemporaryDirectory
import subprocess
import uuid
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet

from backend.core.paths import AppPaths

logger = logging.getLogger(__name__)


class BackupService:
    @staticmethod
    def _load_existing_key() -> Fernet:
        """Read the original local key; restoration must never provision a key."""
        key_path = AppPaths.get_user_data_dir() / "backup.key"
        try:
            if not stat.S_ISREG(key_path.lstat().st_mode):
                raise RuntimeError("BACKUP_KEY_NOT_REGULAR")
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(key_path, flags)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise RuntimeError("BACKUP_KEY_NOT_REGULAR")
                key = stream.read(45)
            return Fernet(key)
        except FileNotFoundError:
            raise RuntimeError("BACKUP_KEY_MISSING") from None
        except (OSError, ValueError):
            raise RuntimeError("BACKUP_KEY_UNAVAILABLE_OR_INVALID") from None

    @staticmethod
    def _get_or_create_key() -> Fernet:
        data_dir = AppPaths.get_user_data_dir()
        key_path = data_dir / "backup.key"
        if os.path.lexists(key_path):
            return BackupService._load_existing_key()
        # Do not strand historical ciphertext by provisioning another key.
        backups = data_dir / "backups"
        if backups.exists() and any(backups.iterdir()):
            raise RuntimeError("BACKUP_KEY_MISSING_EXISTING_ARCHIVES")
        key = Fernet.generate_key()
        temp = data_dir / f".tmp_{uuid.uuid4().hex}_backup.key"
        try:
            with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
                stream.write(key)
                stream.flush()
                os.fsync(stream.fileno())
            # Never replace a concurrent or historical key.
            os.link(temp, key_path)
            return BackupService._load_existing_key()
        finally:
            if temp.exists():
                temp.unlink()

    @staticmethod
    def _verify_plain_sqlite(path: Path) -> None:
        conn = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
        try:
            if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RuntimeError("SQLite integrity_check failed")
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise RuntimeError("SQLite foreign_key_check failed")
        finally:
            conn.close()

    @staticmethod
    def _export_plain_snapshot(source_db: Path, temp_db: Path) -> None:
        src_conn = sqlite3.connect(source_db.absolute().as_uri() + "?mode=ro", uri=True)
        try:
            dst_conn = sqlite3.connect(str(temp_db))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        finally:
            src_conn.close()
        BackupService._verify_plain_sqlite(temp_db)

    @staticmethod
    def _encrypt_and_save(source_db: Path, target_enc: Path, cipher_suite: Fernet):
        # Kept for historical callers. Use a private scratch directory.
        with TemporaryDirectory(prefix=".tmp_backup_", dir=target_enc.parent) as scratch:
            temp_db = Path(scratch) / "snapshot.db"
            BackupService._export_plain_snapshot(source_db, temp_db)
            BackupService._encrypt_file_atomic(temp_db, target_enc, cipher_suite)
            BackupService._verify_published_snapshot(temp_db, target_enc, cipher_suite,
                                                     BackupService._verify_plain_sqlite)

    @staticmethod
    def _publish_ciphertext(payload: bytes, target: Path, cipher_suite: Fernet) -> None:
        temp_target = target.parent / f".tmp_{uuid.uuid4().hex}_{target.name}"
        try:
            encrypted = cipher_suite.encrypt(payload)
            with os.fdopen(os.open(temp_target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
                stream.write(encrypted)
                stream.flush()
                os.fsync(stream.fileno())
            if cipher_suite.decrypt(temp_target.read_bytes()) != payload:
                raise RuntimeError("BACKUP_CIPHERTEXT_READBACK_MISMATCH")
            # Hardlink publication is atomic no-clobber on supported local filesystems.
            # Unsupported filesystems fail closed, not a replace fallback.
            os.link(temp_target, target)
        finally:
            if temp_target.exists():
                temp_target.unlink()

    @staticmethod
    def _encrypt_file_atomic(source: Path, target: Path, cipher_suite: Fernet) -> None:
        BackupService._publish_ciphertext(source.read_bytes(), target, cipher_suite)

    @staticmethod
    def _verify_published_snapshot(source: Path, target: Path, cipher_suite: Fernet, verify) -> tuple[int, str]:
        # Authenticate bytes actually read back from the published archive, then
        # check the decrypted snapshot with its native database engine.
        ciphertext = target.read_bytes()
        plaintext = cipher_suite.decrypt(ciphertext)
        if plaintext != source.read_bytes():
            raise RuntimeError("BACKUP_PUBLISHED_SNAPSHOT_MISMATCH")
        with TemporaryDirectory(prefix=".tmp_readback_", dir=target.parent) as scratch:
            recovered = Path(scratch) / "verified.db"
            with os.fdopen(os.open(recovered, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
                stream.write(plaintext)
            verify(recovered)
        if target.read_bytes() != ciphertext:
            raise RuntimeError("BACKUP_CHANGED_DURING_VERIFICATION")
        return len(ciphertext), hashlib.sha256(ciphertext).hexdigest()

    @staticmethod
    def _detect_engine() -> tuple[str, str]:
        from backend.database import engine as active_engine
        return active_engine.dialect.name, active_engine.driver

    @staticmethod
    def _backup_postgres(backups_dir: Path, timestamp: str) -> dict:
        from backend.config import settings
        from backend.scripts.backup_db import find_pg_binary, _parse_postgres_url, get_cipher
        status = {"engine": "postgresql", "status": "FAILED", "backup_filename": None, "size_bytes": 0, "checksum": None, "error_code": None, "error_message": None}
        try:
            user, password, host, port, dbname = _parse_postgres_url(settings.DATABASE_URL)
        except Exception as exc:
            status.update(error_code="URL_PARSE_ERROR", error_message="Impossible d'interpréter DATABASE_URL")
            logger.error("Backup Postgres : échec parsing DATABASE_URL (%s).", type(exc).__name__)
            return status
        env = os.environ.copy()
        env["PGPASSWORD"] = password
        cmd = [find_pg_binary("pg_dump"), "-U", user, "-h", host]
        if port:
            cmd += ["-p", port]
        cmd += ["-d", dbname, "-F", "p", "--clean"]
        try:
            process = subprocess.run(cmd, env=env, capture_output=True, check=False)
        except FileNotFoundError:
            status.update(error_code="PG_DUMP_NOT_FOUND", error_message="pg_dump introuvable sur ce système")
            return status
        if process.returncode != 0:
            status.update(error_code="PG_DUMP_FAILED", error_message=f"pg_dump a échoué (code {process.returncode})")
            return status
        if not process.stdout:
            status.update(error_code="EMPTY_DUMP", error_message="pg_dump a produit une sortie vide")
            return status
        try:
            cipher = get_cipher()
            encrypted_data = cipher.encrypt(process.stdout)
        except SystemExit:
            status.update(error_code="MISSING_MASTER_KEY", error_message="CABINET_MASTER_KEY_HEX manquant")
            return status
        except Exception as exc:
            status.update(error_code="ENCRYPTION_FAILED", error_message="Échec du chiffrement")
            logger.error("Backup Postgres : échec chiffrement (%s).", type(exc).__name__)
            return status
        if not encrypted_data:
            status.update(error_code="EMPTY_ENCRYPTED_OUTPUT", error_message="Sortie chiffrée vide")
            return status
        final_name = f"db_backup_{timestamp}.sql.enc"
        final_path = backups_dir / final_name
        temp_path = backups_dir / f".tmp_{uuid.uuid4().hex}_{final_name}"
        try:
            temp_path.write_bytes(encrypted_data)
            if cipher.decrypt(temp_path.read_bytes()) != process.stdout:
                raise RuntimeError("PostgreSQL ciphertext readback mismatch")
            # An existing point must never be overwritten by a second run.
            # Local same-volume hardlink publication is atomic and no-clobber.
            os.link(temp_path, final_path)
            published = final_path.read_bytes()
            if cipher.decrypt(published) != process.stdout:
                raise RuntimeError("PostgreSQL published ciphertext mismatch")
        except Exception as exc:
            status.update(error_code="WRITE_FAILED", error_message="Échec écriture du fichier de backup")
            logger.error("Backup Postgres : échec écriture (%s).", type(exc).__name__)
            return status
        finally:
            if temp_path.exists():
                temp_path.unlink()
        status.update(status="UNVERIFIED", backup_filename=final_name, size_bytes=len(published),
                      checksum=hashlib.sha256(published).hexdigest(), backup_scope="DATABASE_ONLY",
                      database_verified=False, media_pair_verified=False, cabinet_backup_verified=False,
                      error_code="POSTGRES_NATIVE_RESTORE_NOT_QUALIFIED")
        return status

    @staticmethod
    def _sqlcipher_passphrase(active_engine) -> str:
        password = getattr(active_engine.url, "password", None)
        if password:
            return str(password)
        # A SQLCipher file must not be exported using the development-only
        # default passphrase when no storage/authentication key was provided.
        # Preserve the exact legacy key whenever it is explicitly configured.
        if not any(os.getenv(name) for name in (
            "SQLCIPHER_KEY_HEX", "CABINET_MASTER_KEY_HEX", "SECRET_KEY"
        )):
            raise RuntimeError("SQLCipher key unavailable")
        from backend.core.key_material import sqlcipher_passphrase
        configured = sqlcipher_passphrase()
        if configured:
            return configured
        raise RuntimeError("SQLCipher key unavailable")

    @staticmethod
    def _verify_sqlcipher_file(db_path: Path, passphrase: str, *, require_referential_integrity: bool = True) -> None:
        try:
            from sqlcipher3 import dbapi2 as sqlcipher
        except ImportError as exc:
            raise RuntimeError("sqlcipher3 unavailable") from exc
        conn = sqlcipher.connect(str(db_path))
        try:
            safe_key = passphrase.replace("'", "''")
            conn.execute(f"PRAGMA key = '{safe_key}'")
            rows = conn.execute("PRAGMA integrity_check").fetchall()
            if len(rows) != 1 or str(rows[0][0]).lower() != "ok":
                raise RuntimeError("SQLCipher integrity_check failed")
            if require_referential_integrity and conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise RuntimeError("SQLCipher foreign_key_check failed")
        finally:
            conn.close()

    @staticmethod
    def _export_sqlcipher_snapshot(source_db: Path, snapshot_db: Path, passphrase: str) -> None:
        try:
            from sqlcipher3 import dbapi2 as sqlcipher
        except ImportError as exc:
            raise RuntimeError("sqlcipher3 unavailable") from exc
        if os.path.lexists(snapshot_db):
            raise RuntimeError("BACKUP_SNAPSHOT_TARGET_EXISTS")
        source = sqlcipher.connect(str(source_db))
        attached = False
        try:
            safe_key = passphrase.replace("'", "''")
            safe_target = str(snapshot_db).replace("'", "''")
            source.execute(f"PRAGMA key = '{safe_key}'")
            source.execute("SELECT count(*) FROM sqlite_master").fetchone()
            source.execute(f"ATTACH DATABASE '{safe_target}' AS backup KEY '{safe_key}'")
            attached = True
            source.execute("SELECT sqlcipher_export('backup')")
            source.commit()
            source.execute("DETACH DATABASE backup")
            attached = False
        finally:
            if attached:
                try:
                    source.execute("DETACH DATABASE backup")
                except Exception:
                    pass
            source.close()
        if not snapshot_db.exists() or snapshot_db.stat().st_size == 0:
            raise RuntimeError("SQLCipher export produced no snapshot")
        BackupService._verify_sqlcipher_file(snapshot_db, passphrase)

    @staticmethod
    def _backup_sqlite_family(backups_dir: Path, timestamp: str, driver: str) -> dict:
        status = {"engine": "sqlite", "status": "FAILED", "backup_filename": None, "size_bytes": 0, "checksum": None, "error_code": None, "error_message": None}
        try:
            from backend.database import engine as active_engine
            db_path_str = active_engine.url.database
        except Exception as exc:
            status.update(error_code="ENGINE_INTROSPECTION_FAILED", error_message="Impossible de déterminer le fichier SQLite actif")
            logger.error("Backup SQLite : introspection engine échouée (%s).", type(exc).__name__)
            return status
        if not db_path_str or db_path_str == ":memory:":
            if driver == "pysqlcipher":
                # Unit-test/dev memory databases have no restorable file snapshot.
                # Keep the historical status so legacy tests remain meaningful;
                # real on-disk SQLCipher databases take the supported path below.
                status.update(status="SKIPPED_UNSUPPORTED_ENGINE", error_code="SQLCIPHER_AUTO_BACKUP_UNSUPPORTED", error_message="SQLCipher automatic backup unsupported")
            else:
                status.update(status="SKIPPED_UNSUPPORTED_ENGINE", error_code="IN_MEMORY_DB", error_message="Base SQLite en mémoire, rien à sauvegarder")
            return status
        db_path = Path(db_path_str)
        if not db_path.exists():
            status.update(error_code="SOURCE_NOT_FOUND", error_message="Fichier SQLite introuvable")
            return status
        final_name = f"db_backup_{timestamp}.db.enc"
        final_path = backups_dir / final_name
        status.update(backup_scope="DATABASE_ONLY", database_verified=False,
                      media_pair_verified=False, cabinet_backup_verified=False)
        if os.path.lexists(final_path):
            status.update(error_code="BACKUP_POINT_EXISTS", error_message="Point de sauvegarde déjà présent")
            return status
        try:
            cipher = BackupService._get_or_create_key()
            with TemporaryDirectory(prefix=".tmp_snapshot_", dir=backups_dir) as scratch:
                snapshot = Path(scratch) / "snapshot.db"
                if driver == "pysqlcipher":
                    passphrase = BackupService._sqlcipher_passphrase(active_engine)
                    BackupService._export_sqlcipher_snapshot(db_path, snapshot, passphrase)
                    verify = lambda path: BackupService._verify_sqlcipher_file(path, passphrase)
                else:
                    BackupService._export_plain_snapshot(db_path, snapshot)
                    verify = BackupService._verify_plain_sqlite
                BackupService._encrypt_file_atomic(snapshot, final_path, cipher)
                size, checksum = BackupService._verify_published_snapshot(snapshot, final_path, cipher, verify)
            status.update(status="SUCCESS", backup_filename=final_name, size_bytes=size,
                          checksum=checksum, database_verified=True)
        except Exception as exc:
            # Never delete or overwrite an archive (including an unverified
            # publication). FAILED is not a certified recovery point.
            status.update(error_code="DB_BACKUP_VERIFICATION_FAILED",
                          error_message="Sauvegarde DB non vérifiée")
            logger.error("Backup DB refusé (%s).", type(exc).__name__)
        return status

    @staticmethod
    def _persist_status(backups_dir: Path, status: dict) -> None:
        try:
            (backups_dir / "last_backup_status.json").write_text(json.dumps(status, indent=2, default=str), encoding="utf-8")
        except Exception as exc:
            logger.warning("Impossible d'écrire le statut de backup : %s", type(exc).__name__)

    @staticmethod
    def backup_active_database() -> dict:
        if os.environ.get("DC_R33_BOUNDARY_LAB")=="1":
            from backend.services.backup_runtime_boundary_lab import require_capture_owner
            require_capture_owner()
            if os.environ.get("DC_R28_PRESERVATION_LAB")!="1":
                raise RuntimeError("R33_PRESERVATION_REQUIRED")
        # R27 opt-in synthetic rehearsal only. A refused pair never falls back
        # to a DB-only success. Normal product behavior is unchanged.
        if os.environ.get("DC_R27_PAIR_LAB") == "1" or os.environ.get("DC_R28_PRESERVATION_LAB") == "1":
            from backend.services.backup_entry_pair_lab import capture
            return capture()
        started_at = datetime.utcnow().isoformat() + "Z"
        backups_dir = AppPaths.get_user_data_dir() / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            dialect_name, driver = BackupService._detect_engine()
        except Exception as exc:
            result = {"engine": "unknown", "status": "SKIPPED_UNSUPPORTED_ENGINE", "backup_filename": None, "size_bytes": 0, "checksum": None, "error_code": "ENGINE_DETECTION_FAILED", "error_message": "Impossible de déterminer le moteur actif"}
            logger.error("Backup automatique : détection moteur échouée (%s).", type(exc).__name__)
            result["started_at"] = started_at
            result["completed_at"] = datetime.utcnow().isoformat() + "Z"
            BackupService._persist_status(backups_dir, result)
            return result
        if dialect_name == "postgresql":
            result = BackupService._backup_postgres(backups_dir, timestamp)
        elif dialect_name == "sqlite":
            result = BackupService._backup_sqlite_family(backups_dir, timestamp, driver)
        else:
            result = {"engine": dialect_name, "status": "SKIPPED_UNSUPPORTED_ENGINE", "backup_filename": None, "size_bytes": 0, "checksum": None, "error_code": "UNSUPPORTED_ENGINE", "error_message": f"Moteur non supporté : {dialect_name}"}
        result.setdefault("backup_scope", "DATABASE_ONLY")
        result.setdefault("database_verified", False)
        result.setdefault("media_pair_verified", False)
        result.setdefault("cabinet_backup_verified", False)
        result["started_at"] = started_at
        result["completed_at"] = datetime.utcnow().isoformat() + "Z"
        # Retention is non-destructive by default. No automatic purge.
        BackupService._persist_status(backups_dir, result)
        return result

    @staticmethod
    def run_daily_backup():
        try:
            return BackupService.backup_active_database()["status"] == "SUCCESS"
        except Exception as exc:
            logger.error("Erreur inattendue lors de la sauvegarde automatique : %s", type(exc).__name__)
            return False

    @staticmethod
    def restore_backup(enc_file: Path, restore_db: Path, *, verify_sqlcipher: bool = False, passphrase: str | None = None):
        cipher_suite = BackupService._load_existing_key()
        if not enc_file.exists():
            raise FileNotFoundError(f"Fichier chiffré introuvable : {enc_file}")
        decrypted_data = cipher_suite.decrypt(enc_file.read_bytes())
        temp_restore = restore_db.parent / f".tmp_{uuid.uuid4().hex}_{restore_db.name}"
        try:
            temp_restore.write_bytes(decrypted_data)
            if verify_sqlcipher:
                if not passphrase:
                    raise RuntimeError("SQLCipher passphrase required for verification")
                BackupService._verify_sqlcipher_file(temp_restore, passphrase)
            else:
                environment = os.getenv("ENVIRONMENT", "development").strip().lower()
                if environment in {"cabinet", "production"} or "rehearsal" in environment:
                    raise RuntimeError("SQLCipher verification required before restore")
                conn = sqlite3.connect(temp_restore.absolute().as_uri() + "?mode=ro", uri=True)
                try:
                    if conn.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                        raise RuntimeError("SQLite integrity_check failed")
                    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                        raise RuntimeError("SQLite foreign_key_check failed")
                finally:
                    conn.close()
            if any(Path(str(restore_db) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
                raise RuntimeError("Restore target has SQLite sidecars; offline guided restore required")
            os.replace(temp_restore, restore_db)
        finally:
            if temp_restore.exists():
                temp_restore.unlink()
        logger.info("Restauration réussie vers %s", restore_db)

    @staticmethod
    def _cleanup_old_backups(backups_dir: Path, prefix: str, keep: int = 7):
        # Historical entry point: intentionally non-destructive until an explicit
        # retention policy and recovery-point proof are qualified.
        logger.info("Purge automatique désactivée.")


backup_service = BackupService()
