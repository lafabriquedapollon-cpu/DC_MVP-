"""R13 candidate version checks; not an installer or release authority.

The historical R12 verifier and graph remain unchanged. This utility does
not check native binaries, reverse dependencies, product routes or Setup.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import struct
import sys
from pathlib import Path
from types import MappingProxyType

OLD_SIZE, OLD_SHA = 5223, "df92e3da52fcb7961fb95659d7dd014f6e47d2fe26ad9a86b0593c6acf9061a3"
NEW_SIZE, NEW_SHA = 5753, "3cbb50acae773ce61b278fb3958103f0c21bf9e8265c81e7f2c8f70e27b89c36"
TARGET = "3.12.10"
BOOTSTRAP_PIP = "26.3.1"
CHANGES = {"google-auth": ("2.49.0.dev0", "2.49.0"), "svglib": ("1.5.1", "2.5.0")}


class CheckFailed(ValueError):
    """Stable, non-sensitive error code."""


def need(ok, code):
    if not ok:
        raise CheckFailed(code)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, "DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def checked_json(path, size, digest):
    with Path(path).open("rb") as source:
        raw = source.read(size + 1)
    need(len(raw) == size and hashlib.sha256(raw).hexdigest() == digest, "GRAPH_BYTES_MISMATCH")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)


def canonical_name(name):
    need(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9]+(?:[-_.]+[A-Za-z0-9]+)*", name), "INVALID_PACKAGE_NAME")
    return re.sub(r"[-_.]+", "-", name).lower()


def expected_versions(historical_path, candidate_path):
    old = checked_json(historical_path, OLD_SIZE, OLD_SHA)
    new = checked_json(candidate_path, NEW_SIZE, NEW_SHA)
    need(type(old["schema"]) is int and old["schema"] == 1 and old["python"] == TARGET, "HISTORICAL_SCHEMA_MISMATCH")
    need(old["proven_run"] == 45800450599 and old["proven_head"] == "fadddc6f8dcea49d1124930b7f485f74185eb9be", "HISTORICAL_REFERENCE_MISMATCH")
    need(new["schema"] == "R13-GOOGLE-AUTH-SVGLIB-CANDIDATE-UNQUALIFIED-V2" and new["qualification"] == "NOT_EXECUTED_NOT_PROVEN" and new["python"] == TARGET, "CANDIDATE_SCHEMA_MISMATCH")
    ref = new["sourceGraph"]
    need(ref == {"path": "scripts/r02-desktop-proven-versions.json", "sha256": OLD_SHA, "bytes": OLD_SIZE, "historicalProvenRun": old["proven_run"], "historicalProvenHead": old["proven_head"]}, "CANDIDATE_REFERENCE_MISMATCH")
    before, after = old["packages"], new["packages"]
    need(isinstance(before, dict) and isinstance(after, dict) and len(before) == len(after) == 187 and set(before) == set(after), "PACKAGE_SET_MISMATCH")
    need("pip" not in after and all(canonical_name(k) == k and isinstance(v, str) and v for k, v in after.items()), "INVALID_CANDIDATE_PIN")
    need({k: (before[k], after[k]) for k in before if before[k] != after[k]} == CHANGES, "UNEXPECTED_VERSION_DELTA")
    return MappingProxyType(after.copy())


def compare_inventory(expected, observed):
    found = {}
    for raw_name, version in observed:
        name = canonical_name(raw_name)
        need(name not in found, "DUPLICATE_INSTALLED_PACKAGE")
        need(isinstance(version, str) and bool(version), "INVALID_INSTALLED_VERSION")
        found[name] = version
    need(found.pop("pip", None) == BOOTSTRAP_PIP, "BOOTSTRAP_PIP_MISMATCH")
    need(set(found) == set(expected), "INSTALLED_PACKAGE_SET_MISMATCH")
    need(all(found[k] == expected[k] for k in expected), "INSTALLED_VERSION_MISMATCH")
    return len(found)


def actual_windows_target():
    return (os.name == "nt" and sys.platform == "win32" and platform.python_implementation() == "CPython"
            and platform.python_version() == TARGET and platform.machine().casefold() == "amd64"
            and struct.calcsize("P") == 8)


def local_inventory():
    for dist in importlib.metadata.distributions():
        names, versions = dist.metadata.get_all("Name") or [], dist.metadata.get_all("Version") or []
        need(len(names) == len(versions) == 1, "INVALID_DISTRIBUTION_METADATA")
        yield names[0], versions[0]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("historical_graph", type=Path)
    parser.add_argument("candidate_graph", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--metadata-only", action="store_true")
    mode.add_argument("--observe-installed", action="store_true")
    args = parser.parse_args(argv)
    try:
        expected = expected_versions(args.historical_graph, args.candidate_graph)
        print("R13_CANDIDATE_GRAPH_METADATA_MATCH count=187 changed=2 runtime_proven=false")
        if args.observe_installed:
            need(actual_windows_target(), "WINDOWS_PYTHON_TARGET_MISMATCH")
            print("R13_WINDOWS_PYTHON_TARGET_MATCH")
            count = compare_inventory(expected, local_inventory())
            print(f"R13_INSTALLED_VERSION_PARITY_PASS count={count} wheel_bytes=false ffi=false product=false setup=false")
        return 0
    except CheckFailed as exc:
        print(f"R13_CANDIDATE_VERSIONS_HOLD {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print("R13_CANDIDATE_VERSIONS_HOLD INVALID_INPUT_OR_METADATA", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
