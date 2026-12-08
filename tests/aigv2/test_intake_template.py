from pathlib import Path

from docx import Document

from src.aigv2.intake.template import FIELDS, build_template, parse_template

REQUIRED = [label for label, req in FIELDS if req]


def _fill(path: Path, answers: dict[str, str]) -> None:
    doc = Document(str(path))
    for row in doc.tables[0].rows[1:]:
        label = row.cells[0].text.split(" (write")[0].replace("*", "").strip()
        if label in answers:
            row.cells[1].text = answers[label]
    doc.save(str(path))


def test_build_then_parse_empty(tmp_path):
    p = tmp_path / "t.docx"
    build_template(p)
    result = parse_template(p)
    assert result.is_template is True
    assert result.missing_required == REQUIRED
    assert len(REQUIRED) == 7


def test_parse_filled(tmp_path):
    p = tmp_path / "t.docx"
    build_template(p)
    _fill(p, {
        "Client name(s)": "Asha",
        "Itinerary": "see attachments",
        "Diet (restrictions, allergies, likes)": "no beef, nothing raw",
    })
    result = parse_template(p)
    assert result.values["Client name(s)"] == "Asha"
    assert "Itinerary" in result.see_attachments
    assert "Itinerary" not in result.missing_required
    assert "Client name(s)" not in result.missing_required
    assert result.values["Diet (restrictions, allergies, likes)"] == "no beef, nothing raw"


def test_see_attachments_variants_case_insensitive(tmp_path):
    p = tmp_path / "t.docx"
    build_template(p)
    _fill(p, {"Itinerary": "  See Attached ", "Hotel per city": "USE INFORMATION FROM THE ATTACHED FILES"})
    result = parse_template(p)
    assert {"Itinerary", "Hotel per city"} <= result.see_attachments


def test_freeform_notes_not_template(tmp_path):
    p = tmp_path / "notes.docx"
    doc = Document()
    doc.add_heading("Portugal | 14–18 October", level=3)
    doc.add_paragraph("2 adults staying at Lisbon")
    doc.add_paragraph("Apart from pork they eat everything")
    doc.add_paragraph("Day 1: Arrive, check in, evening walk")
    doc.add_paragraph("Day 2: Sintra day trip")
    doc.save(str(p))
    result = parse_template(p)
    assert result.is_template is False
    assert result.values == {}


ALL_NA = {label: "N/A" for label, _ in FIELDS}


def test_year_missing_is_an_error(tmp_path):
    p = tmp_path / "t.docx"
    build_template(p)
    _fill(p, {**ALL_NA, "Trip dates": "Dec 22 - Dec 31"})
    r = parse_template(p)
    assert len(r.errors) == 1 and "no year" in r.errors[0]


def test_every_empty_row_is_an_error(tmp_path):
    p = tmp_path / "t.docx"
    build_template(p)
    _fill(p, {**ALL_NA, "Trip dates": "Dec 22, 2026 – Dec 31, 2026", "Flights / trains": "", "Occasion": ""})
    r = parse_template(p)
    assert len(r.errors) == 1
    assert "Flights / trains" in r.errors[0] and "Occasion" in r.errors[0] and "Budget level" not in r.errors[0]


def test_see_attachments_counts_as_answered(tmp_path):
    p = tmp_path / "t.docx"
    build_template(p)
    _fill(p, {**ALL_NA, "Trip dates": "see attachments", "Itinerary": "see attachments"})
    assert parse_template(p).errors == []


def test_clean_when_all_answered(tmp_path):
    p = tmp_path / "t.docx"
    build_template(p)
    _fill(p, {**ALL_NA, "Trip dates": "Dec 22, 2026 – Dec 31, 2026"})
    assert parse_template(p).errors == []


def test_template_layout(tmp_path):
    p = tmp_path / "t.docx"
    build_template(p)
    doc = Document(str(p))
    rows = {r.cells[0].text: r.cells[1].text for r in doc.tables[0].rows[1:]}
    assert not any("*" in k for k in rows)
    assert "year" in next(k for k in rows if k.startswith("Trip dates"))
    assert rows[next(k for k in rows if k.startswith("Trip dates"))] == ""
    assert rows["Flights / trains"] == "N/A" and rows["Budget level"] == "N/A"
    assert rows["Client name(s)"] == ""
