"""V1.5-05.1: inspect explicitly staged OFFLINE SQL copies, never import data.

The .sql adapter only inventories common CREATE TABLE DDL; it never executes SQL.
A successful inventory is NOT a migration dry-run, mapping or import approval.
"""
from __future__ import annotations

import hashlib
import os
import stat
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path



class UnsafeSource(ValueError):
    """Non-PHI error code for refused inputs."""


@dataclass(frozen=True)
class ColumnInventory:
    name: str
    declared_type: str
    not_null: bool | None = None
    primary_key: bool | None = None


@dataclass(frozen=True)
class TableInventory:
    source_name: str
    columns: tuple[ColumnInventory, ...]


@dataclass(frozen=True)
class InspectionReport:
    dialect_declared: str
    source_format: str
    sha256: str
    file_size_bytes: int
    tables: tuple[TableInventory, ...]
    warnings: tuple[str, ...]
    row_counts: None = None
    mapping_approved: bool = False
    dry_run_completed: bool = False
    import_permitted: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


_DIALECTS = {"postgresql", "mysql", "mariadb", "sqlite"}
_ENCODINGS = {"utf-8", "utf-8-sig", "latin-1", "cp1252"}
_MAX_BYTES = 32 * 1024 * 1024
_MAX_TABLES = 512
_MAX_COLUMNS = 512
_SQLITE_EXT = {".db", ".sqlite", ".sqlite3"}
_IDENT = r'(?:"(?:[^"]|"")*"|__BACKTICK__(?:[^__BACKTICK__]|__BACKTICK____BACKTICK__)*__BACKTICK__|[A-Za-z_][\w$]*)'
_IDENT = _IDENT.replace("__BACKTICK__", chr(96))
_CREATE = re.compile(r"^CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?", re.I)
_NAME = re.compile(rf"^({_IDENT})(?:\s*\.\s*({_IDENT}))?")
_COL = re.compile(rf"^({_IDENT})\s+(.+)$", re.S)
_CONSTRAINT = re.compile(r"^(?:CONSTRAINT\s+\S+\s+)?(?:PRIMARY\s+KEY|FOREIGN\s+KEY|UNIQUE|CHECK|KEY|INDEX|EXCLUDE)\b", re.I)


# Only a bounded, non-sensitive type token is exported. Full DDL may include
# patient-identifying DEFAULT strings and MUST NOT leave the offline staging area.
# Unknown/vendor types are refused until an explicit dialect adapter is built.
_TYPE = re.compile(
    r"^(?:DOUBLE\s+PRECISION|TIMESTAMP(?:\s+WITH(?:OUT)?\s+TIME\s+ZONE)?|"
    r"CHARACTER(?:\s+VARYING)?|VARCHAR|CHAR|DECIMAL|NUMERIC|"
    r"SMALLINT|BIGINT|INTEGER|INT|TINYINT|MEDIUMINT|SERIAL|BIGSERIAL|"
    r"BOOLEAN|BOOL|TEXT|TINYTEXT|MEDIUMTEXT|LONGTEXT|"
    r"REAL|FLOAT|DATE|DATETIME|TIMESTAMPTZ|BLOB|BYTEA|UUID|"
    r"JSONB|JSON|VARBINARY|BINARY)"
    r"\b(?:\s*\(\s*\d{1,5}(?:\s*,\s*\d{1,5})?\s*\))?",
    re.I,
)


def _copy_path(path: Path, root: Path, attested_offline_copy: bool) -> tuple[Path, int]:
    if attested_offline_copy is not True:
        raise UnsafeSource("OFFLINE_COPY_ATTESTATION_REQUIRED")
    # Reject symlinks in every provided path component, not only the final file.
    for component in (root, *root.parents, path, *path.parents):
        if component.is_symlink() or (hasattr(component, "is_junction") and component.is_junction()):
            raise UnsafeSource("SYMLINK_FORBIDDEN")
    try:
        base, resolved = root.resolve(strict=True), path.resolve(strict=True)
    except OSError as exc:
        raise UnsafeSource("STAGED_FILE_UNAVAILABLE") from exc
    if resolved == base or base not in resolved.parents or not resolved.is_file():
        raise UnsafeSource("OUTSIDE_STAGING_ROOT")
    # An intermediate symlink is unsafe, even when it happens to resolve inside staging.
    relative = resolved.relative_to(base)
    cursor = base
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise UnsafeSource("SYMLINK_FORBIDDEN")
    metadata = resolved.stat()
    # A hardlink inside staging can alias an original living outside staging.
    if metadata.st_nlink != 1:
        raise UnsafeSource("HARDLINK_SOURCE_FORBIDDEN")
    size = metadata.st_size
    if not 0 < size <= _MAX_BYTES:
        raise UnsafeSource("INPUT_SIZE_UNSUPPORTED")
    return resolved, size


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# A deliberately narrow common scalar vocabulary, not a general SQL parser.
_COMMON_TYPES = frozenset("SMALLINT BIGINT INTEGER INT BOOLEAN BOOL TEXT REAL FLOAT DATE DECIMAL NUMERIC VARCHAR CHAR".split())
_VENDOR_TYPES = {
    "postgresql": frozenset({"DOUBLE PRECISION","TIMESTAMP","TIMESTAMP WITH TIME ZONE","TIMESTAMP WITHOUT TIME ZONE","TIMESTAMPTZ","CHARACTER","CHARACTER VARYING","SERIAL","BIGSERIAL","BYTEA","UUID","JSON","JSONB"}),
    "mysql": frozenset("TINYINT MEDIUMINT TINYTEXT MEDIUMTEXT LONGTEXT DATETIME TIMESTAMP BLOB JSON VARBINARY BINARY".split()) | {"DOUBLE PRECISION"},
    "mariadb": frozenset("TINYINT MEDIUMINT TINYTEXT MEDIUMTEXT LONGTEXT DATETIME TIMESTAMP BLOB JSON VARBINARY BINARY".split()) | {"DOUBLE PRECISION"},
    "sqlite": frozenset({"BLOB","DATETIME","TIMESTAMP","DOUBLE PRECISION"}),
}
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}\Z")
_SIMPLE_DEFAULT = r"(?:NULL|TRUE|FALSE|CURRENT_TIMESTAMP|[+-]?\d+(?:\.\d+)?|'(?:[^']|'')*')"
_SUFFIX = re.compile(r"(?:\s+(?:NOT\s+NULL|NULL|PRIMARY\s+KEY|UNIQUE|DEFAULT\s+" + _SIMPLE_DEFAULT + r"))*\s*\Z", re.I)


def _identifier(raw: str, dialect: str) -> str:
    quoted = raw.startswith(('"', chr(96)))
    if raw.startswith(chr(96)) and dialect not in {"mysql", "mariadb"}:
        raise UnsafeSource("DIALECT_IDENTIFIER_UNSUPPORTED")
    if raw.startswith('"') and dialect in {"mysql", "mariadb"}:
        raise UnsafeSource("DIALECT_IDENTIFIER_UNSUPPORTED")
    name = _unquote(raw)
    if not _IDENTIFIER.fullmatch(name):
        raise UnsafeSource("IDENTIFIER_OUTSIDE_SAFE_SUBSET")
    if dialect == "postgresql" and not quoted:
        return name.lower()
    return name


def _declared_type(declaration: str, dialect: str, *, sqlite_metadata=False) -> str:
    if len(declaration) > 8192:
        raise UnsafeSource("COLUMN_DECLARATION_TOO_LARGE")
    match = _TYPE.match(declaration.strip())
    if match is None:
        raise UnsafeSource("UNSUPPORTED_COLUMN_TYPE")
    token = re.sub(r"\s+", " ", match.group(0).strip()).upper()
    token = re.sub(r"\s*([(),])\s*", r"\1", token)
    base = token.split("(", 1)[0]
    if base not in _COMMON_TYPES | _VENDOR_TYPES[dialect]:
        raise UnsafeSource("DIALECT_TYPE_UNSUPPORTED")
    if "(" in token:
        if base not in {"VARCHAR","CHAR","CHARACTER","CHARACTER VARYING","DECIMAL","NUMERIC","FLOAT","BINARY","VARBINARY"}:
            raise UnsafeSource("TYPE_PARAMETERS_UNSUPPORTED")
        args = [int(v) for v in token.split("(",1)[1][:-1].split(",")]
        if args[0] < 1 or (len(args)==2 and (base not in {"DECIMAL","NUMERIC"} or args[1]>args[0])):
            raise UnsafeSource("TYPE_PARAMETERS_UNSUPPORTED")
    rest = declaration.strip()[match.end():]
    if sqlite_metadata:
        if rest.strip():
            raise UnsafeSource("UNSUPPORTED_SQLITE_DECLARED_TYPE")
        return token
    unsigned = re.match(r"\s+UNSIGNED\b", rest, re.I)
    if unsigned:
        if dialect not in {"mysql","mariadb"} or base not in {"INT","INTEGER","SMALLINT","BIGINT","TINYINT","MEDIUMINT","DECIMAL","NUMERIC","FLOAT","DOUBLE PRECISION"}:
            raise UnsafeSource("DIALECT_TYPE_UNSUPPORTED")
        token += " UNSIGNED"
        rest = rest[unsigned.end():]
    if not _SUFFIX.fullmatch(rest):
        raise UnsafeSource("UNSUPPORTED_COLUMN_TYPE_SUFFIX")
    return token


def _sqlite(data: bytes) -> tuple[TableInventory, ...]:
    try:
        with closing(sqlite3.connect(":memory:")) as connection:
            if not hasattr(connection, "deserialize"):
                raise UnsafeSource("SQLITE_SNAPSHOT_UNSUPPORTED")
            connection.deserialize(data)
            connection.execute("PRAGMA query_only=ON")
            connection.execute("PRAGMA trusted_schema=OFF")
            connection.set_progress_handler(lambda: 1, 1000000)
            # Reject virtual/shadow tables before opening their metadata.
            listing = connection.execute("PRAGMA table_list").fetchall()
            if not listing or any(row[2] not in {"table","view"} for row in listing):
                raise UnsafeSource("SQLITE_VIRTUAL_TABLE_UNSUPPORTED")
            names = sorted(row[1] for row in listing if row[0]=="main" and row[2]=="table" and not row[1].startswith("sqlite_"))
            if not names or len(names) > _MAX_TABLES:
                raise UnsafeSource("SCHEMA_SIZE_UNSUPPORTED")
            tables = []
            for name in names:
                if not _IDENTIFIER.fullmatch(name):
                    raise UnsafeSource("IDENTIFIER_OUTSIDE_SAFE_SUBSET")
                columns = connection.execute("SELECT name,type,\"notnull\",pk,hidden FROM pragma_table_xinfo(?)", (name,)).fetchall()
                if not columns or len(columns) > _MAX_COLUMNS:
                    raise UnsafeSource("SCHEMA_SIZE_UNSUPPORTED")
                if any(not _IDENTIFIER.fullmatch(c[0]) or c[4] != 0 for c in columns):
                    raise UnsafeSource("SQLITE_COLUMN_UNSUPPORTED")
                tables.append(TableInventory(name, tuple(
                    ColumnInventory(c[0], _declared_type(c[1], "sqlite", sqlite_metadata=True), bool(c[2]), bool(c[3]))
                    for c in columns
                )))
            return tuple(tables)
    except sqlite3.DatabaseError:
        raise UnsafeSource("INVALID_SQLITE_COPY") from None


def _state(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _bounded_read(fd, size):
    os.lseek(fd, 0, os.SEEK_SET)
    data = bytearray()
    while len(data) <= size:
        chunk = os.read(fd, min(65536, size + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
    if len(data) != size:
        raise UnsafeSource("SOURCE_CHANGED_DURING_INSPECTION")
    return bytes(data)


def _stable_snapshot(path: Path, root: Path, attested: bool, sqlite_copy: bool) -> bytes:
    if ".." in path.parts or ".." in root.parts:
        raise UnsafeSource("AMBIGUOUS_SOURCE_PATH")
    source, size = _copy_path(path, root, attested)
    if source != path.absolute() or root.resolve(strict=True) != root.absolute():
        raise UnsafeSource("AMBIGUOUS_SOURCE_PATH")
    initial = _state(source.stat())
    def sidecars():
        if sqlite_copy and any(os.path.lexists(str(source)+suffix) for suffix in ("-wal","-shm","-journal")):
            raise UnsafeSource("SQLITE_SIDECAR_REQUIRES_COLD_COPY")
    sidecars()
    try:
        if os.name == "nt":
            # Reuse native pinned-file reader: fixed drive, no reparse points,
            # exclusive file sharing, double byte verification.
            from .document_issue_windows_filesystem_v15 import read_verified_asset
            data, _ = read_verified_asset(root.absolute(), path.absolute(), limit=_MAX_BYTES)
            if len(data) != size:
                raise UnsafeSource("SOURCE_CHANGED_DURING_INSPECTION")
        elif os.name == "posix" and hasattr(os, "O_NOFOLLOW") and os.open in os.supports_dir_fd:
            # Pin each ancestor from filesystem root, never reopen source by path.
            dirs = []
            fd = None
            try:
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                dirs.append(os.open(source.anchor, flags))
                for name in source.parts[1:-1]:
                    dirs.append(os.open(name, flags, dir_fd=dirs[-1]))
                fd = os.open(source.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dirs[-1])
                st = os.fstat(fd)
                before = _state(st)
                if before != initial or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size != size:
                    raise UnsafeSource("UNSAFE_SOURCE_HANDLE")
                def verify():
                    if _state(os.fstat(fd)) != before or _state(os.stat(source.name, dir_fd=dirs[-1], follow_symlinks=False)) != before:
                        raise UnsafeSource("SOURCE_CHANGED_DURING_INSPECTION")
                    for i, name in enumerate(source.parts[1:-1],1):
                        current = os.stat(name, dir_fd=dirs[i-1], follow_symlinks=False)
                        pinned = os.fstat(dirs[i])
                        if not stat.S_ISDIR(current.st_mode) or (current.st_dev,current.st_ino)!=(pinned.st_dev,pinned.st_ino):
                            raise UnsafeSource("SOURCE_CHANGED_DURING_INSPECTION")
                    if sqlite_copy:
                        for suffix in ("-wal","-shm","-journal"):
                            try:
                                os.stat(source.name+suffix,dir_fd=dirs[-1],follow_symlinks=False)
                            except FileNotFoundError:
                                continue
                            raise UnsafeSource("SQLITE_SIDECAR_REQUIRES_COLD_COPY")
                verify()
                data = _bounded_read(fd,size)
                verify()
                if _bounded_read(fd,size) != data:
                    raise UnsafeSource("SOURCE_CHANGED_DURING_INSPECTION")
                verify()
            finally:
                if fd is not None:
                    os.close(fd)
                for handle in reversed(dirs):
                    os.close(handle)
        else:
            raise UnsafeSource("PINNED_READER_UNSUPPORTED")
    except UnsafeSource:
        raise
    except (OSError, ValueError, RuntimeError):
        raise UnsafeSource("STAGED_FILE_UNAVAILABLE_OR_CHANGED") from None
    sidecars()
    try:
        if _state(source.stat()) != initial:
            raise UnsafeSource("SOURCE_CHANGED_DURING_INSPECTION")
    except OSError:
        raise UnsafeSource("STAGED_FILE_UNAVAILABLE_OR_CHANGED") from None
    return data


def _unquote(s: str) -> str:
    if s.startswith('"'):
        return s[1:-1].replace('""', '"')
    if s.startswith(chr(96)):
        return s[1:-1].replace(chr(96) * 2, chr(96))
    return s


def _split(text: str, delimiter: str) -> list[str]:
    """Non-executing lexical separator honoring quotes/comments/nested parentheses."""
    output, current = [], []
    depth = 0
    quote = None
    mode = "plain"
    i = 0
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if mode == "line":
            if ch == "\n":
                mode = "plain"
                current.append(" ")
            i += 1
            continue
        if mode == "block":
            if ch == "*" and nxt == "/":
                mode = "plain"
                i += 2
            else:
                i += 1
            continue
        if quote:
            current.append(ch)
            if ch == quote:
                if nxt == ch:
                    current.append(nxt)
                    i += 2
                    continue
                quote = None
            elif quote == "'" and ch == "\\" and nxt:
                current.append(nxt)
                i += 2
                continue
            i += 1
            continue
        if ch == "-" and nxt == "-" and (i + 2 == len(text) or text[i + 2].isspace()):
            mode = "line"
            i += 2
            continue
        if ch == "/" and nxt == "*":
            mode = "block"
            i += 2
            continue
        if ch == "#" and delimiter == ";":
            mode = "line"
            i += 1
            continue
        if ch in ("'", '"', chr(96)):
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise UnsafeSource("AMBIGUOUS_PARENS")
        elif ch == delimiter and depth == 0:
            piece = "".join(current).strip()
            if piece:
                output.append(piece)
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    if quote or mode == "block" or depth != 0:
        raise UnsafeSource("AMBIGUOUS_SQL_LEXING")
    tail = "".join(current).strip()
    if tail:
        output.append(tail)
    return output


def _table_body(ddl: str, dialect: str) -> tuple[str, str]:
    name = _NAME.match(ddl)
    if not name:
        raise UnsafeSource("UNSUPPORTED_TABLE_IDENTIFIER")
    table = ".".join(_identifier(p, dialect) for p in name.groups() if p is not None)
    remainder = ddl[name.end():].lstrip()
    if not remainder.startswith("("):
        raise UnsafeSource("UNSUPPORTED_TABLE_DDL")
    # Obtain balanced body without treating delimiters inside nested type args as columns.
    # A malformed or complex quoted expression is refused, not guessed.
    depth, quote = 0, None
    for idx, ch in enumerate(remainder):
        if quote:
            if ch == quote and (idx == 0 or remainder[idx - 1] != "\\"):
                quote = None
        elif ch in ("'", '"', chr(96)):
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                if remainder[idx + 1:].strip():
                    raise UnsafeSource("UNSUPPORTED_TABLE_OPTIONS")
                return table, remainder[1:idx]
    raise UnsafeSource("UNSUPPORTED_TABLE_DDL")


def _sql(text: str, dialect: str) -> tuple[tuple[TableInventory, ...], tuple[str, ...]]:
    # Refuse ambiguous quoting/comment modes instead of guessing SQL session settings.
    if "\\" in text or re.search(r"\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$|/\*!|/\*M!|#|/\*[^*]*?/\*", text, re.I):
        raise UnsafeSource("UNSUPPORTED_SQL_LEXICAL_MODE")
    tables = []
    used = set()
    unrelated = False
    for statement in _split(text, ";"):
        create = _CREATE.match(statement)
        if not create:
            # Only explicit row-data INSERT can be skipped; ALTER, SET,
            # COPY, routines, etc. could change schema or lexical semantics.
            if not re.match(r"^INSERT\s+INTO\b", statement, re.I):
                raise UnsafeSource("UNSUPPORTED_SQL_STATEMENT")
            unrelated = True
            continue
        table, body = _table_body(statement[create.end():].lstrip(), dialect)
        columns = []
        for item in _split(body, ","):
            if len(item) > 8192:
                raise UnsafeSource("COLUMN_DECLARATION_TOO_LARGE")
            if _CONSTRAINT.match(item):
                # Do not infer relations; only recognize the common explicit
                # constraint forms. Contents are never returned to callers.
                if not re.match(r"^(?:CONSTRAINT\s+[A-Za-z_][A-Za-z0-9_]*\s+)?(?:PRIMARY\s+KEY|FOREIGN\s+KEY|UNIQUE|CHECK)\s*\(", item, re.I):
                    raise UnsafeSource("UNSUPPORTED_TABLE_CONSTRAINT")
                continue
            col = _COL.match(item)
            if not col:
                raise UnsafeSource("UNSUPPORTED_COLUMN")
            columns.append(ColumnInventory(_identifier(col.group(1), dialect), _declared_type(col.group(2), dialect)))
        if not columns or len(columns)>_MAX_COLUMNS or len(tables)>=_MAX_TABLES:
            raise UnsafeSource("SCHEMA_SIZE_UNSUPPORTED")
        # Downstream mapper is case-insensitive, so refuse case-only collisions
        # even when quoted identifiers would be distinct in the source dialect.
        key = table.casefold()
        if key in used or len({c.name.casefold() for c in columns}) != len(columns):
            raise UnsafeSource("DUPLICATE_SCHEMA_IDENTITY")
        used.add(key)
        tables.append(TableInventory(table,tuple(columns)))
    if not tables:
        raise UnsafeSource("NO_SUPPORTED_TABLE_DDL")
    warnings = ("DDL_ONLY_NO_ROWS_OR_RELATIONS_VALIDATED","SQL_NOT_EXECUTED","RESTRICTED_DIALECT_SUBSET","LOCAL_METADATA_ONLY")
    if unrelated:
        warnings += ("OTHER_SQL_NOT_PARSED",)
    return tuple(tables), warnings


def _inspect_staged_snapshot(
    source_path: Path, staging_root: Path, *, dialect: str,
    attested_offline_copy: bool = False, encoding: str = "utf-8",
) -> tuple[InspectionReport, bytes]:
    """Internal-only inventory and exact immutable bytes it describes."""
    if dialect not in _DIALECTS:
        raise UnsafeSource("DIALECT_MUST_BE_EXPLICIT")
    path = Path(source_path)
    sqlite_copy = path.suffix.lower() in _SQLITE_EXT and dialect == "sqlite"
    if not sqlite_copy and path.suffix.lower() != ".sql":
        raise UnsafeSource("NATIVE_ADAPTER_NOT_IMPLEMENTED")
    data = _stable_snapshot(path,Path(staging_root),attested_offline_copy,sqlite_copy)
    magic = data[:32]
    if sqlite_copy:
        if not magic.startswith(b"SQLite format 3\x00"):
            raise UnsafeSource("SQLITE_MAGIC_MISMATCH")
        if magic[18:20] != b"\x01\x01":
            raise UnsafeSource("SQLITE_ROLLBACK_JOURNAL_COPY_REQUIRED")
        tables = _sqlite(data)
        warnings = ("SCHEMA_ONLY_NO_ROW_COUNTS","LOCAL_METADATA_ONLY")
        fmt = "sqlite-copy"
    else:
        if magic.startswith((b"PGDMP",b"SQLite format 3\x00")):
            raise UnsafeSource("FORMAT_MISMATCH")
        if encoding not in _ENCODINGS:
            raise UnsafeSource("ENCODING_UNSUPPORTED")
        try:
            sql_text = data.decode(encoding,errors="strict")
        except UnicodeError:
            raise UnsafeSource("ENCODING_INVALID") from None
        if "\x00" in sql_text:
            raise UnsafeSource("BINARY_INPUT_FORBIDDEN")
        tables,warnings = _sql(sql_text,dialect)
        fmt = "sql-text-ddl"
    return InspectionReport(dialect,fmt,hashlib.sha256(data).hexdigest(),len(data),tables,warnings), data


def inspect_staged_copy(
    source_path: Path, staging_root: Path, *, dialect: str,
    attested_offline_copy: bool = False, encoding: str = "utf-8",
) -> InspectionReport:
    """Only local metadata, never execute source SQL or persist source bytes."""
    report, _ = _inspect_staged_snapshot(
        source_path, staging_root, dialect=dialect,
        attested_offline_copy=attested_offline_copy, encoding=encoding,
    )
    return report
