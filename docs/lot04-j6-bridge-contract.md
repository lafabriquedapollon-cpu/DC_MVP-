# LOT04/J6 — B2, candidate bridge contract v1

Status: **candidate, not wired to API or database**. Design scope: adult three-element
preview already approved visually (14/15/16), not a clinical indication or treatment
recommendation. Other configurations and primary dentition require separate scope.
The schema validates only the supported representation; it does not determine
whether a bridge is suitable for a patient.

- Explicit stable UUIDv4 group identity; each of three FDI elements has a supplied
  role. One contiguous arch, no duplicates/overlap; canonical anatomical order
  and canonical group order. No inferred roles.
- Separate versioned snapshot, adult dentition and independent expected revision.
  An empty collection means explicit removal of all groups, not missing data.
- No change to existing M/D/O/V/P state, prices, documents, treatment plans,
  diagnosis, or catalog. No conversion of ABUTMENT or other historical surface
  state into a bridge.
- Future persistence candidate: one separate patient-scoped versioned aggregate,
  tenant/clinical permission enforced server-side using existing patient access
  checks. Actor and patient from authenticated context/path, never payload.
  Require existing compatible recorded dentition; reject mismatches. Compare
  revisions atomically in the database, including concurrent create, update and
  removal; return 409 on stale write. Never silently replace or create a bridge
  during a five-face update. Coordinate dentition changes transactionally so
  a bridge cannot become incompatible with the stored odontogram.
- Independent SQLCipher proof required: create, reload, conflict, rollback,
  explicit removal, isolation between patients and cabinets, RBAC, no modification
  of existing clinical and financial records, migration and rollback in fresh
  synthetic LAB only. Actual storage schema/migration not implemented here.
- Future UI: explicit practitioner action; draft guard and save acknowledgment,
  no role inference; render separate groups without joining adjacent independent
  groups. Display roles in text and theme tokens. No auto-selection or
  autonomous clinical decision.

No release or clinical activation. Migration/release gates remain distinct.
