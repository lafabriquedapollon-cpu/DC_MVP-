"""CB06 internal read-only policy; not an HTTP route or an authorization service.

The future mobile adapter MUST derive grants, scope and day from the verified
paired-device principal and server, then independently scope resource queries.
Never expose this internal decision (including selectors) as an API response.
"""
from dataclasses import dataclass
from datetime import date
from typing import Mapping

from backend.services.bot.guided_nlu_cb02 import parse_guided_french


@dataclass(frozen=True)
class PocketReadPreview:
    status: str
    intent: str | None = None
    day: str | None = None
    patient_selector: str | None = None
    executable: bool = False


_READ_CAPABILITIES = {
    "AGENDA_READ": "agenda.read",
    "PATIENT_LOOKUP": "cabinet.patients.read",
}


def preview_read_request(
    utterance: str, *, cabinet_today: date, principal_scope: str,
    grants: Mapping[str, bool],
) -> PocketReadPreview:
    """Classify only supported reads; never query, mutate, or grant authority."""
    result = parse_guided_french(
        utterance, cabinet_today=cabinet_today, principal_scope=principal_scope,
    )
    capability = _READ_CAPABILITIES.get(result.intent)
    if capability is None or result.status == "refused":
        return PocketReadPreview("refused")
    if grants.get(capability) is not True:
        return PocketReadPreview("forbidden")
    if result.status == "clarification":
        return PocketReadPreview("clarification", intent=result.intent)
    if result.status != "requires_server_authorization" or result.executable:
        return PocketReadPreview("refused")
    if result.intent == "AGENDA_READ":
        value = result.fields.get("date", {}).get("value")
        if not value:
            return PocketReadPreview("refused")
        return PocketReadPreview("requires_scoped_read", intent=result.intent, day=value)
    selector = result.fields.get("patient", {}).get("value")
    if not selector or not selector.startswith(("id:", "dossier:", "name:")):
        return PocketReadPreview("refused")
    return PocketReadPreview("requires_scoped_read", intent=result.intent,
                             patient_selector=selector)
