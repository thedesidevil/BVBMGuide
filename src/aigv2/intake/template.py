import re
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from pydantic import BaseModel, Field

FIELDS: list[tuple[str, bool]] = [
    ("Client name(s)", True),
    ("Number of travellers (adults)", True),
    ("Kids' ages", True),
    ("Diet (restrictions, allergies, likes)", True),
    ("Travel mode(s)", True),
    ("Itinerary", True),
    ("Trip dates", True),
    ("Cities and nights", False),
    ("Hotel per city", False),
    ("Meals included at the hotel", False),
    ("Flights / trains", False),
    ("Confirmed bookings (tours, shows, times)", False),
    ("Seniors / mobility notes", False),
    ("Budget level", False),
    ("Occasion", False),
    ("Must-dos / avoid", False),
    ("Additional notes", False),
]

SEE_ATTACHMENTS = {"see attachments", "see attachment", "see attached", "see attached files",
                   "use information from the attached files"}
_FONT = "Georgia"


LABEL_HINTS = {"Trip dates": "Trip dates (write the year, e.g. 22 Dec 2026 – 31 Dec 2026)"}
PREFILL = "N/A"


class IntakeFields(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)
    see_attachments: set[str] = Field(default_factory=set)
    missing_required: list[str] = Field(default_factory=list)
    is_template: bool = False
    errors: list[str] = Field(default_factory=list)


def _see_attachments(value: str) -> bool:
    words = re.sub(r"[^\w\s]", " ", value.casefold()).split()
    if words[:1] == ["please"]:
        words = words[1:]
    return " ".join(words) in SEE_ATTACHMENTS


_YEAR = re.compile(r"(?<!\d)(19|20)\d{2}(?!\d)")


def intake_errors(values: dict[str, str], see: set[str]) -> list[str]:
    """Problems that stop the run before extraction: every row needs an answer (N/A if nothing to add)."""
    out: list[str] = []
    empty = [label for label, _ in FIELDS if label not in values and label not in see]
    if empty:
        out.append("These rows are empty: " + "; ".join(empty) + ". Fill in every row, or write N/A if there is nothing to add.")
    dates = values.get("Trip dates", "").strip()
    if dates and "Trip dates" not in see and not _YEAR.search(dates):
        out.append(f"Trip dates '{dates}' have no year. Write the dates with the year, e.g. 22 Dec 2026 – 31 Dec 2026.")
    return out


def _norm(label: str) -> str:
    return re.sub(r"\(.*?\)", "", label.replace("*", "")).strip().lower()


def _borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:color"), "999999")
        borders.append(el)
    tbl_pr.append(borders)


def _set(cell, text: str, bold: bool = False) -> None:
    cell.text = ""
    run = cell.paragraphs[0].add_run(text)
    run.bold = bold
    run.font.name = _FONT
    run.font.size = Pt(10.5)


def build_template(path: Path) -> None:
    doc = Document()
    doc.styles["Normal"].font.name = _FONT
    doc.add_heading("AIG Intake", level=1)
    doc.add_paragraph(
        "Every row must have an answer: a blank row stops the run. Write 'see attachments' for anything in the "
        "attached files, and write N/A if you have nothing to add (some rows are pre-filled with N/A). "
        "Trip dates must include the year."
    )
    table = doc.add_table(rows=1, cols=2)
    _borders(table)
    _set(table.rows[0].cells[0], "Field", bold=True)
    _set(table.rows[0].cells[1], "Your answer", bold=True)
    for label, required in FIELDS:
        row = table.add_row()
        _set(row.cells[0], LABEL_HINTS.get(label, label), bold=True)
        _set(row.cells[1], "" if required else PREFILL)
    for row in table.rows:
        row.cells[0].width = Pt(190)
        row.cells[1].width = Pt(300)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


def parse_template(path: Path) -> IntakeFields:
    doc = Document(str(path))
    known = {_norm(label): label for label, _ in FIELDS}
    required = [label for label, req in FIELDS if req]
    for table in doc.tables:
        found: dict[str, str] = {}
        for row in table.rows:
            if len(row.cells) < 2:
                continue
            label = known.get(_norm(row.cells[0].text))
            if label:
                found[label] = row.cells[1].text.strip()
        if not found:
            continue
        see = {k for k, v in found.items() if _see_attachments(v)}
        values = {k: v for k, v in found.items() if v and k not in see}
        missing = [r for r in required if r not in values and r not in see]
        return IntakeFields(values=values, see_attachments=see, missing_required=missing, is_template=True,
                            errors=intake_errors(values, see))
    return IntakeFields()
