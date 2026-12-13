# LOT07-D4-STEINER-01 — isolated candidate geometry

Status: **NO-GO clinical / unapproved synthetic laboratory candidate.** No integration, API, DB, PDF or runtime activation. Recovery search did not locate the historical V2 code in the inspected current tree or backup names; this is a reconstruction, not the historical implementation.

## Contract and basis
- Project decision D4 C; historical G2 Steiner handover 2026-11-21 and R5/R18, V1 kept immutable. Reference bibliographic identity: C. C. Steiner, *Cephalometrics for you and me*, 1953, DOI 10.1016/0002-9416(53)90082-7. The full primary text has not been independently reviewed for this candidate. No population norms or clinical classification asserted.
- Input is S,N,A,B, four finite binary64 points in a common Euclidean 2D frame. N is the vertex. Non-reflex SNA/SNB from normalized rays and atan2; ANB = SNA - SNB before rounding. Atomic result or null. Whole rotations, reflections, translation and uniform scale preserve planar angles when numerically representable. Reject opposite sides of SN, degenerate and near-collinear rays; the 1e-12 dimensionless guard is a numerical implementation convention, not a clinical threshold. A=B is allowed for a zero difference. No inferred points, no anatomical angle bounds, no fallback. Very large coordinates whose differences overflow are refused.
- This helper cannot prove source identity, image orientation, landmark correctness, anatomical plausibility, coordinate calibration or clinician attestation. A reflected whole image can produce the same result; anisotropic scaling is not supported. No direct clinical callers permitted.
- Raw degrees only, not a display policy. Demonstration: 82.04 - 79.96 = 2.08, one-decimal presentation 2.1, legacy V1 = 2.0. Existing V1 source/evidence/API/DB/PDF remain untouched.
- Shared forward-ray synthetic goldset has 29 cases with prescribed angles and independent expected results; tolerance 1e-9 degrees is a numerical test tolerance, not clinical accuracy. Python/TS each check all cases, additional nonfinite rejection and legacy regression. CI verifies exact candidate and allowlisted changes. No model or patient records, no network calls from helpers.

## Remaining gates
Independent scientific oracle review and explicit human approval, versioned source-bound provenance/orientation/landmarks, API/DB/PDF parity, negative permissions, persistence and FUE-G; none proven here. No new method identifier used in persisted evidence, no clinical use until all gates are met. Tweed V2 separate.
