"""Load the verified framework YAML catalogs into unified FrameworkCatalog objects.

Each framework file has a different native shape (ISO themes+controls, CSF
functions/categories/subcategories, RMiT sections+clauses, CIS controls with
nested safeguards, AI-governance functions/clauses/Annex A). This module
normalises all of them into the same Control model so engines never
special-case a framework.
"""

import yaml

from ..models.control import Control, FrameworkCatalog
from .config import FRAMEWORKS_DIR

# Canonical keys -> file names in frameworks/
FRAMEWORK_FILES = {
    "iso27001": "iso27001.yaml",
    "nist-csf": "nist_csf.yaml",
    "bnm-rmit": "bnm_rmit.yaml",
    "cis-controls": "cis_controls.yaml",
    "nist-ai-rmf": "nist_ai_rmf.yaml",
    "iso42001": "iso42001.yaml",
    "genai-profile": "genai_profile.yaml",
    "nist-sp800-53": "nist_sp800_53.yaml",
    "mas-trm": "mas_trm.yaml",
    "pdpa": "pdpa.yaml",
}

# Friendly aliases (matched after lowercasing and stripping non-alphanumerics).
ALIASES = {
    "iso27001": {"iso", "iso27001", "27001", "isoiec27001", "iso270012022"},
    "nist-csf": {"csf", "nistcsf", "nist", "csf2", "csf20", "nistcsf20", "csf2point0"},
    "bnm-rmit": {"rmit", "bnm", "bnmrmit"},
    "cis-controls": {"cis", "ciscontrols", "cisv8", "cis8", "ciscontrols8", "cisv81"},
    "nist-ai-rmf": {"rmf", "airmf", "nistairmf", "airmfrmf", "airmf10", "nistairmf10"},
    "iso42001": {"iso42001", "42001", "isoiec42001", "iso420012023"},
    "genai-profile": {
        "genai", "genaiprofile", "gaiprofile", "generativeai", "generativeaiprofile",
        "nistgenai", "nistgenerativeaiprofile", "genaiplaybook",
    },
    "nist-sp800-53": {
        "sp80053", "nistsp80053", "80053", "nistsp80053rev5", "sp80053rev5",
        "sp80053r5", "securityandprivacycontrols",
    },
    "mas-trm": {
        "trm", "mas", "mastrm", "mastrmguidelines", "technologyriskmanagement",
        "masguidelines",
    },
    "pdpa": {
        "pdpa", "act709", "pdpa2010", "pdp", "personaldataprotectionact",
        "personaldataprotectionact2010", "pdpaamendment", "acta1727",
    },
}


def resolve_framework_key(user_input: str) -> str:
    """Map a user-supplied framework name/alias to a canonical key."""
    normalized = "".join(ch for ch in user_input.lower() if ch.isalnum())
    for key, aliases in ALIASES.items():
        if normalized == key or normalized in aliases:
            return key
    raise ValueError(
        f"Unknown framework '{user_input}'. Available: {', '.join(sorted(FRAMEWORK_FILES))}"
    )


def load_framework(key: str) -> FrameworkCatalog:
    """Load one framework catalog by canonical key."""
    if key not in FRAMEWORK_FILES:
        raise KeyError(f"No framework file registered for key '{key}'")
    path = FRAMEWORKS_DIR / FRAMEWORK_FILES[key]
    data = yaml.safe_load(path.read_text(encoding="utf-8"))

    scope = data.get("scope") or {}
    base = {
        "framework": key,
        "name": data["name"],
        "version": str(data.get("version", "")),
        "publisher": data.get("publisher", ""),
        "source_url": data.get("source_url", ""),
        "license": data.get("license", ""),
        "verified_date": str(data.get("verified_date", "")),
        "scope_status": scope.get("status", "complete"),
        "scope_label": scope.get("label", ""),
        "scope_detail": scope.get("detail", ""),
    }

    if key == "iso27001":
        theme_names = {t["id"]: t["name"] for t in data.get("themes", [])}
        controls = [
            Control(
                id=c["id"],
                framework=key,
                title=c["title"],
                statement=c["description"],
                parent=c.get("theme"),
                extra={
                    "category": c.get("category"),
                    "parent_label": theme_names.get(c.get("theme"), ""),
                },
            )
            for c in data["controls"]
        ]
        unit = "control"
    elif key == "nist-csf":
        controls = []
        for func in data["functions"]:
            for cat in func["categories"]:
                for sub in cat["subcategories"]:
                    controls.append(
                        Control(
                            id=sub["id"],
                            framework=key,
                            title=cat["name"],
                            statement=sub["outcome"],
                            parent=cat["id"],
                            extra={
                                "function": func["id"],
                                "function_name": func["name"],
                                "parent_label": cat["name"],
                            },
                        )
                    )
        unit = "subcategory"
    elif key == "bnm-rmit":
        section_titles = {s["id"]: s["title"] for s in data["sections"]}
        controls = [
            Control(
                id=c["id"],
                framework=key,
                title=section_titles.get(c["section"], ""),
                statement=c["requirement"],
                parent=str(c["section"]),
                extra={
                    "section_title": section_titles.get(c["section"], ""),
                    "type": c["type"],  # S = mandatory, G = guidance
                    "parent_label": section_titles.get(c["section"], ""),
                },
            )
            for c in data["clauses"]
        ]
        unit = "clause"
    elif key == "cis-controls":
        controls = []
        for ctrl in data["controls"]:
            for sg in ctrl["safeguards"]:
                controls.append(
                    Control(
                        id=sg["id"],
                        framework=key,
                        title=sg["title"],
                        statement=sg["statement"],
                        parent=ctrl["id"],
                        extra={
                            "implementation_groups": sg.get("implementation_groups"),
                            "security_functions": sg.get("security_functions"),
                            "asset_type": sg.get("asset_type"),
                            "parent_label": ctrl["name"],
                        },
                    )
                )
        unit = "safeguard"
    elif key == "nist-ai-rmf":
        # 72 subcategories grouped by RMF function for browsing/reporting.
        controls = []
        for func in data["functions"]:
            for cat in func["categories"]:
                for sub in cat["subcategories"]:
                    controls.append(
                        Control(
                            id=sub["id"],
                            framework=key,
                            title=sub["title"],
                            statement=sub["outcome"],
                            parent=cat["id"],
                            extra={
                                "function": func["id"],
                                "function_name": func["name"],
                                "parent_label": func["name"],
                            },
                        )
                    )
        unit = "subcategory"
    elif key == "genai-profile":
        # 212 GenAI actions; each action inherits its RMF subcategory parent
        # and the subcategory's AI actor tasks. Grouped by RMF function.
        controls = []
        for func in data["functions"]:
            for sub in func["subcategories"]:
                for act in sub["actions"]:
                    controls.append(
                        Control(
                            id=act["id"],
                            framework=key,
                            title=sub["title"],
                            statement=act["text"],
                            parent=sub["id"],
                            extra={
                                "function": func["id"],
                                "function_name": func["name"],
                                "risks": act.get("risks"),
                                "actor_tasks": sub.get("actor_tasks"),
                                "parent_label": func["name"],
                            },
                        )
                    )
        unit = "action"
    elif key == "iso42001":
        # 30 leaf clauses (grouped by top-level clause) + 38 Annex A controls
        # (grouped by objective group; A.6 subgroups carry their own titles).
        clause_titles = {g["id"]: g["title"] for g in data.get("clause_groups", [])}
        annex_titles = {g["id"]: g["title"] for g in data.get("annex_a_groups", [])}
        controls = [
            Control(
                id=c["id"],
                framework=key,
                title=c["title"],
                statement=c["description"],
                parent=c["clause"],
                extra={
                    "parent_label": clause_titles.get(c["clause"], ""),
                    # Standard-sanctioned cross-references (e.g. 6.1.2 <-> 8.2),
                    # preserved for the coverage-ripple mapping view.
                    "related": [str(r) for r in (c.get("related") or [])],
                },
            )
            for c in data["clauses"]
        ]
        controls.extend(
            Control(
                id=c["id"],
                framework=key,
                title=c["title"],
                statement=c["description"],
                parent=c["group"],
                extra={"parent_label": annex_titles.get(c["group"], "")},
            )
            for c in data["annex_a_controls"]
        )
        unit = "requirement"
    elif key == "nist-sp800-53":
        # 300 active base controls grouped by the 20 control families.
        family_names = {f["id"]: f["name"] for f in data.get("families", [])}
        controls = [
            Control(
                id=c["id"],
                framework=key,
                title=c["title"],
                statement=c["statement"],
                parent=c.get("family"),
                extra={"parent_label": family_names.get(c.get("family"), "")},
            )
            for c in data["controls"]
        ]
        unit = "control"
    elif key == "mas-trm":
        # 64 units: 61 subsections (Sections 3-15) + Annexes A/B/C. Each clause
        # carries its own verbatim heading title; there is no S/G type split
        # because TRM is guidance throughout ("should" language).
        section_titles = {str(s["id"]): s["title"] for s in data.get("sections", [])}
        controls = [
            Control(
                id=str(c["id"]),
                framework=key,
                title=c["title"],
                statement=c["requirement"],
                parent=str(c["section"]),
                extra={
                    "parent_label": section_titles.get(str(c["section"]), ""),
                },
            )
            for c in data["clauses"]
        ]
        unit = "clause"
    elif key == "pdpa":
        # 11 units: the seven Personal Data Protection Principles (ss 6-12) plus
        # four assessable duties introduced/reshaped by Amendment Act A1727.
        section_titles = {str(s["id"]): s["title"] for s in data.get("sections", [])}
        controls = [
            Control(
                id=str(c["id"]),
                framework=key,
                title=c["title"],
                statement=c["requirement"],
                parent=str(c["section"]),
                extra={
                    "parent_label": section_titles.get(str(c["section"]), ""),
                },
            )
            for c in data["clauses"]
        ]
        unit = "clause"
    else:  # pragma: no cover — guarded by the key check above
        raise KeyError(f"No parser for framework '{key}'")

    ids = [c.id for c in controls]
    assert len(ids) == len(set(ids)), f"duplicate control IDs in {key}"
    return FrameworkCatalog(**base, unit=unit, controls=controls)


def load_all() -> dict[str, FrameworkCatalog]:
    """Load every registered framework catalog, keyed by canonical key."""
    return {key: load_framework(key) for key in FRAMEWORK_FILES}