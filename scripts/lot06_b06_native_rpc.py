"""Dependency-light signed B06 rehearsal RPC envelope; no application imports."""
import json
import re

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


