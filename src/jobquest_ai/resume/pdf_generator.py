"""Generate a clean, ATS-readable PDF from a tailored resume."""

import textwrap
from pathlib import Path
from typing import Any


def _pdf_text(value: Any) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ")
    return text.encode("latin-1", "replace").decode("latin-1")


def _bullet_text(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("tailored") or value.get("original") or "").strip()
    return str(value or "").strip()


def _resume_blocks(tailoring: dict[str, Any]) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    contact = tailoring.get("contact") or {}
    if not isinstance(contact, dict):
        contact = {}

    name = str(contact.get("full_name") or "").strip()
    if name:
        blocks.append(("name", name))
    else:
        blocks.append(("name", "Tailored Resume"))

    contact_details = [
        str(contact.get(key) or "").strip()
        for key in ("email", "phone", "location", "linkedin", "portfolio")
    ]
    contact_line = " | ".join(value for value in contact_details if value)
    if contact_line:
        blocks.append(("contact", contact_line))

    target_role = str(tailoring.get("target_role") or "").strip()
    if target_role:
        blocks.append(("target", target_role))

    def add_section(title: str) -> None:
        blocks.append(("section", title.upper()))

    def add_bullets(values: list[Any]) -> None:
        for value in values:
            bullet = _bullet_text(value)
            if bullet:
                blocks.append(("body", f"- {bullet}"))

    summary = str(tailoring.get("professional_summary") or "").strip()
    if summary:
        add_section("Professional Summary")
        blocks.append(("body", summary))

    skills = [
        str(skill).strip()
        for skill in tailoring.get("relevant_skills", [])
        if str(skill).strip()
    ]
    if skills:
        add_section("Skills")
        blocks.append(("body", ", ".join(skills)))

    experiences = tailoring.get("experience") or []
    legacy_experience = tailoring.get("experience_bullets") or []
    if experiences or legacy_experience:
        add_section("Professional Experience")
        for item in experiences:
            if not isinstance(item, dict):
                continue
            heading = " | ".join(
                str(item.get(key) or "").strip()
                for key in ("role", "organization")
                if str(item.get(key) or "").strip()
            )
            if heading:
                blocks.append(("entry", heading))
            details = " | ".join(
                str(item.get(key) or "").strip()
                for key in ("duration", "location")
                if str(item.get(key) or "").strip()
            )
            if details:
                blocks.append(("body", details))
            add_bullets(item.get("bullets") or [])
        if not experiences:
            add_bullets(legacy_experience)

    projects = tailoring.get("projects") or []
    legacy_projects = tailoring.get("project_bullets") or []
    if projects or legacy_projects:
        add_section("Projects")
        for item in projects:
            if not isinstance(item, dict):
                continue
            name_and_date = " | ".join(
                str(item.get(key) or "").strip()
                for key in ("name", "duration")
                if str(item.get(key) or "").strip()
            )
            if name_and_date:
                blocks.append(("entry", name_and_date))
            technologies = [
                str(value).strip()
                for value in item.get("technologies", [])
                if str(value).strip()
            ]
            if technologies:
                blocks.append(("body", "Technologies: " + ", ".join(technologies)))
            add_bullets(item.get("bullets") or [])
        if not projects:
            add_bullets(legacy_projects)

    education = tailoring.get("education") or []
    if education:
        add_section("Education")
        for item in education:
            if not isinstance(item, dict):
                continue
            heading = " | ".join(
                str(item.get(key) or "").strip()
                for key in ("qualification", "institution")
                if str(item.get(key) or "").strip()
            )
            if heading:
                blocks.append(("entry", heading))
            details = " | ".join(
                str(item.get(key) or "").strip()
                for key in ("year", "result")
                if str(item.get(key) or "").strip()
            )
            if details:
                blocks.append(("body", details))

    for section_name, key in (
        ("Certifications", "certifications"),
        ("Achievements", "achievements"),
        ("Additional Relevant Information", "additional_relevant_information"),
    ):
        items = tailoring.get(key) or []
        if not items:
            continue
        add_section(section_name)
        if key == "certifications":
            for item in items:
                if not isinstance(item, dict):
                    add_bullets([item])
                    continue
                details = " | ".join(
                    str(item.get(field) or "").strip()
                    for field in ("name", "issuer", "year")
                    if str(item.get(field) or "").strip()
                )
                if details:
                    blocks.append(("body", f"- {details}"))
        else:
            add_bullets(items)

    return blocks


def _lines(tailoring: dict[str, Any]) -> list[str]:
    """Return readable resume text for storage and preview."""
    return [text for _, text in _resume_blocks(tailoring)]


def _pdf_pages(blocks: list[tuple[str, str]]) -> list[bytes]:
    page_commands: list[list[str]] = [[]]
    y = 750

    style = {
        "name": ("/F2", 18, 24, 58),
        "target": ("/F2", 10, 15, 90),
        "contact": ("/F1", 8, 12, 100),
        "section": ("/F2", 11, 18, 92),
        "entry": ("/F2", 10, 14, 94),
        "body": ("/F1", 9, 13, 98),
    }

    for kind, raw_text in blocks:
        font, font_size, line_height, wrap_width = style[kind]
        text = _pdf_text(raw_text)
        wrapped = textwrap.wrap(
            text,
            width=wrap_width,
            break_long_words=False,
            break_on_hyphens=False,
        ) or [""]
        if kind == "section":
            y -= 5

        for line in wrapped:
            if y < 48:
                page_commands.append([])
                y = 750
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            page_commands[-1].append(
                f"BT {font} {font_size} Tf 50 {y} Td ({escaped}) Tj ET"
            )
            y -= line_height

    pages = []
    for commands in page_commands:
        stream = "\n".join(commands).encode("latin-1", "replace")
        pages.append(
            b"<< /Length "
            + str(len(stream)).encode()
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        )
    return pages


def _create_pdf(pages: list[bytes]) -> bytes:
    page_count = len(pages)
    regular_font_id = 3 + page_count * 2
    bold_font_id = regular_font_id + 1
    kids = " ".join(
        f"{3 + page_index * 2} 0 R"
        for page_index in range(page_count)
    )

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode(),
    ]
    for page_index, content in enumerate(pages):
        page_id = 3 + page_index * 2
        content_id = page_id + 1
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 {regular_font_id} 0 R "
                f"/F2 {bold_font_id} 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode()
        )
        objects.append(content)
    objects.extend(
        [
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
        ]
    )

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode())
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")

    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF".encode()
    )
    return bytes(pdf)


def tailored_resume_to_pdf(tailoring: dict[str, Any], path: Path) -> str:
    """Write a complete, paginated resume PDF and return its extracted text."""
    blocks = _resume_blocks(tailoring)
    pages = _pdf_pages(blocks)
    path.write_bytes(_create_pdf(pages))
    return "\n".join(_lines(tailoring))
