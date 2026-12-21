"""Generate frameworks/iso42001.yaml — ISO/IEC 42001:2023 reference catalog.

Structure verified 2026-12-21 against authoritative enumerations (research report
Appendix A / clause table): clauses 4-10 with 30 leaf subclauses, plus Annex A
Table A.1 with 38 controls across 9 objective groups (A.6 two-tier: A.6.1 x2 +
A.6.2 x7). Annex B is guidance and is excluded.

Licensing: ISO/IEC 42001:2023 is proprietary (CHF 225). Control/clause IDs and
short titles are factual identifiers; ALL descriptions below are original
practitioner-written paraphrases by this project — no verbatim standard text.
"""

import sys
from pathlib import Path

import yaml

OUT = Path(__file__).resolve().parent.parent / "frameworks" / "iso42001.yaml"


def fail(msg: str) -> None:
    print(f"GATE FAILED: {msg}", file=sys.stderr)
    raise SystemExit(1)


# ---------------------------------------------------------------------------
# Clauses 4-10 (top-level groups + leaf subclauses). Containers 6.1, 9.2, 9.3
# are NOT units — their leaves are. 6.1.2-6.1.4 (Plan: define/establish) and
# 8.2-8.4 (Do: perform) are distinct units cross-referenced via `related`.
# ---------------------------------------------------------------------------

CLAUSE_GROUPS = [
    {"id": "4", "title": "Context of the organization"},
    {"id": "5", "title": "Leadership"},
    {"id": "6", "title": "Planning"},
    {"id": "7", "title": "Support"},
    {"id": "8", "title": "Operation"},
    {"id": "9", "title": "Performance evaluation"},
    {"id": "10", "title": "Improvement"},
]

CLAUSES = [
    # Clause 4 — Context (4 leaves)
    {"id": "4.1", "clause": "4", "title": "Understanding the organization and its context",
     "description": "The organization determines the external and internal issues that are relevant to its purpose and that affect the intended outcomes of its AI management system, so the system is designed around the realities in which it will operate."},
    {"id": "4.2", "clause": "4", "title": "Needs and expectations of interested parties",
     "description": "The needs and expectations of relevant interested parties — regulators, affected individuals, customers, and society — are determined, and those that can be complied with through the AI management system are taken into account."},
    {"id": "4.3", "clause": "4", "title": "Scope of the AIMS",
     "description": "The boundaries and applicability of the AI management system are defined — which AI systems, activities, and locations it covers — so scope is unambiguous to auditors and stakeholders."},
    {"id": "4.4", "clause": "4", "title": "AI management system",
     "description": "The organization establishes and operates an AI management system with the processes and interactions needed to achieve its intended outcomes, treating it as a living system rather than a one-off project."},
    # Clause 5 — Leadership (3 leaves)
    {"id": "5.1", "clause": "5", "title": "Leadership and commitment",
     "description": "Top management demonstrates leadership and commitment: it takes accountability for AI management system outcomes, ensures the AI policy and objectives fit business strategy, provides resources, and promotes a culture of responsible AI use."},
    {"id": "5.2", "clause": "5", "title": "Policy",
     "description": "Top management establishes an AI policy that fits the organization's purpose and context, sets direction for AI objectives, commits the organization to its obligations, and is shared with everyone who needs it."},
    {"id": "5.3", "clause": "5", "title": "Organizational roles, responsibilities and authorities",
     "description": "Roles, responsibilities, and authorities for the AI management system are assigned and communicated so accountability for responsible AI is clear across the organization."},
    # Clause 6 — Planning (6 leaves; 6.1/9.2/9.3-style containers excluded)
    {"id": "6.1.1", "clause": "6", "title": "General (actions to address risks and opportunities)",
     "description": "The organization determines the risks and opportunities that must be addressed so the AI management system can achieve its intended outcomes, prevent or reduce undesired effects, and drive improvement — the planning entry point for AI risk work."},
    {"id": "6.1.2", "clause": "6", "title": "AI risk assessment",
     "description": "The organization defines and establishes the criteria for its AI risk assessment process: how risks are identified and analyzed, which scales and thresholds apply, and what outputs must be recorded. This is the Plan side; clause 8.2 governs performing the assessment.",
     "related": ["8.2"]},
    {"id": "6.1.3", "clause": "6", "title": "AI risk treatment",
     "description": "The organization defines and establishes criteria for selecting and implementing AI risk treatment options: how options are compared against risk criteria, what residual-risk acceptance rules apply, and what statements of applicability must be produced. Clause 8.3 governs carrying out the treatment.",
     "related": ["8.3"]},
    {"id": "6.1.4", "clause": "6", "title": "AI system impact assessment",
     "description": "The organization defines and establishes when and how AI system impact assessments are performed: which impacts on individuals, groups, and society are considered, what criteria trigger an assessment, and how results feed decisions. Clause 8.4 governs performing the assessment.",
     "related": ["8.4"]},
    {"id": "6.2", "clause": "6", "title": "AIMS objectives and planning to achieve them",
     "description": "AI management system objectives are established at relevant functions and levels, are measurable where feasible, and are planned together with the resources, responsibilities, and timelines needed to achieve them."},
    {"id": "6.3", "clause": "6", "title": "Planning of changes",
     "description": "Changes to the AI management system are carried out in a planned manner: purpose, potential consequences, resource implications, and system integrity are considered before changes are implemented."},
    # Clause 7 — Support (5 leaves)
    {"id": "7.1", "clause": "7", "title": "Resources",
     "description": "The resources needed for the AI management system — people, tooling, compute, and data — are determined and provided so responsible AI outcomes can be sustained."},
    {"id": "7.2", "clause": "7", "title": "Competence",
     "description": "The competence needed for people affecting AI performance is determined; they are made competent through training or experience, and evidence of competence is retained."},
    {"id": "7.3", "clause": "7", "title": "Awareness",
     "description": "People working under the AI management system are made aware of the AI policy, their contribution to it, the impacts of non-conformance, and how their work supports responsible AI outcomes."},
    {"id": "7.4", "clause": "7", "title": "Communication",
     "description": "What needs to be communicated about the AI management system, when, to whom, and how — internally and externally — is determined, and received feedback is acted on."},
    {"id": "7.5", "clause": "7", "title": "Documented information",
     "description": "The AI management system documents and retains the information the organization needs for effectiveness, controlled for availability, suitability, and protection."},
    # Clause 8 — Operation (4 leaves; Do side of 6.1.x)
    {"id": "8.1", "clause": "8", "title": "Operational planning and control",
     "description": "The processes needed to meet AI management system requirements are planned, implemented, and controlled, including criteria for processes and their successful outcome, and control over externally provided processes, products, and services."},
    {"id": "8.2", "clause": "8", "title": "AI risk assessment",
     "description": "The AI risk assessment process defined in 6.1.2 is performed at each stage of the AI system life cycle: risks to individuals, groups, and society are identified and analyzed against the established criteria, and results are retained as evidence.",
     "related": ["6.1.2"]},
    {"id": "8.3", "clause": "8", "title": "AI risk treatment",
     "description": "The AI risk treatment options and controls selected under the process defined in 6.1.3 are implemented: risks are addressed per plan, residual risks are recorded, and a statement of applicability is produced where required.",
     "related": ["6.1.3"]},
    {"id": "8.4", "clause": "8", "title": "AI system impact assessment",
     "description": "AI system impact assessments are performed as defined in 6.1.4 whenever triggered: impacts on individuals, groups, and society are evaluated against criteria, and results inform decisions about development, deployment, or continued use.",
     "related": ["6.1.4"]},
    # Clause 9 — Performance evaluation (6 leaves; containers 9.2/9.3 excluded)
    {"id": "9.1", "clause": "9", "title": "Monitoring, measurement, analysis and evaluation",
     "description": "What is monitored and measured in the AI management system and its AI systems, the methods, when results are analyzed and evaluated, and when outputs are communicated are all planned, with evidence retained."},
    {"id": "9.2.1", "clause": "9", "title": "General (internal audit)",
     "description": "The organization plans and runs internal audits of its AI management system at planned intervals, using objective audit criteria, to learn whether the system conforms to requirements and works in practice."},
    {"id": "9.2.2", "clause": "9", "title": "Internal audit program",
     "description": "A defined audit programme covers why, what, how, how often, and who audits; it scales with the importance of the processes audited and builds on findings from earlier audits."},
    {"id": "9.3.1", "clause": "9", "title": "General (management review)",
     "description": "Top management reviews the AI management system at planned intervals to ensure its continuing suitability, adequacy, effectiveness, and alignment with strategic direction."},
    {"id": "9.3.2", "clause": "9", "title": "Management review inputs",
     "description": "Management reviews draw on defined inputs: status of actions from previous reviews, shifts in external and internal context, performance information such as feedback trends and audit results, and opportunities for improvement."},
    {"id": "9.3.3", "clause": "9", "title": "Management review results",
     "description": "Review outcomes are recorded as decisions on what needs to change — improvements to the AI management system and its resources — so conclusions drive action rather than sitting in minutes."},
    # Clause 10 — Improvement (2 leaves)
    {"id": "10.1", "clause": "10", "title": "Continual improvement",
     "description": "The organization actively looks for ways to make the AI management system better over time — finding problems, fixing root causes, and raising the system's fitness as context and AI practice evolve."},
    {"id": "10.2", "clause": "10", "title": "Nonconformity and corrective action",
     "description": "When a nonconformity occurs, the organization reacts to control it, evaluates the cause so it does not recur, implements corrective action proportionate to the risk, and reviews effectiveness."},
]

# ---------------------------------------------------------------------------
# Annex A — Table A.1: 9 objective groups (A.2-A.10); A.6 is two-tier with
# sub-objectives A.6.1 and A.6.2. No `.1` control IDs exist in the table.
# Objective statements are paraphrased (proprietary standard).
# ---------------------------------------------------------------------------

ANNEX_A_GROUPS = [
    {"id": "A.2", "title": "Policies related to AI",
     "objective": "Sets management direction for AI systems so that policies support business requirements."},
    {"id": "A.3", "title": "Internal organization",
     "objective": "Establishes accountability so the organization's responsible approach to implementing, operating, and managing AI systems is upheld internally."},
    {"id": "A.4", "title": "Resources for AI systems",
     "objective": "Ensures the organization accounts for the resources behind its AI systems — components, assets, data, tooling, compute, and people — so risks and impacts can be fully understood and addressed."},
    {"id": "A.5", "title": "Assessing impacts of AI systems",
     "objective": "Assesses AI system impacts on individuals, groups, and society throughout the life cycle."},
    {"id": "A.6", "title": "AI system life cycle",
     "objective": "Governs the AI system life cycle through two sub-objectives: management guidance for development (A.6.1) and stage-by-stage criteria (A.6.2)."},
    {"id": "A.6.1", "title": "Management guidance for AI system development", "parent_group": "A.6",
     "objective": "Ensures objectives are identified and documented and processes are implemented for the responsible design and development of AI systems."},
    {"id": "A.6.2", "title": "AI system life cycle", "parent_group": "A.6",
     "objective": "Defines criteria and requirements for each stage of the AI system life cycle."},
    {"id": "A.7", "title": "Data for AI systems",
     "objective": "Ensures the organization understands the role and impacts of data in AI systems across application, development, provision, and use throughout their life cycles."},
    {"id": "A.8", "title": "Information for interested parties of AI systems",
     "objective": "Ensures relevant interested parties have the information they need to understand and assess risks and their impacts, both positive and negative."},
    {"id": "A.9", "title": "Use of AI systems",
     "objective": "Ensures AI systems are used responsibly and in line with organizational policies."},
    {"id": "A.10", "title": "Third-party and customer relationships",
     "objective": "Ensures responsibilities are understood and accountability maintained, with risks appropriately apportioned, when third parties are involved at any stage of the AI system life cycle."},
]

ANNEX_A_CONTROLS = [
    # A.2 Policies related to AI (3)
    {"id": "A.2.2", "group": "A.2", "title": "AI policy",
     "description": "A documented AI policy is established, maintained, and communicated, covering the organization's objectives, principles, and commitments for responsible AI and their alignment with business requirements."},
    {"id": "A.2.3", "group": "A.2", "title": "Alignment with other organizational policies",
     "description": "The AI policy is kept consistent with, and cross-referenced to, other relevant organizational policies — information security, privacy, ethics, risk — so guidance does not conflict."},
    {"id": "A.2.4", "group": "A.2", "title": "Review of the AI policy",
     "description": "The AI policy is reviewed at planned intervals and after significant changes to ensure its continuing suitability, adequacy, and alignment with business and regulatory requirements."},
    # A.3 Internal organization (2)
    {"id": "A.3.2", "group": "A.3", "title": "AI roles and responsibilities",
     "description": "Roles and responsibilities for the development, operation, and use of AI systems are defined and assigned so accountability for responsible AI is clear."},
    {"id": "A.3.3", "group": "A.3", "title": "Reporting of concerns",
     "description": "Channels are provided for personnel and other stakeholders to report AI-related concerns, risks, or misconduct, with protection against retaliation and follow-up on reports."},
    # A.4 Resources for AI systems (5)
    {"id": "A.4.2", "group": "A.4", "title": "Resource documentation",
     "description": "The resources required to develop, operate, and govern AI systems are identified and documented so they can be planned, allocated, and reviewed."},
    {"id": "A.4.3", "group": "A.4", "title": "Data resources",
     "description": "Data resources used by AI systems — training, validation, and operational data — are identified, documented, and managed for quality and rights."},
    {"id": "A.4.4", "group": "A.4", "title": "Tooling resources",
     "description": "Tools, models, frameworks, and other software components used in AI systems are identified and documented, including provenance and licensing constraints."},
    {"id": "A.4.5", "group": "A.4", "title": "System and computing resources",
     "description": "Computing infrastructure and system resources needed to build, run, and monitor AI systems are planned and provisioned appropriately."},
    {"id": "A.4.6", "group": "A.4", "title": "Human resources",
     "description": "The human resources — skills, staffing, and expertise — needed for responsible AI development and operation are identified and secured."},
    # A.5 Assessing impacts of AI systems (4)
    {"id": "A.5.2", "group": "A.5", "title": "AI system impact assessment process",
     "description": "A defined process assesses the impacts of AI systems on individuals, groups, and society, with criteria, triggers, methods, and responsibilities established."},
    {"id": "A.5.3", "group": "A.5", "title": "Documentation of AI system impact assessments",
     "description": "Impact assessment results are documented and retained — assumptions, scope, findings, and decisions taken — so assessments can be reviewed and audited."},
    {"id": "A.5.4", "group": "A.5", "title": "Assessing AI system impact on individuals or groups of individuals",
     "description": "Assessments consider how the AI system affects specific individuals or groups — rights, fairness, safety, well-being — not only aggregate societal effects."},
    {"id": "A.5.5", "group": "A.5", "title": "Assessing societal impacts of AI systems",
     "description": "Assessments extend to broader societal impacts — equity, human rights, democratic processes, sustainability — where the AI system operates at scale."},
    # A.6 AI system life cycle — two-tier (2 + 7)
    {"id": "A.6.1.2", "group": "A.6.1", "title": "Objectives for responsible development of AI system",
     "description": "Objectives for the responsible design and development of each AI system are identified, documented, and used to guide development decisions."},
    {"id": "A.6.1.3", "group": "A.6.1", "title": "Processes for responsible AI system design and development",
     "description": "Processes for designing and developing AI systems responsibly are implemented, covering requirements, testing, documentation, and approval before deployment."},
    {"id": "A.6.2.2", "group": "A.6.2", "title": "AI system requirements and specification",
     "description": "Requirements and specifications for the AI system — functional, performance, trustworthiness, and safety — are defined and documented for each life-cycle stage."},
    {"id": "A.6.2.3", "group": "A.6.2", "title": "Documentation of AI system design and development",
     "description": "Design and development decisions, architecture, data choices, model selection, and known limitations are documented throughout development."},
    {"id": "A.6.2.4", "group": "A.6.2", "title": "AI system verification and validation",
     "description": "The AI system is verified and validated against its requirements and intended use, with results recorded before deployment decisions are made."},
    {"id": "A.6.2.5", "group": "A.6.2", "title": "AI system deployment",
     "description": "Deployment is planned and controlled: release criteria are met, human oversight is in place, and rollback or shutdown paths exist if problems emerge."},
    {"id": "A.6.2.6", "group": "A.6.2", "title": "AI system operation and monitoring",
     "description": "AI systems are operated and monitored in production against defined criteria, with performance, drift, and incident signals tracked over time."},
    {"id": "A.6.2.7", "group": "A.6.2", "title": "AI system technical documentation",
     "description": "Technical documentation describing the AI system — design, data, model behavior, interfaces, constraints — is maintained so it can be understood, operated, and assessed by others."},
    {"id": "A.6.2.8", "group": "A.6.2", "title": "AI system recording of event logs",
     "description": "Event logs relevant to the AI system's operation, security, and incidents are recorded, retained, and protected for traceability and audit."},
    # A.7 Data for AI systems (5)
    {"id": "A.7.2", "group": "A.7", "title": "Data for development and enhancement of AI system",
     "description": "Data used to develop and enhance AI systems is managed for relevance, quality, representativeness, and rights clearance."},
    {"id": "A.7.3", "group": "A.7", "title": "Acquisition of data",
     "description": "Processes govern how data is acquired — sourcing, licensing, consent, third-party terms — so legal and ethical requirements are met."},
    {"id": "A.7.4", "group": "A.7", "title": "Quality of data for AI systems",
     "description": "Data quality criteria — accuracy, completeness, bias, freshness — are defined and applied to data used in AI systems."},
    {"id": "A.7.5", "group": "A.7", "title": "Data provenance",
     "description": "The origin, lineage, and handling history of data used in AI systems is recorded so provenance can be traced and disputes investigated."},
    {"id": "A.7.6", "group": "A.7", "title": "Data preparation",
     "description": "Data preparation steps — cleaning, labeling, transformation, splitting — are documented and controlled so results are reproducible and auditable."},
    # A.8 Information for interested parties of AI systems (4)
    {"id": "A.8.2", "group": "A.8", "title": "System documentation and information for users",
     "description": "Documentation and information are provided to users so they understand the AI system's purpose, capabilities, limitations, and safe use."},
    {"id": "A.8.3", "group": "A.8", "title": "External reporting",
     "description": "The organization reports externally on its AI management system and AI system performance where required or expected — to regulators, customers, and the public."},
    {"id": "A.8.4", "group": "A.8", "title": "Communication of incidents",
     "description": "Processes exist to communicate AI-related incidents and failures to affected parties, regulators, and other interested parties in a timely manner."},
    {"id": "A.8.5", "group": "A.8", "title": "Information for interested parties",
     "description": "Relevant interested parties receive the information they need to understand and assess the risks and impacts of AI systems, both positive and negative."},
    # A.9 Use of AI systems (3)
    {"id": "A.9.2", "group": "A.9", "title": "Processes for responsible use of AI systems",
     "description": "Processes govern the responsible use of AI systems within the organization, including acceptable use, human oversight, and escalation when misuse is detected."},
    {"id": "A.9.3", "group": "A.9", "title": "Objectives for responsible use of AI system",
     "description": "Objectives for the responsible use of each AI system are established and communicated to those who operate or rely on it."},
    {"id": "A.9.4", "group": "A.9", "title": "Intended use of the AI system",
     "description": "The intended use of the AI system is documented, and uses outside that intent — including emergent or misuse scenarios — are identified and controlled."},
    # A.10 Third-party and customer relationships (3)
    {"id": "A.10.2", "group": "A.10", "title": "Allocating responsibilities",
     "description": "Responsibilities between the organization and third parties are allocated and documented at each stage of the AI system life cycle, with accountability retained."},
    {"id": "A.10.3", "group": "A.10", "title": "Suppliers",
     "description": "Suppliers of AI systems, components, data, and services are assessed and managed so their contributions meet the organization's responsible-AI requirements."},
    {"id": "A.10.4", "group": "A.10", "title": "Customers",
     "description": "Relationships with customers of AI systems define responsibilities, information sharing, and incident handling so risks are appropriately apportioned."},
]

EXPECTED_CLAUSE_COUNTS = {"4": 4, "5": 3, "6": 6, "7": 5, "8": 4, "9": 6, "10": 2}
EXPECTED_ANNEX_GROUP_COUNTS = {
    "A.2": 3, "A.3": 2, "A.4": 5, "A.5": 4, "A.6.1": 2, "A.6.2": 7,
    "A.7": 5, "A.8": 4, "A.9": 3, "A.10": 3,
}


def main() -> None:
    # ---- structural gates -------------------------------------------------
    if len(CLAUSE_GROUPS) != 7:
        fail(f"expected 7 clause groups, got {len(CLAUSE_GROUPS)}")

    per_clause: dict[str, int] = {}
    seen_ids: set[str] = set()
    for c in CLAUSES:
        if c["id"] in seen_ids:
            fail(f"duplicate clause id {c['id']}")
        seen_ids.add(c["id"])
        per_clause[c["clause"]] = per_clause.get(c["clause"], 0) + 1
        if not c["description"].strip():
            fail(f"clause {c['id']}: empty description")
        for rel in c.get("related", []):
            partner = next((x for x in CLAUSES if x["id"] == rel), None)
            if partner is None or c["id"] not in partner.get("related", []):
                fail(f"clause {c['id']}: cross-reference to {rel} is not mutual")
    if per_clause != EXPECTED_CLAUSE_COUNTS:
        fail(f"per-clause leaf counts mismatch: {per_clause}")
    if len(CLAUSES) != 30:
        fail(f"expected 30 leaf clauses, got {len(CLAUSES)}")

    # Annex A groups: 9 top-level + 2 sub-objectives under A.6
    top_groups = [g for g in ANNEX_A_GROUPS if "parent_group" not in g]
    sub_groups = [g for g in ANNEX_A_GROUPS if "parent_group" in g]
    if len(top_groups) != 9 or len(sub_groups) != 2:
        fail(f"expected 9 top groups + 2 sub-objectives, got {len(top_groups)} + {len(sub_groups)}")
    group_ids = {g["id"] for g in ANNEX_A_GROUPS}
    if len(group_ids) != len(ANNEX_A_GROUPS):
        fail("duplicate Annex A group ids")

    per_group: dict[str, int] = {}
    annex_seen: set[str] = set()
    for c in ANNEX_A_CONTROLS:
        if c["id"] in annex_seen:
            fail(f"duplicate Annex A control id {c['id']}")
        annex_seen.add(c["id"])
        if c["group"] not in group_ids:
            fail(f"control {c['id']}: unknown parent group {c['group']}")
        # No `.1` control IDs exist in Table A.1 — gate the quirk explicitly.
        if c["id"].endswith(".1"):
            fail(f"control {c['id']}: Table A.1 has no .1 IDs")
        per_group[c["group"]] = per_group.get(c["group"], 0) + 1
        if not c["description"].strip():
            fail(f"control {c['id']}: empty description")
    if per_group != EXPECTED_ANNEX_GROUP_COUNTS:
        fail(f"per-group control counts mismatch: {per_group}")
    if len(ANNEX_A_CONTROLS) != 38:
        fail(f"expected 38 Annex A controls, got {len(ANNEX_A_CONTROLS)}")

    # ---- build YAML -------------------------------------------------------
    doc = {
        "framework": "iso-42001-2023",
        "name": "ISO/IEC 42001:2023 AI Management System Reference",
        "version": "2023",
        "publisher": "ISO/IEC",
        "source_url": "https://www.iso.org/standard/81230",
        "license": "proprietary (IDs/titles used as factual identifiers; descriptions are original work)",
        "verified_date": "2026-12-22",
        "clause_groups": CLAUSE_GROUPS,
        "clauses": CLAUSES,
        "annex_a_groups": ANNEX_A_GROUPS,
        "annex_a_controls": ANNEX_A_CONTROLS,
    }

    header = (
        "# =============================================================================\n"
        "# ISO/IEC 42001:2023 — AI management system reference catalog\n"
        "# Clause and control IDs/titles are factual identifiers verified against\n"
        "#   authoritative enumerations on 2026-12-22 (clauses 4-10: 30 leaf subclauses;\n"
        "#   Annex A Table A.1: 38 controls / 9 objective groups, A.6 two-tier 2+7).\n"
        "# ISO/IEC 42001:2023 is proprietary (CHF 225): NO verbatim standard text is\n"
        "#   reproduced. All descriptions and objective statements are original\n"
        "#   practitioner-written paraphrases by this project.\n"
        "# Annex A controls are reference, not universally mandatory (per A.1 General):\n"
        "#   organizations may design their own controls (see 6.1.3).\n"
        "# Annex B (implementation guidance) is excluded — guidance, not requirements.\n"
        "# Clauses 6.1.2-6.1.4 (Plan: define/establish) and 8.2-8.4 (Do: perform) are\n"
        "#   kept as distinct units with mutual cross-references, never merged.\n"
        "# =============================================================================\n"
    )
    body = yaml.dump(doc, sort_keys=False, allow_unicode=True, width=4096)
    OUT.write_text(header + body, encoding="utf-8")
    print(f"wrote {OUT} ({len(body)} chars)")
    print(f"clause_groups={len(CLAUSE_GROUPS)} clauses={len(CLAUSES)} "
          f"annex_a_groups={len(ANNEX_A_GROUPS)} annex_a_controls={len(ANNEX_A_CONTROLS)}")


if __name__ == "__main__":
    main()