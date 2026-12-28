"""Synthetic SQLCipher runtime only, not application startup."""
import os,secrets,sqlite3,tempfile,sys
from pathlib import Path
from sqlcipher3 import dbapi2
assert os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-ucrt-public-build-20261228" and os.environ.get("GITHUB_EVENT_NAME")=="push" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and os.environ.get("GITHUB_WORKFLOW_REF")=="lafabriquedapollon-cpu/DC_MVP-/.github/workflows/r12-public-first-start-build.yml@refs/heads/qa/r12-ucrt-public-build-20261228" and os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA") and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA")
with tempfile.TemporaryDirectory(prefix="dc-ucrt-cipher-",dir=os.environ["RUNNER_TEMP"]) as tmp:
    p=Path(tmp)/"synthetic.db"; key=secrets.token_hex(32)
    def connect(k):
        c=dbapi2.connect(str(p));c.execute("PRAGMA key = \"x'"+k+"'\"");return c
    c=connect(key)
    assert c.execute("PRAGMA cipher_version").fetchone()[0]
    c.execute("CREATE TABLE qa_marker (value TEXT NOT NULL)");c.execute("INSERT INTO qa_marker VALUES ('SYNTHETIC_QA')");c.commit();c.close()
    assert p.read_bytes()[:16]!=b"SQLite format 3\0"
    c=connect(key);assert c.execute("SELECT value FROM qa_marker").fetchone()==("SYNTHETIC_QA",)
    assert c.execute("PRAGMA integrity_check").fetchone()==("ok",);c.close()
    for driver,k in ((sqlite3,None),(dbapi2,secrets.token_hex(32))):
        c=driver.connect(str(p)) if k is None else connect(k)
        try:c.execute("SELECT value FROM qa_marker").fetchall()
        except Exception as e:
            assert isinstance(e,driver.DatabaseError)
        else:raise RuntimeError("CIPHER_REFUSAL_FAILED")
        finally:c.close()
print("UCRT_SQLCIPHER_SYNTHETIC_PASS",flush=True)
