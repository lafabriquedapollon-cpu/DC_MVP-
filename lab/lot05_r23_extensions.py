"""Independent narrow LAB relation oracle and rollback checks, never admission."""
import shutil
from contextlib import closing
from pathlib import Path
from lab.lot05_r23_ef import need,mark

def check_queries(c,queries):
    for label,sql in queries.items():
        if c.execute(sql).fetchone() is not None:
            raise ValueError(label)

def negative_cases(root,restored,key,relations,cases,label,protected=()):
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    with pair._scratch_directory(prefix=".r23-extension-negative-",dir=root) as tmp:
        path=Path(tmp)/"negative.db"
        shutil.copyfile(restored,path)
        before=offline.inventory(path,key,check_scope=False)
        with closing(pair._open_db(path,key)) as c:
            c.execute("PRAGMA foreign_keys=ON")
            relations(c)
            for sql,args,expected in cases:
                c.execute("BEGIN IMMEDIATE")
                try:
                    need(c.execute(sql,args).rowcount==1 and c.execute("PRAGMA foreign_key_check").fetchone() is None,"EXT_NEGATIVE_FIXTURE")
                    try:
                        relations(c)
                    except ValueError as exc:
                        need(str(exc)==expected,"EXT_NEGATIVE_REASON")
                    else:
                        raise AssertionError("R23_EXT_NEGATIVE_ACCEPTED")
                finally:
                    c.rollback()
                relations(c)
            for table,column in protected:
                for sql in (f"UPDATE {table} SET {column}={column}",f"DELETE FROM {table}"):
                    c.execute("BEGIN IMMEDIATE")
                    try:
                        try:
                            c.execute(sql)
                        except Exception as exc:
                            need("DC_PRINT_AUDIT_APPEND_ONLY" in str(exc),"PRINT_GUARD_REASON")
                        else:
                            raise AssertionError("R23_PRINT_MUTATION_ACCEPTED")
                    finally:
                        c.rollback()
                relations(c)
        need(offline.inventory(path,key,check_scope=False)==before,"EXT_ROLLBACK")
    mark(label)
