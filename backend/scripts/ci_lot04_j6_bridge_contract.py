"""Offline synthetic contract tests; no patient records, API or database access."""
import copy
import json
import os
from pathlib import Path

from pydantic import ValidationError

from backend.schemas.odontogram import OdontogramUpdate
from backend.schemas.odontogram_bridges import BridgeSnapshotV1, BridgeUpdateV1

rows = []
A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"


def check(name, condition):
    rows.append({"label": name, "pass": bool(condition)})
    print("BRIDGE_CONTRACT_CASE " + json.dumps(rows[-1]), flush=True)
    assert condition, name


def group(ids=(14, 15, 16), gid=A):
    return {"group_id": gid, "members": [
        {"fdi": n, "role": role} for n, role in zip(ids, ("pillar", "pontic", "pillar"))
    ]}


def payload(groups=None):
    return {"schema_version": 1, "dentition_type": "ADULT",
            "groups": [group()] if groups is None else groups, "expected_revision": 0}


def rejects(name, data):
    try:
        BridgeUpdateV1.model_validate(data)
    except ValidationError:
        check(name, True)
    else:
        check(name, False)


def changed(fn):
    data = payload()
    fn(data)
    return data


try:
    original = payload()
    parsed = BridgeUpdateV1.model_validate(original)
    check("explicit roles retained in anatomical order",
          [(x.fdi, x.role) for x in parsed.groups[0].members] ==
          [(16, "pillar"), (15, "pontic"), (14, "pillar")])
    check("input never mutated", original == payload())
    check("canonical JSON roundtrip exact",
          BridgeUpdateV1.model_validate_json(parsed.model_dump_json()) == parsed)
    reordered = changed(lambda d: d["groups"][0]["members"].reverse())
    check("selection order independent", BridgeUpdateV1.model_validate(reordered) == parsed)
    check("lower arch supported structurally", len(BridgeUpdateV1.model_validate(payload([group((44,45,46))])).groups) == 1)
    check("midline anatomical continuity supported structurally",
          len(BridgeUpdateV1.model_validate(payload([group((12,11,21))])).groups) == 1)
    pair = BridgeUpdateV1.model_validate(payload([group((24,25,26), B), group()]))
    check("separate groups canonical order and stable ids", [g.group_id for g in pair.groups] == [A,B])
    check("explicit empty snapshot representable", BridgeUpdateV1.model_validate(payload([])).groups == [])
    check("revision zero create expected", parsed.expected_revision == 0)
    check("revision update expected preserved", BridgeUpdateV1.model_validate({**payload(), "expected_revision": 3}).expected_revision == 3)
    check("snapshot excludes client revision field",
          "expected_revision" not in BridgeSnapshotV1.model_validate(parsed.model_dump(exclude={"expected_revision"})).model_dump())
    rejects("unknown FDI", payload([group((14,15,99))]))
    rejects("duplicate FDI", payload([group((14,15,14))]))
    rejects("child FDI rejected", payload([group((54,55,53))]))
    rejects("mixed dentition", payload([group((14,15,54))]))
    rejects("cross arch rejected", payload([group((14,15,46))]))
    rejects("gap rejected", payload([group((14,15,17))]))
    rejects("numeric FDI string rejected", changed(lambda d: d["groups"][0]["members"][0].update(fdi="14")))
    rejects("boolean FDI rejected", changed(lambda d: d["groups"][0]["members"][0].update(fdi=True)))
    rejects("role missing rejected", changed(lambda d: d["groups"][0]["members"][1].pop("role")))
    rejects("unknown role rejected", changed(lambda d: d["groups"][0]["members"][1].update(role="CROWN")))
    rejects("all pillars rejected for v1", changed(lambda d: d["groups"][0]["members"][1].update(role="pillar")))
    rejects("misplaced role rejected for v1", changed(lambda d: d["groups"][0]["members"][0].update(role="pontic")))
    rejects("two units not supported", changed(lambda d: d["groups"][0]["members"].pop()))
    rejects("four units not supported", changed(lambda d: d["groups"][0]["members"].append({"fdi": 17, "role": "pillar"})))
    rejects("duplicate group id", payload([group(),group((24,25,26))]))
    rejects("overlap between distinct groups", payload([group(),group((16,17,18),B)]))
    rejects("malformed group id", payload([group(gid="bridge-1")]))
    rejects("patient authority cannot be supplied by client", {**payload(), "patient_id": 7})
    rejects("actor authority cannot be supplied by client", {**payload(), "updated_by": 7})
    rejects("surface state cannot be supplied by bridge contract", {**payload(), "state": {}})
    rejects("finance cannot be supplied", {**payload(), "price": 0})
    rejects("extra member field rejected", changed(lambda d: d["groups"][0]["members"][0].update(M="HEALTHY")))
    rejects("unsupported schema version", {**payload(), "schema_version": 2})
    rejects("boolean schema version rejected", {**payload(), "schema_version": True})
    rejects("float schema version rejected", {**payload(), "schema_version": 1.0})
    rejects("string schema version rejected", {**payload(), "schema_version": "1"})
    rejects("pediatric representation not approved", {**payload(), "dentition_type": "PEDIATRIC"})
    rejects("negative expected revision", {**payload(), "expected_revision": -1})
    rejects("noninteger expected revision", {**payload(), "expected_revision": "1"})
    rejects("boolean expected revision", {**payload(), "expected_revision": True})
    rejects("overflow expected revision", {**payload(), "expected_revision": 2147483647})
    legacy = {"dentition_type": "ADULT", "state": {14: {f:"HEALTHY" for f in "MDOVP"}}, "expected_revision": 2}
    check("existing five-face contract intact", OdontogramUpdate.model_validate(legacy).model_dump(mode="json")["state"]["14"] == legacy["state"][14])
    try:
        OdontogramUpdate.model_validate({**legacy, "groups": [group()]})
    except ValidationError:
        check("legacy contract still refuses bridge fields", True)
    else:
        check("legacy contract still refuses bridge fields", False)
finally:
    path = Path(os.environ["DC_EVIDENCE"])
    path.mkdir(parents=True, exist_ok=True)
    (path / "bridge-contract-results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
