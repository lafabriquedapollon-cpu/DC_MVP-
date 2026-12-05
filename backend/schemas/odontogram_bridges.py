"""Candidate structural contract for the owner-reviewed three-element adult bridge.

Not registered as an API. No clinical eligibility inference, no mutation of
five-face records, no database migration. Patient authority and revision CAS
are obligations for the future persistence layer, not established by this schema.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.schemas.odontogram import ADULT_TEETH


# Same left-to-right anatomical ordering as the approved renderer reference.
_ARCHES = (
    (18, 17, 16, 15, 14, 13, 12, 11, 21, 22, 23, 24, 25, 26, 27, 28),
    (48, 47, 46, 45, 44, 43, 42, 41, 31, 32, 33, 34, 35, 36, 37, 38),
)
assert set().union(*map(set, _ARCHES)) == ADULT_TEETH


class BridgeMemberV1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    fdi: int
    role: Literal["pillar", "pontic"]


class BridgeGroupV1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    group_id: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
    members: list[BridgeMemberV1] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def validate_and_order_members(self):
        ids = [member.fdi for member in self.members]
        if len(set(ids)) != 3 or not set(ids).issubset(ADULT_TEETH):
            raise ValueError("bridge_members_invalid_fdi_or_duplicate")
        arc = next((a for a in _ARCHES if set(ids).issubset(a)), None)
        if arc is None:
            raise ValueError("bridge_cross_arch")
        indexed = sorted(self.members, key=lambda member: arc.index(member.fdi))
        positions = [arc.index(member.fdi) for member in indexed]
        if positions != list(range(positions[0], positions[0] + 3)):
            raise ValueError("bridge_noncontiguous")
        # This is the initial supported representation, NOT a clinical rule
        # for all types of bridge. Never synthesize or change a supplied role.
        if [member.role for member in indexed] != ["pillar", "pontic", "pillar"]:
            raise ValueError("bridge_roles_not_supported_in_v1")
        self.members = indexed
        return self


class BridgeSnapshotV1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    dentition_type: Literal["ADULT"]
    groups: list[BridgeGroupV1] = Field(max_length=10)

    @field_validator("schema_version", mode="before")
    @classmethod
    def strict_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError("bridge_schema_version_invalid")
        return value

    @model_validator(mode="after")
    def validate_unique_groups(self):
        group_ids = [group.group_id for group in self.groups]
        teeth = [member.fdi for group in self.groups for member in group.members]
        if len(group_ids) != len(set(group_ids)):
            raise ValueError("bridge_duplicate_group_id")
        if len(teeth) != len(set(teeth)):
            raise ValueError("bridge_tooth_in_multiple_groups")
        self.groups = sorted(self.groups, key=lambda group: group.group_id)
        return self


class BridgeUpdateV1(BridgeSnapshotV1):
    expected_revision: int = Field(ge=0, le=2147483646)
