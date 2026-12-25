# Crosswalk expansion — v0.23.0 specification

Data-only expansion after the completed six-feature roadmap: seven new curated
crosswalk files (`crosswalks/*.yaml`) plus a validation dev tool, with **zero
application code changes** — the loader globs `*.yaml`, so new pairs surface
through the existing engine and API automatically. Spec-first, like every prior
feature.

Grounding (all pairs hand-drafted from catalog clause texts):

- Every entry carries an original rationale written by this project; no verbatim
  text from any standard or statute is reproduced. Framework IDs and control
  titles are factual identifiers only (ISO/IEC standards are proprietary; the
  PDPA is Malaysian law — section IDs and principle names are factual).
- All seven new files ship as `verification: candidate` with **no**
  `verified_against` — proposed pairings, not yet SME-reviewed. Following the
  shipped `pdpa_iso27001.yaml` pattern ("Review record: none yet"), a file that
  has no review record must not render "Checked against:".

## 1. Goal

- Grow curated cross-framework coverage from 2 pairs / 23 entries to **9 pairs
  / 137 entries** (14 verified + 123 candidates).
- Make ISO 27001 the hub of the map: it is the *target* of bnm-rmit, PDPA and
  ISO 42001 pairings, and the *source* toward NIST SP 800-53, NIST CSF and CIS
  Controls.
- Form two readable chains:
  - **AI governance**: nist-ai-rmf → iso42001 → iso27001 (the shipped
    `iso42001_iso27001.yaml` direction means an AI-RMF control declared in an
    assessment walks the chain to its ISO 27001 counterparts).
  - **Malaysia stack**: pdpa → mas-trm → bnm-rmit, plus the shipped
    pdpa → iso27001 and bnm-rmit → iso27001.
- Keep every pairing honest: candidates are badged as such everywhere they
  appear; only SME-reviewed entries may ever be presented as authoritative.

## 2. Data model — unchanged (files only)

No database changes, no new tables or columns. New files live in
`crosswalks/`; the loader globs sorted `*.yaml`. Entry schema is exactly the
shipped one: `source`, `target`, `relationship`
(`equivalent|superset|subset|partial`, source relative to target), folded
`rationale`, `verification` (`candidate|verified`), optional
`verified_against` (string coerced to a one-item list).

The nine files after this release:

| File | Pair | Entries | Relationships | Verification |
|---|---|---|---|---|
| `bnm_rmit_iso27001.yaml` (shipped) | bnm-rmit → iso27001 | 14 | 11 partial, 2 superset, 1 subset | verified |
| `pdpa_iso27001.yaml` (shipped) | pdpa → iso27001 | 9 | 9 partial | candidate |
| `iso42001_iso27001.yaml` (new) | iso42001 → iso27001 | 24 | 24 partial | candidate |
| `iso27001_nist_sp800_53.yaml` (new) | iso27001 → nist-sp800-53 | 14 | 12 partial, 2 equivalent | candidate |
| `iso27001_nist_csf.yaml` (new) | iso27001 → nist-csf | 15 | 14 partial, 1 equivalent | candidate |
| `iso27001_cis_controls.yaml` (new) | iso27001 → cis-controls | 16 | 16 partial | candidate |
| `mas_trm_bnm_rmit.yaml` (new) | mas-trm → bnm-rmit | 22 | 22 partial | candidate |
| `pdpa_mas_trm.yaml` (new) | pdpa → mas-trm | 7 | 7 partial | candidate |
| `nist_ai_rmf_iso42001.yaml` (new) | nist-ai-rmf → iso42001 | 16 | 16 partial | candidate |

The only `equivalent` claims in the new files are the three strongest overlaps:
A.5.15 → AC-3 (access control), A.8.13 → CP-9 (information backup/recovery),
A.8.13 → PR.DS-11 (backups). Everything else is `partial` — overlap exists,
neither side fully contains the other.

Each new file's header banner states purpose, direction semantics, the
verification workflow, "Review record: none yet", and an honest-exclusions block
documenting what was deliberately *not* mapped (e.g. ISO 42001 AI-governance
clauses with no information-security counterpart; PDPA lawful-basis/consent
mechanics; mas-trm project-management clauses). Exclusion notes cite only IDs
that exist in the file's two catalogs — enforced by the validator (§9).

## 3. Engine — unchanged

`src/engines/crosswalk.py` is untouched:

- `load_crosswalks()` still globs sorted `*.yaml`; files load in that order, and
  per file outbound links are appended before inbound ones. The shipped
  bnm-rmit file therefore keeps `links[0] = 8.1 → A.5.4` (the test pin) — and
  no new file targets bnm-rmit 8.1 at all, so the pin is robust regardless of
  load order.
- Unresolvable counterpart IDs are silently skipped by the engine; the validator
  surfaces them instead (§9), which is how the `'9.3'` dead entry was caught
  during drafting (the iso42001 catalog uses sub-clause granularity
  `9.3.1`–`9.3.3`; there is no bare `9.3`).
- `build_crosswalk_report()` still splits summary counts by verification status;
  only `verified` entries feed derivation — candidates never fabricate
  authoritative mappings.

## 4. CLI — none

Crosswalks have no CLI surface (they are static curated data, surfaced through
the web API only). No CLI changes.

## 5. Web API — unchanged endpoints, new data surfaces

- `/api/assessments/{id}/crosswalk`: per-control matches now include the new
  pairs; each carries its verification status, and summary counts split
  verified vs candidate as before.
- `/api/unified`: curated entries for the new pairs appear with their status;
  `verified_against` is emitted only when present — the new files omit it, so
  no empty "Checked against:" is ever rendered.
- `/api/connections`: edges from the new pairs resolve against real catalog IDs
  (test-enforced); the keyword-theme unified-maturity view remains a separate
  heuristic, explicitly not authoritative equivalence.

## 6. Honesty notes (pinned in validator + tests)

1. All 114 new entries are `verification: candidate` — proposed pairings, shown
   with an explicit candidate badge; never presented as authoritative mappings.
2. New files omit `verified_against` entirely: an unreviewed pair cannot claim a
   review record. Flipping an entry to `verified` requires adding the cited
   references (validator-enforced, §9).
3. Rationales are original prose; no verbatim statutory or standard text in any
   file. IDs/titles are factual identifiers only.
4. Exclusion blocks document deliberate non-mappings with real catalog IDs only;
   nothing is force-fitted to an unrelated control (e.g. PDPA s12 access rights
   stay unmapped rather than paired with TRM 9.x access controls).
5. Duplicate-title CIS controls (3.12≡3.13, 6.7≡6.8) are not blindly mapped
   twice; the exclusion note says so.
6. Pins preserved: A.5.7 unmapped everywhere; bnm-rmit used as source only in
   the shipped file; nothing targets bnm-rmit 8.1; `links[0] = 8.1 → A.5.4`.
7. Derivation semantics unchanged: candidates never feed derived outputs, so
   honest zero-fill is preserved everywhere.

## 7. Dashboard — unchanged

The existing UI already renders candidate/verified badges and "Checked against:"
when refs exist. Zero new dashboard code; the dependency-free/offline posture
is untouched.

## 8. Demo seed — none

Crosswalks are static curated data, not seeded rows. The NAS workspace is not
touched or re-seeded by this release (deploy only pulls and rebuilds).

## 9. Tests + validation tooling

- **Test suite**: baseline **586 passed** unchanged (temp DB via `GRC_DB_PATH`;
  never `data/grc.db`). The crosswalk/unified/connections tests are
  count-independent for new pairs but enforce that every link ID resolves, so
  they would fail on a fabricated or dead ID.
- **`scripts/validate_crosswalks.py`** (new dev tool; stdlib + existing deps):
  per-file schema and ID resolution against all ten catalogs; the three pins of
  §6.6; comment honesty (every ID-like token in exclusion comments must exist in
  one of the file's two catalogs); and the verification-refs invariant
  (candidate ⇒ no `verified_against`; verified ⇒ refs present — durable across
  future SME review flips). Exits non-zero on any problem.
- **Drafting history** (what the checks caught, fixed before commit): a dead
  `source: '9.3'` entry in `iso42001_iso27001.yaml` (catalog has `9.3.1`–`9.3.3`;
  repointed to `9.3.1`, whose clause text matches the rationale); exclusion
  comments citing nonexistent `9.2` and `10.5` (repointed to `9.2.1/9.2.2` and
  the real `A.6.2.5 → A.8.32` pair); a mislabeled `6.3` ("change management" →
  its actual catalog title "Planning of changes"); two validator regex bugs
  (prefixed IDs like `MS-2.10` leaking bare numerics; `.x` shorthand leaking
  `A.7`).

## 10. Out of scope (deliberate)

- SME verification of any pair — flipping entries to `verified` with cited
  references is a future human act, not something this release claims.
- SoA generation stays ISO 27001-only; no SoA claims for PDPA, MAS TRM, BNM
  RMiT, CIS, CSF, SP 800-53 or ISO 42001 pairings.
- Automatic/ML pairing or bulk import — curated hand-checked pairs only.
- Reproducing verbatim standard or statutory text anywhere in the data files.
- Using bnm-rmit as a source outside the shipped file (test pin stays).
- Changing the unified-maturity keyword-theme heuristic into an equivalence
  claim — it remains a separate, labeled view.