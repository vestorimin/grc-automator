"""Pydantic domain models for framework controls and catalogs."""

from pydantic import BaseModel, Field


class Control(BaseModel):
    """A single assessable unit from a framework catalog.

    Depending on the framework this is an ISO 27001 Annex A control, a NIST CSF
    subcategory, a CIS safeguard, or a BNM RMiT clause. The unified shape lets
    every engine (gap analysis, mapping, AI retrieval) work across frameworks
    without special-casing.
    """

    id: str
    framework: str
    title: str = ""
    statement: str = ""  # requirement / outcome / description text
    parent: str | None = None  # theme (ISO), category (CSF), control (CIS), section (RMiT)
    extra: dict = Field(default_factory=dict)


class FrameworkCatalog(BaseModel):
    """A loaded framework YAML catalog with unified metadata."""

    framework: str
    name: str
    version: str
    publisher: str
    source_url: str = ""
    license: str = ""
    verified_date: str = ""
    unit: str = "control"  # what one Control represents: control/subcategory/clause/safeguard
    scope_status: str = "complete"  # complete | partial — does the catalog cover the whole standard?
    scope_label: str = ""  # short honest label for partial scopes, e.g. "Active base controls only"
    scope_detail: str = ""  # what is and is not mapped; shown next to compliance percentages
    controls: list[Control] = Field(default_factory=list)

    def get(self, control_id: str) -> Control | None:
        """Return a control by ID, or None if absent."""
        for c in self.controls:
            if c.id == control_id:
                return c
        return None