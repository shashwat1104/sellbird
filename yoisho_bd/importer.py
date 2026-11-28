"""Bring the founder's own lists in from a CSV file: target lists, existing
clients, partners, competitors. The file goes straight into the database on
the server (upload on the Organizations screen, or ``yoisho-import``), never
into git.

Two layouts are read, by their header row:

1. The simple layout (only ``name`` is required):
       name, website, relationship_status, competitor_class, note, org_type, city, country
2. The target workbook layout:
       account, location_scope, city, segment, origin, industry, yoisho_offer,
       bd_priority, competitor_flag, india_link, known_roles,
       target_contact_roles, notes, verified, source

``relationship_status`` and ``competitor_class`` (or ``competitor_flag``) take
the code (EXISTING_PARTNER) or the label shown on screen ("Existing partner").
A row naming an organization already in the CRM updates its labels and never
makes a second copy. Everything the workbook says goes into the notes, marked
as yours. A link in the notes becomes an evidence row, labelled an inference,
since nothing has checked it yet.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from yoisho_bd import vocab
from yoisho_bd.presets import tier_of
from yoisho_bd.store import FOUNDER, DuplicateOrganization, Store

MAX_BYTES = 2_000_000

# Workbook column -> simple column
ALIASES = {"account": "name", "location_scope": "country", "competitor_flag": "competitor_class"}

# Workbook segment -> organization type
SEGMENT_TYPES = {
    "india - japanese company": "Japanese company in India",
    "india - indian co. with japanese partner": "Indian company with Japan links",
    "india - it/bpo with japanese work": "IT or BPO with Japanese work",
    "japan employer - white collar": "Employer",
    "japan employer - ssw/esd": "Employer",
    "japan - ssw channel": "Recruitment agency",
    "cluster / park": "Industrial park",
}
PARTNER_TYPES = (
    (re.compile(r"chamber|industry body|association|federation", re.I), "Industry association"),
    (re.compile(r"govt|government|diplomatic|trade promotion|development cooperation", re.I), "Government body"),
    (re.compile(r"research", re.I), "Research institute"),
)
URL = re.compile(r"https?://[^\s,;\"']+")


def _code(value: str, table: dict, column: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    upper = value.upper().replace(" ", "_").replace("-", "_")
    if upper in table:
        return upper
    for code, label in table.items():
        if label.lower() == value.lower() or label.split(":")[0].lower() == value.lower():
            return code
    raise ValueError(f"{column}: {value!r} is not one of {', '.join(table)}")


def _org_type(row: dict) -> str:
    if row.get("org_type"):
        return row["org_type"]
    segment = row.get("segment", "").lower()
    if segment in SEGMENT_TYPES:
        return SEGMENT_TYPES[segment]
    if segment.startswith("partner"):
        text = f"{row.get('industry', '')} {row.get('origin', '')}"
        for pattern, kind in PARTNER_TYPES:
            if pattern.search(text):
                return kind
        return "Other"
    return ""


def _cities(value: str) -> tuple[str, list[str]]:
    """(primary city, all cities). The primary city is the one in your
    highest-priority territory, else the first one listed."""
    parts = [p.strip() for p in re.split(r"[,/]|\+", value or "") if p.strip()]
    parts = [re.sub(r"\s*\(.*?\)", "", p).strip() or p for p in parts]
    if not parts:
        return "", []
    ranked = sorted(parts, key=lambda c: (tier_of(c) or 99, parts.index(c)))
    return ranked[0], parts


def _notes(row: dict, cities: list[str]) -> str:
    lines = []
    for key, label in (("segment", "Segment"), ("origin", "Origin"), ("yoisho_offer", "Yoisho offer"),
                       ("bd_priority", "Your priority"), ("india_link", "India link"),
                       ("known_roles", "Roles they hire"), ("target_contact_roles", "Who to approach"),
                       ("note", "Note"), ("notes", "Notes"), ("verified", "Checked"), ("source", "Source")):
        if row.get(key):
            lines.append(f"{label}: {row[key]}")
    if len(cities) > 1:
        lines.insert(0, "Locations: " + ", ".join(cities))
    return ("From your list. " + " | ".join(lines)) if lines else ""


@dataclass
class ImportResult:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"{len(self.created)} added, {len(self.updated)} updated, "
                f"{len(self.errors)} rows with problems")

    def as_dict(self) -> dict:
        return {"created": len(self.created), "updated": len(self.updated), "errors": self.errors,
                "summary": self.summary()}


async def import_text(store: Store, text: str) -> ImportResult:
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("the file is over 2 MB; split it into smaller files")
    result = ImportResult()
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    for number, raw in enumerate(rows, start=2):
        row = {}
        for k, v in raw.items():
            key = (k or "").strip().lower()
            row[ALIASES.get(key, key)] = (v or "").strip() if isinstance(v, str) else ""
        name = row.get("name", "")
        if not name:
            if any(row.values()):
                result.errors.append(f"row {number}: no name")
            continue
        try:
            status = _code(row.get("relationship_status", ""), vocab.RELATIONSHIP_STATUS,
                           "relationship_status")
            cls = _code(row.get("competitor_class", ""), vocab.COMPETITOR_CLASS, "competitor_class")
            primary, cities = _cities(row.get("city", ""))
            notes = _notes(row, cities)
            extra = {"city": primary, "country": row.get("country", ""), "org_type": _org_type(row),
                     "industry": row.get("industry", ""), "notes": notes,
                     "sub_industry": row.get("segment", "")}
            extra = {k: v for k, v in extra.items() if v}
            if extra.get("org_type") and extra["org_type"] not in vocab.ORG_TYPES:
                extra.pop("org_type")
            try:
                org = await store.create_org(name, row.get("website", ""), actor=FOUNDER, **extra)
                result.created.append(org["id"])
                for url in dict.fromkeys(URL.findall(row.get("notes", "") + " " + row.get("note", ""))):
                    claim = f"Your list: {row.get('known_roles') or 'see the page'}"
                    if row.get("verified"):
                        claim += f" ({row['verified']})"
                    await store.add_evidence(org["id"], "your list", claim, "INFERENCE", source_url=url.rstrip(".)"),
                                             source_title="Link from your list", confidence="medium")
            except DuplicateOrganization as dup:
                org = dup.existing
                result.updated.append(org["id"])
            reason = row.get("note") or row.get("notes") or "imported list"
            if status:
                await store.set_relationship_status(org["id"], status, note=reason)
            if cls and (cls != "GREEN" or org.get("competitor_class") != "GREEN"):
                await store.set_competitor_class(org["id"], cls, reason=reason)
        except (ValueError, PermissionError) as e:
            result.errors.append(f"row {number} ({name}): {e}")
    return result


async def import_csv(store: Store, path: str | Path) -> ImportResult:
    return await import_text(store, Path(path).read_text(encoding="utf-8-sig"))
