"""Private bounded snapshot for offline synthetic CSV/TSV LAB consumers."""
from dataclasses import dataclass, field
import hashlib
import io
from pathlib import Path
from .legacy_sql_inspector_v15 import UnsafeSource, _stable_snapshot, _state


@dataclass(frozen=True)
class _CsvSnapshot:
    path: Path
    root: Path
    data: bytes = field(repr=False)
    identity: tuple
    sha256: str

    def stream(self):
        return io.StringIO(self.data.decode("utf-8-sig", errors="strict"), newline="")

    def verify(self):
        # Recheck only for refusal, never use the later read for analysis.
        try:
            if (_state(self.path.stat()) != self.identity
                    or _stable_snapshot(self.path, self.root, True, False) != self.data
                    or _state(self.path.stat()) != self.identity):
                raise UnsafeSource("CSV_SOURCE_CHANGED")
        except OSError:
            raise UnsafeSource("CSV_SOURCE_CHANGED") from None


def _capture_csv_snapshot(path: Path, root: Path) -> _CsvSnapshot:
    try:
        before = _state(path.stat())
        data = _stable_snapshot(path, root, True, False)
        if _state(path.stat()) != before:
            raise UnsafeSource("CSV_SOURCE_CHANGED")
        return _CsvSnapshot(path, root, data, before, hashlib.sha256(data).hexdigest())
    except OSError:
        raise UnsafeSource("CSV_SOURCE_UNAVAILABLE") from None
