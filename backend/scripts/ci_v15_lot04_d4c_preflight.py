"""Native tests of D4-C preparation; no database or issuance authority."""
import os
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import unittest

import fitz

from backend.services.document_issuance_preflight_v15 import (
    ServerBinding, PreflightRejected, check_confirmed_preview, KINDS,
)


class ConfirmedPreviewTest(unittest.TestCase):
    def setUp(self):
        self.content = Path(os.environ["DC_SYNTHETIC_PREVIEW"]).read_bytes()
        self.assertEqual(sha256(self.content).hexdigest(),
                         "73e5e28aa4f16bd9c5cf2fd112ccd2555eb119332c66b1f776072f126fcf6018")
        self.binding = ServerBinding(
            id="00000000-0000-4000-8000-000000000001",
            draft_id="00000000-0000-4000-8000-000000000002",
            employer_id=1, actor_id=2, author_id=2, patient_id=3, kind="devis",
            revision=4, draft_sha256="a"*64, request_sha256="b"*64,
            context_sha256="c"*64, preview_sha256=sha256(self.content).hexdigest(),
        )
        self.proof = dict(asdict(self.binding), confirmed_at=100, expires_at=200,
                          preview_size=len(self.content))

    def check(self, proof=None, binding=None, content=None, now=150):
        return check_confirmed_preview(self.proof if proof is None else proof,
            self.binding if binding is None else binding,
            self.content if content is None else content, now=now)

    def test_exact_bytes(self):
        result = self.check()
        self.assertIs(result.content, self.content)
        self.assertEqual(result.size, len(self.content))
        self.assertEqual(result.sha256, self.binding.preview_sha256)

    def test_supported_kinds_contract_only(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                self.check(proof=dict(self.proof, kind=kind),
                           binding=replace(self.binding, kind=kind))

    def test_every_binding_mismatch(self):
        for key, value in asdict(self.binding).items():
            for changed in (None, True, str(value)+"x"):
                with self.subTest(key=key, changed=changed):
                    with self.assertRaises(PreflightRejected):
                        self.check(proof=dict(self.proof, **{key: changed}))

    def test_missing_fields(self):
        for key in self.proof:
            with self.subTest(key=key):
                proof = self.proof.copy()
                del proof[key]
                with self.assertRaises(PreflightRejected):
                    self.check(proof=proof)

    def test_confirmation_bounds(self):
        for confirmed, expires, now in [(None,200,150),(151,200,150),(100,150,150),
                (100,149,150),(True,200,150),(100,True,150),(100,200,True),
                (100,200,0),(0,200,150),(150,150,150)]:
            with self.subTest(confirmed=confirmed, expires=expires, now=now):
                with self.assertRaises(PreflightRejected):
                    self.check(proof=dict(self.proof, confirmed_at=confirmed, expires_at=expires), now=now)

    def test_author_mismatch_even_with_matching_row(self):
        b = replace(self.binding, author_id=9)
        with self.assertRaises(PreflightRejected):
            self.check(proof=dict(self.proof, author_id=9), binding=b)

    def test_unsupported_kind_even_with_matching_row(self):
        b = replace(self.binding, kind="other")
        with self.assertRaises(PreflightRejected):
            self.check(proof=dict(self.proof, kind="other"), binding=b)

    def test_invalid_server_binding_types(self):
        for fields in ({"kind": []}, {"revision": True}, {"actor_id": False},
                       {"id": "not-a-uuid"}, {"draft_sha256": "A"*64},
                       {"patient_id": 0}, {"context_sha256": None}):
            with self.subTest(fields=fields):
                with self.assertRaises(PreflightRejected):
                    self.check(binding=replace(self.binding, **fields))
        with self.assertRaises(PreflightRejected):
            self.check(binding={})

    def test_mutation_same_length(self):
        mutated = self.content[:-1]+bytes([self.content[-1]^1])
        with self.assertRaises(PreflightRejected):
            self.check(content=mutated)

    def test_mutable_buffer(self):
        with self.assertRaises(PreflightRejected):
            self.check(content=bytearray(self.content))

    def test_bad_size(self):
        for size in (0,True,len(self.content)+1,20*1024*1024+1):
            with self.subTest(size=size):
                with self.assertRaises(PreflightRejected):
                    self.check(proof=dict(self.proof, preview_size=size))

    def test_pdf_magic_is_not_sufficient(self):
        raw = b"%PDF-1.4\ninvalid\n"
        h = sha256(raw).hexdigest()
        with self.assertRaises(PreflightRejected):
            self.check(proof=dict(self.proof, preview_sha256=h, preview_size=len(raw)),
                       binding=replace(self.binding, preview_sha256=h), content=raw)

    def test_encrypted_pdf_denied(self):
        with fitz.open() as doc:
            doc.new_page()
            raw = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="synthetic-owner",
                              user_pw="synthetic-user")
        h = sha256(raw).hexdigest()
        with self.assertRaises(PreflightRejected):
            self.check(proof=dict(self.proof, preview_sha256=h, preview_size=len(raw)),
                       binding=replace(self.binding, preview_sha256=h), content=raw)

    def test_encrypted_pdf_empty_user_password_denied(self):
        with fitz.open() as doc:
            doc.new_page()
            raw = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256,
                              owner_pw="synthetic-owner", user_pw="")
        h = sha256(raw).hexdigest()
        with self.assertRaises(PreflightRejected):
            self.check(proof=dict(self.proof, preview_sha256=h, preview_size=len(raw)),
                       binding=replace(self.binding, preview_sha256=h), content=raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
