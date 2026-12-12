"""Authenticated B06 native transport for isolated synthetic rehearsal only.

The pinned authority key must come from an independent commissioning controller.
This module never provisions trust, starts a service, or enables clinical use.
"""
import json
import re
import secrets
import time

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


class NativeAuthority:
    """One request per connection; signed response bound to fresh request ID."""

    def __init__(self, pipe, public_key):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        if (type(pipe) is not str
                or re.fullmatch(r"\\\\\.\\pipe\\dc-b06-lab-[a-f0-9]{32}", pipe) is None
                or not isinstance(public_key, Ed25519PublicKey)):
            raise ValueError("B06_NATIVE_CONFIG")
        self.pipe = pipe
        self.key = public_key

    def _exchange(self, operation, payload):
        import win32con
        import win32file
        import win32pipe
        import pywintypes
        from scripts.j5_owner_broker import DATA_RIGHTS, SQOS, MAX, encode, write, unique

        if operation not in OPERATIONS:
            raise ValueError("B06_NATIVE_OPERATION")
        request = {"operation": "product_exchange", "request_id": secrets.token_hex(16),
                   "payload": {"operation": operation, "payload": payload}}
        frame = encode(request)
        deadline = time.monotonic() + 8
        while True:
            try:
                handle = win32file.CreateFile(self.pipe, DATA_RIGHTS, 0, None,
                                              win32con.OPEN_EXISTING, SQOS, None)
                break
            except pywintypes.error as exc:
                if exc.winerror not in (2, 231) or time.monotonic() >= deadline:
                    raise
                time.sleep(.05)
        try:
            write(handle, frame)
            # Never retry an operation after it may have been sent.
            while time.monotonic() < deadline:
                try:
                    _, available, _ = win32pipe.PeekNamedPipe(handle, 0)
                    if available:
                        if available > MAX:
                            raise ValueError("B06_NATIVE_RESPONSE_SIZE")
                        rc, raw = win32file.ReadFile(handle, available)
                        if rc == 0 and raw:
                            break
                except pywintypes.error as exc:
                    if exc.winerror not in (232, 233):
                        raise
                time.sleep(.025)
            else:
                raise TimeoutError("B06_NATIVE_RESPONSE_TIMEOUT")
            write(handle, b"ACK")
            outer = json.loads(raw, object_pairs_hook=unique)
            if (type(outer) is not dict or set(outer) != {"ok", "request_id", "result"}
                    or outer["ok"] is not True or outer["request_id"] != request["request_id"]):
                raise ValueError("B06_NATIVE_DENIED")
            return verify_response(request, outer["result"], self.key)
        finally:
            handle.Close()

    def challenge(self):
        return self._exchange("challenge", {})

    def issue_desktop(self, patient_id, credential):
        return self._exchange("issue_desktop", {"patient_id": patient_id,
                                                "credential": credential})

    def consume(self, payload, signature):
        result = self._exchange("consume", {"payload": payload.hex(),
                                            "signature": signature.hex()})
        return type(result) is dict and set(result) == {"accepted"} and result["accepted"] is True
