"""Dependency-light signed B06 rehearsal RPC envelope; no application imports."""
import json
import re
import hashlib

DOMAIN = b"DC/B06/PRODUCT-REHEARSAL/RPC/v1\x00"
PRODUCT_ROUTE = "/api/imaging/acquisition/denial"
OPERATIONS = frozenset({"challenge", "issue_desktop", "consume"})


def response_bytes(request, result):
    return DOMAIN + json.dumps({"request": request, "result": result},
                               sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")


def signed_response(request, result, signer):
    return {"request": request, "result": result,
            "signature": signer.sign(response_bytes(request, result)).hex()}


def verify_response(request, envelope, key):
    if (type(envelope) is not dict or set(envelope) != {"request", "result", "signature"}
            or envelope["request"] != request
            or type(envelope["signature"]) is not str
            or re.fullmatch("[0-9a-f]{128}", envelope["signature"]) is None):
        raise ValueError("B06_NATIVE_RESPONSE_BINDING")
    key.verify(bytes.fromhex(envelope["signature"]),
               response_bytes(request, envelope["result"]))
    return envelope["result"]



# Distinct evidence domain; never an acquisition permission or denial receipt.
EVIDENCE_PROFILE = "PRODUCT_SYNTHETIC_EVIDENCE"
CAPTURE_DOMAIN = b"DC/B06/SYNTHETIC-CAPTURE-MANIFEST/LAB/v1\x00"
OBSERVATION_DOMAIN = b"DC/B06/SYNTHETIC-OBSERVATION/LAB/v1\x00"


def capture_bytes(body):
    return CAPTURE_DOMAIN + json.dumps(body, sort_keys=True, separators=(",", ":"),
                                       ensure_ascii=True, allow_nan=False).encode("ascii")


def verify_capture_manifest(envelope, key, context, admission_digest):
    if type(envelope) is not dict or set(envelope) != {"body", "signature"}:
        raise ValueError("B06_CAPTURE_ENVELOPE")
    body = envelope["body"]
    if (type(body) is not dict or set(body) != {"source", "context", "admission_digest", "capture", "sha256", "byte_size"}
            or body["source"] != "SYNTHETIC_CONTROLLER"
            or type(body["context"]) is not dict
            or json.dumps(body["context"],sort_keys=True)!=json.dumps(context,sort_keys=True)
            or type(body["admission_digest"]) is not str or not re.fullmatch("[0-9a-f]{64}",body["admission_digest"])
            or body["admission_digest"] != admission_digest
            or type(body["capture"]) is not str or not re.fullmatch("[0-9a-f]{32}", body["capture"])
            or type(body["sha256"]) is not str or not re.fullmatch("[0-9a-f]{64}", body["sha256"])
            or type(body["byte_size"]) is not int or not 8 <= body["byte_size"] <= 65536
            or type(envelope["signature"]) is not str or not re.fullmatch("[0-9a-f]{128}", envelope["signature"])):
        raise ValueError("B06_CAPTURE_BINDING")
    key.verify(bytes.fromhex(envelope["signature"]), capture_bytes(body))
    return body


def observation_digest(body):
    return hashlib.sha256(OBSERVATION_DOMAIN + capture_bytes(body)).hexdigest()


def observation_bytes(body, previous, anchor):
    return OBSERVATION_DOMAIN + json.dumps({
        "manifest": body, "sequence": 3, "previous_anchor": previous, "anchor": anchor,
        "status": "SYNTHETIC_CAPTURE_OBSERVED", "clinical_enabled": False, "server_confirmed": False,
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
