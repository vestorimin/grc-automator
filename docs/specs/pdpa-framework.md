# PDPA Framework — v0.14.0 specification

Status: approved design, implemented in this release (v0.14.0).
Spec author: project owner + AI assistant, drafted 2026-12-24, grounded in the
codebase at `a1d1623` (v0.13.0). Clause references are paraphrased; no verbatim
statutory text is reproduced (licensing stance, same as the RMiT catalog and SoA
spec — PDPA 2010 / Act 709 is Malaysian law; section IDs and principle names are
factual identifiers only).

## 1. Goal and positioning

The project already carries **BNM RMiT** (Bank Negara Malaysia's technology risk
management policy) as a deep, verified framework with an ISO crosswalk and probe
mappings. PDPA — Malaysia's Personal Data Protection Act 2010 (Act 709), as
amended by the Personal Data Protection (Amendment) Act 2024 (Act A1727) — is the
*second* pillar of Malaysian data/financial regulation. A Malaysian bank or
fintech must satisfy **both** RMiT and PDPA, yet PDPA currently appears in the
repo only once (`docs/ARCHITECTURE.md`, prose) and is not implemented as a
framework at all.

v0.14.0 closes that gap: it adds PDPA as a first-class framework catalog, wires
it into the loader, ships a curated PDPA↔ISO 27001 crosswalk, seeds a demo PDPA
assessment, and updates README positioning. This sharpens the sovereign-GRC wedge
for Malaysian BFSI — the same audience RMiT already targets — without any new
runtime dependency (stdlib + existing YAML/pydantic only).

Positioning: PDPA is *law*, not a control framework like ISO 27001. The catalog
therefore maps the **Personal Data Protection Principles** (the assessable
obligations) plus the post-amendment duties that a data user/controller must be
able to declare states against. It is deliberately scoped to what an ISMS-style
gap analysis can express, and it is honest about what it does *not* cover
(procedural detail, exemptions, cross-border transfer rules still in
consultation).

## 2. Grounding (verified sources)

Structure verified 2026-12-24 against authoritative/secondary sources:

- **Act 709 (PDPA 2010)** — the seven Personal Data Protection Principles live at
  **sections 6–12** (section 5 lists them): General, Notice and Choice,
  Disclosure, Security, Retention, Data Integrity, Access. Confirmed across
  pdp.gov.my (official Act PDF + Data Protection by Design Guideline), the
  Malaysian Bar circular, Chambers practice guide, and academic sources. Note the
  official *Malay* consolidated text numbers these as sections 6–12; some English
  summaries offset them — this project uses the **6–12** numbering consistently
  and records it in the catalog header.
- **Amendment Act A1727 (2024)** — phased into force across three dates in 2025
  (all now live). Key changes relevant to an assessable catalog:
  - **Breach notification** becomes mandatory (notify the Commissioner; notify
    affected data subjects where significant harm is likely).
  - **Data Protection Officer (DPO)** appointment required above thresholds.
  - **Biometric data** added to *sensitive* personal data.
  - **Data processors** become directly subject to the Security Principle
    (section 9) and carry their own duties.
  - **Penalties** raised for principle breaches (previously up to RM300,000 /
    2 years; now up to RM1,000,000 / 3 years).
- **Regulations** — the PDP Regulations 2013 remain in force; amendments are under
  public consultation (Paper No. 4/2025) and are **not** yet finalised. The catalog
  states this explicitly rather than implying settled rules.

No verbatim statutory text is reproduced anywhere. Section IDs, principle names,
and the amendment's obligation names are factual identifiers; every requirement
statement is an original practitioner-written paraphrase for this project.

## 3. Scope

### In v0.14.0

1. **Catalog**: `frameworks/pdpa.yaml` — a verified PDPA catalog (see §4).
2. **Loader wiring**: register `pdpa` in `FRAMEWORK_FILES` + `ALIASES`, add a
   parser branch in `load_framework()`. No engine special-casing.
3. **Crosswalk**: `crosswalks/pdpa_iso27001.yaml` — curated PDPA↔ISO 27001 pairs
   (Security Principle ↔ Annex A access/encryption/asset classes; Notice/Disclosure
   ↔ information-transfer controls). Auto-loaded from `crosswalks/` (no
   registration needed); schema-validated by the existing loader.
4. **Demo seed**: a third demo assessment "Demo Bank Berhad - PDPA Assessment" +
   `data/example_pdpa_states.yaml`, so the dashboard tells the full Malaysian story
   side by side with ISO and RMiT.
5. **Tests**: extend the framework-loader gate (count + alias + scope), add
   crosswalk coverage, extend demo-seed assertions. Keep the suite green.
6. **README / positioning**: mention PDPA alongside RMiT in the Malaysian niche
   framing; no fabricated compliance claims.

### Out of scope for v0.14.0 (deferred, listed honestly)

- A **PDPA↔RMiT** crosswalk (the "satisfy both" linkage story). Valuable but
  larger; deferred to a later round so this release stays reviewable.
- **Probe→PDPA mappings**. Probes observe infrastructure, not lawful-basis or
  notice practices; forcing them would be dishonest. Deferred.
- Procedural detail (exemptions under s40, cross-border transfer mechanisms,
  the consultation-stage Regulations amendments). Recorded as *not covered* in
  the catalog scope note rather than guessed.

## 4. Catalog design (`frameworks/pdpa.yaml`)

Mirrors the RMiT/MAS-TRM shape (header block + `sections` + `clauses`) so the
loader branch is small and engines never special-case PDPA.

**Header**: `framework: pdpa`, name, document reference (Act 709 as amended by
A1727), publisher (Department of Personal Data Protection, Malaysia / JPDP),
source_url (pdp.gov.my), license line (IDs/names factual; statements paraphrased),
`verified_date: '2026-12-24'`, and a `scope` block.

**Scope block** — honest about coverage:
- `status: partial`
- `label`: Personal Data Protection Principles (ss 6–12) + post-amendment duties
- `detail`: maps the seven principles at section level plus the assessable
  Amendment obligations; procedural detail, exemptions and cross-border transfer
  rules are not mapped; Regulations amendments remain in consultation.

**Sections** (grouping ids):
- `P` — Personal Data Protection Principles (the seven, sections 6–12)
- `A` — Amendment Act A1727 duties (breach notification, DPO, processor duties,
  sensitive-data/biometric handling)

**Clauses** — each carries `id`, `section`, `title` (factual principle/obligation
name), and `requirement` (original paraphrase). Target shape:

| id | section | title (factual identifier) | paraphrased requirement focus |
|----|---------|----------------------------|-------------------------------|
| 6  | P | General Principle | process only with consent; lawful, fair processing |
| 7  | P | Notice and Choice Principle | written notice of processing purposes/choices |
| 8  | P | Disclosure Principle | disclose only for stated purposes; limits on onward transfer |
| 9  | P | Security Principle | practical steps to protect against unauthorised access/modification |
| 10 | P | Retention Principle | keep no longer than necessary; dispose securely |
| 11 | P | Data Integrity Principle | accurate, timely, updated; not misleading |
| 12 | P | Access Principle | data subject access/correction requests honoured |
| A.1 | A | Breach notification (A1727) | notify Commissioner; notify subjects on significant harm |
| A.2 | A | Data Protection Officer (A1727) | appoint a DPO above thresholds |
| A.3 | A | Processor duties (A1727) | processors directly bound by the Security Principle |
| A.4 | A | Sensitive data / biometric (A1727) | heightened handling for sensitive + biometric data |

Exact clause count is finalised when the YAML is written and verified against the
sources; the loader test asserts the real number, not a guessed one. Every
`requirement` string is written fresh — no statutory sentence is copied.

## 5. Loader wiring (`src/utils/framework_loader.py`)

- Add `"pdpa": "pdpa.yaml"` to `FRAMEWORK_FILES`.
- Add aliases: `{"pdpa", "act709", "pdpa2010", "personaldataprotectionact", "pdp"}`
  (normalised lowercase, non-alphanumeric stripped — matches existing style).
- Add a parser branch keyed on `"pdpa"` that reads `sections` + `clauses` and
  builds `Control(id, framework, title, statement=requirement, parent=section,
  extra={parent_label})`, `unit = "clause"`. Same normalisation as RMiT/MAS-TRM.

No other file changes the loader contract; engines consume the unified catalog.

## 6. Crosswalk (`crosswalks/pdpa_iso27001.yaml`)

Curated pairs, each with an original rationale and `verification` status:
- Start entries at `verification: candidate` (drafted from catalog texts) unless a
  pairing is checked against cited references, in which case `verified`.
- Relationship vocabulary reused unchanged (`equivalent/superset/subset/partial`).
- Anchor mappings (candidates to verify): Security Principle (s9) ↔ ISO Annex A
  access control / cryptography / asset management classes; Notice & Disclosure
  principles ↔ information-transfer and documented-procedure controls.
- Auto-loaded by `load_crosswalks()`; schema-validated; no code registration.

## 7. Demo seed (`src/cli.py` + `data/example_pdpa_states.yaml`)

- Add `DEMO_Pdpa_NAME = "Demo Bank Berhad - PDPA Assessment"` and resolve key
  `"pdpa"`. Validate declared IDs against the catalog before any write (same
  validate-before-write guarantee).
- Ship `data/example_pdpa_states.yaml` with a handful of fictional declared states
  across the status vocabulary (implemented / partial / not_implemented), each
  with honest evidence text; no fabricated scores or owners.
- Seed it as a third assessment alongside ISO and RMiT; extend the JSON payload
  (`pdpa_declarations`, `pdpa_assessment_id`) and human output line.
- Risk register stays as-is (the undecided entry and standalone linkage are
  unchanged) — PDPA is an additional *assessment*, not a new risk source.

## 8. Tests (keep the gate green)

- `tests/test_framework_loader.py`: add `"pdpa"` to `EXPECTED_COUNTS` (real count),
  add it to `PARTIAL_SCOPE`, assert alias resolution (`"PDPA"`, `"Act 709"`).
- `tests/test_crosswalk.py` / `test_web.py`: the shipped PDPA crosswalk must load
  and appear in `available_pairs`; structure-only assertions (no pinned counts)
  where the existing tests already avoid them.
- `tests/test_demo_seed.py`: assert the third assessment exists, its framework key
  is `pdpa`, declaration count matches the example file, and every seeded ID is in
  the catalog; re-run guard still refuses a second seed.

## 9. Honesty rules enforced

- No verbatim statutory text anywhere (IDs/names factual; statements paraphrased).
- Amendment status stated accurately: A1727 in force (phased 2025); Regulations
  amendments still in consultation — not presented as settled.
- Catalog scope is `partial` and says what it does *not* cover; compliance
  percentages reflect mapped scope only.
- Demo data labelled fictional; undecided/standalone treatment semantics untouched.
- No probe→PDPA mappings (would be dishonest); deferred explicitly.

## 10. Rollout plan

Feature commit → version bump (`src/__init__.py` → 0.14.0) + CHANGELOG entry →
tag `v0.14.0` + push → NAS deploy (scp script to `/tmp`, `sed -i 's/\r$//'`, run,
delete) → verify dashboard health + PDPA assessment renders → publish GitHub
release with `--notes-file`. Test gate must be green before tagging.

## 11. Resolved / open questions

**Resolved — clause numbering.** The official bilingual reprint (Act 709, Reprint
2026, pdp.gov.my / AGC) places the seven principles in sections 6 through 12:
General=6, Notice & Choice=7, Disclosure=8, Security=9, Retention=10, Data
Integrity=11, Access=12. Section 5 lists them. The catalog uses this **6–12**
numbering; the header records it so reviewers can reconcile against English
summaries that sometimes offset by one.

**Resolved — owner go-ahead.** The owner approved the recommended defaults:
sections 6–12 canonical; crosswalk shipped as `candidate` pairs (verified subset
only where citations are solid); ~6 demo declarations spanning
implemented/partial/not_implemented. All three landed as specified.