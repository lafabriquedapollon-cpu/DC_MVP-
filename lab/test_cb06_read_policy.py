"""FUE-0 for CB06's internal policy. No mocked runtime or patient data."""
import unittest
from datetime import date

from backend.services.bot.pocket_read_preview_cb06 import preview_read_request


class PocketReadPolicyTest(unittest.TestCase):
    def preview(self, utterance, grants=None, scope="synthetic:staff:device"):
        return preview_read_request(
            utterance, cabinet_today=date(2026, 12, 12), principal_scope=scope,
            grants={"agenda.read": True, "cabinet.patients.read": True}
            if grants is None else grants,
        )

    def test_agenda_relative_server_day(self):
        p = self.preview("agenda demain")
        self.assertEqual((p.status, p.intent, p.day),
                         ("requires_scoped_read", "AGENDA_READ", "2026-12-13"))
        self.assertFalse(p.executable)
        self.assertIsNone(p.patient_selector)

    def test_patient_selector_is_unverified_internal_input(self):
        p = self.preview("patient 123")
        self.assertEqual((p.status, p.intent, p.patient_selector),
                         ("requires_scoped_read", "PATIENT_LOOKUP", "id:123"))
        self.assertFalse(p.executable)
        self.assertIsNone(p.day)

    def test_dossier_selector(self):
        self.assertEqual(self.preview("dossier 123").patient_selector, "dossier:123")

    def test_missing_day(self):
        p = self.preview("agenda")
        self.assertEqual(p.status, "clarification")
        self.assertIsNone(p.day)

    def test_agenda_denied_without_grant(self):
        self.assertEqual(self.preview("agenda demain", {}).status, "forbidden")

    def test_patient_denied_with_agenda_only(self):
        p = self.preview("patient 123", {"agenda.read": True})
        self.assertEqual(p.status, "forbidden")
        self.assertIsNone(p.patient_selector)

    def test_agenda_denied_with_patient_only(self):
        self.assertEqual(self.preview("agenda demain", {"cabinet.patients.read": True}).status,
                         "forbidden")

    def test_truthy_non_boolean_denied(self):
        for grant in (1, "true", None):
            with self.subTest(grant=grant):
                self.assertEqual(self.preview("agenda demain", {"agenda.read": grant}).status,
                                 "forbidden")

    def test_rdv_draft_refused_even_with_all_permissions(self):
        self.assertEqual(self.preview("prépare rdv patient 123 demain 10h consultation").status,
                         "refused")

    def test_direct_actions_refused(self):
        for text in ("supprime patient 123", "confirme rdv", "ordonnance patient 123",
                     "agenda demain autre cabinet", "/bot/execute"):
            with self.subTest(text=text):
                p = self.preview(text)
                self.assertEqual(p.status, "refused")
                self.assertFalse(p.executable)
                self.assertIsNone(p.patient_selector)

    def test_ambiguous_date_refused(self):
        self.assertEqual(self.preview("agenda demain aujourd'hui").status, "refused")

    def test_blank_principal_refused(self):
        self.assertEqual(self.preview("agenda demain", scope="").status, "refused")

    def test_unknown_and_invalid_patient_refused(self):
        for text in ("bonjour", "patient 0", "patient 123\n", "agenda " + "x" * 161):
            with self.subTest(text=text):
                self.assertEqual(self.preview(text).status, "refused")


if __name__ == "__main__":
    unittest.main(verbosity=2)
