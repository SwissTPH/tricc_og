"""Project terminology: CodeSystems listed in ``tricc.yaml`` (oo 20260907, 20261008).

The CodeSystems are the central definition of the concepts. They are loaded before any
activity; a codes-only YAML node takes its label, hint and help from them.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Iterable, Optional

logger = logging.getLogger("default")

DESIGNATION_USE_SYSTEM = "https://tricc.org/CodeSystem/designation-use"
#: HL7 designation-usage code for a label
DISPLAY_USE_CODES = ("display", "q-display")


def _walk(concepts: Iterable[dict]):
    for concept in concepts or []:
        yield concept
        yield from _walk(concept.get("concept") or [])


def load_terminology(project, paths, default_code_system: Optional[str] = None) -> int:
    """Register each CodeSystem on the project and index its concepts by code.

    The default CodeSystem (url, id or name) is indexed first, so on a code clash its
    concept wins. Returns the number of concepts indexed.
    """
    systems = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as handle:
                systems.append(json.load(handle))
        except (OSError, ValueError) as exc:
            logger.error(f"E_TERMINOLOGY_FILE: {path}: {exc}")
    if default_code_system:
        systems.sort(key=lambda cs: 0 if _matches(cs, default_code_system) else 1)
    count = 0
    for cs in systems:
        key = cs.get("name") or cs.get("id") or cs.get("url")
        project.code_systems.setdefault(key, cs)
        if cs.get("id"):
            project.code_systems.setdefault(cs["id"], cs)
        for concept in _walk(cs.get("concept")):
            code = concept.get("code")
            if not code or code in project.terminology:
                continue
            entry = dict(concept)
            entry["_system"] = cs.get("url") or key
            project.terminology[code] = entry
            count += 1
    return count


def _matches(cs: dict, ref: str) -> bool:
    return ref in (cs.get("url"), cs.get("id"), cs.get("name"))


def find_concept(project, code: Optional[str]) -> Optional[Dict[str, Any]]:
    if not code or not getattr(project, "terminology", None):
        return None
    return project.terminology.get(str(code))


def concept_text(project, code: Optional[str], use: str = "display", lang: Optional[str] = None):
    """Text of a concept: its display, or the designation of that use (hint, help).

    A designation in the requested language wins over one without a language.
    """
    concept = find_concept(project, code)
    if concept is None:
        return None
    best = None
    for designation in concept.get("designation") or []:
        use_code = (designation.get("use") or {}).get("code")
        wanted = DISPLAY_USE_CODES if use == "display" else (use,)
        if use_code not in wanted:
            continue
        language = designation.get("language")
        if lang and language == lang:
            return designation.get("value")
        if best is None and (not language or not lang):
            best = designation.get("value")
    if best is not None:
        return best
    return concept.get("display") if use == "display" else None
