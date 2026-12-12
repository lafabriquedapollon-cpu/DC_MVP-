# D4-SCIENCE-02 — dossier spécialisé, version candidate 1 (2026-12-08)

**HOLD scientifique / NO-GO clinique.** Scope: validate deterministic geometry and submit method definitions for human review. No classification, diagnosis, treatment, clinical norm or clinical activation. This is a new laboratory dossier, not a replacement for the unavailable canonical source registry. Baseline PARITY-03: 227871d75e1aa57cb5a7d5c111de9bb36e4c9ea5, CI 48042311168, 223/223.

## 1. Matrice documentaire

| Source (checked 2026-12-08) | Evidence and restriction | Human decision |
|---|---|---|
| STEINER-1953, C.C. Steiner, October 1953, DOI https://doi.org/10.1016/0002-9416(53)90082-7 | Bibliographic identity and first-page listing; complete primary text inaccessible via publisher in this pass. Not a source lock. Rights: publisher access, no redistribution. | Retrieve complete text lawfully; verify precise measurement definitions and sign before approval. |
| TWEED-1954, C.H. Tweed, July 1954, pp.121,124, https://tweedortho.com/wp-content/uploads/2024/12/frankfort-mandibular-incisor-angle.pdf | Primary scanned pages inspected; historical selected samples, not modern population norms. FH used ear-rod construction, mandibular lower border, incisor apex/edge. Publicly readable scan, redistribution rights unverified. | Accept or reject modern Po-anatomic–Or as expressly distinct from original FH; validate tangent and Go–Me variant separately. |
| LANDMARK-STATPEARLS, Orthodontics, Cephalometric Analysis, NCBI https://www.ncbi.nlm.nih.gov/books/NBK594272/table/article-131913.table1/ | Secondary anatomical definitions; clinical reference not candidate efficacy evidence; no copy of table. | Resolve S/N/A/B, Po/Or, Me, Go, lower incisor selection and superimposed bilateral structures. |
| LANDMARK-2D, Human examination and artificial intelligence in cephalometric landmark detection, 2023, https://doi.org/10.1259/dmfr.20220362 | Published landmark definitions and measurement context, not a validation of DC; publisher rights. | Approve landmark dictionary, ambiguous outline and missing-point policy. |
| ANB-LIMIT, Hussels & Nanda 1984, https://pubmed.ncbi.nlm.nih.gov/6586080/ | Geometry of ANB changes with craniofacial configuration; not a universal diagnostic class. | No automatic classification or thresholds. |
| AGREEMENT-BA, Bland & Altman 1986, https://pubmed.ncbi.nlm.nih.gov/2868172/ | General statistical agreement methodology, not cephalometric acceptance limits. | Prespecify permissible bias and limits by measurement. |
| RELIABILITY-ICC, Koo & Li 2016, https://pubmed.ncbi.nlm.nih.gov/27330520/ | ICC model/type/definition must be declared; no DC performance claim. | Approve design, sample size, precision and CI. |

All source roles are CANDIDATE, responsible human NOT_ASSIGNED, human approval NOT_SIGNED. No jurisdictional claim. Bibliographic descriptions are paraphrases; no source document is embedded. Original Steiner, canonical registry and governance recovery remain required before source-lock.

## 2. Conventions submitted, not approved
- Steiner: Sella and Nasion; points A and B; at N, nonreflex angles from N→S to N→A/B; signed ANB difference of raw SNA and SNB before display. Same-side and collinearity refusals are numerical policy, not clinical exclusion thresholds. Reflection invariance does not authenticate orientation. A/B coincidence is a geometry case, not an anatomical assertion.
- Tweed: FH = anatomical Po→Or (not historical ear-rod definition); default LOWER_BORDER_TANGENT_ME_V2 = posterior lower-border tangent point→Me. The Me requirement is a DC convention requiring specialist approval. Alternative DC_GO_ME_V1 uses Go→Me explicitly, no fallback or equivalence. Incisor apex→edge. FMA angle FH/MP; FMIA FH/incisor; IMPA interior supplementary MP/incisor. Sum 180 is only secondary check. Restricted angular sectors and explicit orientation need review; no numeric clinical exclusion or treatment rule.
- Scope excludes full Steiner dental measurements and complete orthodontic analysis. Existing V1 immutable; no V2 promotion.

## 3. FUE-0 pilot: prescribed labelled points
Six hand-authored schematic point sets with S posterior to N, A above B, Po posterior to Or and incisor edge superior to apex; two different mandibular planes. Three additional challenge sets: absent A, absent posterior tangent, reversed incisor. No patient radiograph or generated anatomical contour. They are geometrically oriented *schematics*, not anatomically validated tracings. Same imposed coordinate set to both methods isolates the calculation; cannot measure landmark identification, anatomical fidelity, imaging distortion or clinical performance. The oracle uses law of cosines from side lengths, not the product atan2 cross/dot. Expected refusal cases prescribed before running. Tolerance 1e-9 degree tests numeric correctness only. Previous synthetic corpus and 223 checks rerun unchanged. FUE-0 only; any future runtime or clinical evaluation separate.

## 4. Blinded specialist pilot (not run)
Custodian exports two differently shuffled sessions with independent case codes, identical drawings for repeatability, separate answer CSV files and reference mapping/manifest. Deliver session 1 alone, freeze it, then session 2 following an examiner-approved washout; do not give source code or key to examiner. Repeat recognition may persist because drawings are identical; this is procedural blinding, not cryptographic concealment. Reviewer must use independent software or a calibrated physical protractor on an isotropically printed chart, record tool/version/scale, date, code, status, measured degrees or blank+reason for abstention, and comments. No clinical records, no identifying reviewer data in CI artifacts. A designated custodian preserves original responses in approved private local storage; record hashes and unlock key only after all answers frozen. Source conventions review and measurement exercise are separate. At least two qualified examiners proposed, repeated sessions, all three methods separately. No specialist yet enrolled. Pilot is not powered for clinical reliability.

Before collecting responses, specialist and owner approve:
| Item | Proposed / unresolved |
|---|---|
| Intended use and populations | NOT_APPROVED; no real clinical use |
| Number of independent cases and examiners, washout, precision/sample size justification | TBD by statistician/specialist; 9 schematic cases exploratory only |
| Maximum absolute error per SNA/SNB/ANB/FMA/FMIA/IMPA, each plane | TBD clinical acceptance, NOT 1e-9 |
| Allowed bias, agreement limits, confidence intervals, unacceptable failure rate | TBD per measure and plane |
| Agreement model | propose two-way random effects, single measurement, absolute agreement ICC(2,1) for generalizing examiners; if fixed examiner panel use appropriate two-way mixed absolute-agreement form and report model/software; decide before data |
| Repeated measurements | separate within-examiner paired differences; between-examiner comparison; Bland–Altman bias and 95% limits (and CIs), handle clustering/repeated cases explicitly; no pooling distinct plane conventions |
| Abstention | record denominator, missing/noncomputable, false availability and false refusal; no imputation or exclusion to improve statistics |
| Landmark reproducibility | not evaluated by this pilot; future authorized controlled independent anatomically faithful tracings or appropriate clinical study local only |

No statistical claim from fabricated responses or insufficient sample. Per case retain reference, reviewer measurement, signed/absolute difference, agreement result, deviations, disputed landmarks and adjudication. For a clinically relevant evaluation, determine anatomical ground truth and image geometry, have independent expert tracers, adjudicate disagreement, address inter-/intra-observer variability and clinically important errors; actual clinical data must remain local in an explicitly authorized environment and must never enter GitHub/CI/Notion/Drive.

## 5. Decision record — blank
- Reviewer identity, competence, date, signature, exact approved scope and version: NOT_SIGNED (collect locally).
- Source-lock decisions: Steiner HOLD; Tweed anatomical FH, tangent-Menton, Go–Me separately HOLD.
- Numerical oracle review: PENDING HUMAN; software CI may prove only execution.
- Independent anatomy/clinical validity: NOT_RUN.
- Required release checks, product integration, SEC01/SEC02: BLOCKED/NOT_QUALIFIED.
- Decision: HOLD scientific until gates satisfied; no clinical activation, merge, deploy or closure implied.
