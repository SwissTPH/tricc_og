"""FHIR resource id helpers (ported from tricc_oo)."""

from __future__ import annotations

import re
import uuid
from typing import Optional

_INVALID = re.compile(r"[^A-Za-z0-9.\-]+")
_MULTI_DASH = re.compile(r"-{2,}")
TRICC_FHIR_ID_NAMESPACE = uuid.UUID("7c3f9e2a-4b1d-5e8f-a0c6-d2e4f6a8b0c1")


def to_fhir_id(*parts: Optional[str], max_length: int = 64) -> str:
    raw = "-".join(str(p).strip() for p in parts if p is not None and str(p).strip())
    if not raw:
        return "resource"
    cleaned = _INVALID.sub("-", raw)
    cleaned = _MULTI_DASH.sub("-", cleaned).strip("-.")
    if not cleaned:
        cleaned = "resource"
    if cleaned[0] in ".-":
        cleaned = f"id{cleaned}"
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip("-.")
    return cleaned or "resource"


def fhir_resource_id(*parts: Optional[str]) -> str:
    key = "|".join(str(p).strip() for p in parts if p is not None and str(p).strip()) or "resource"
    return str(uuid.uuid5(TRICC_FHIR_ID_NAMESPACE, key))


def readable_resource_filename(
    resource: dict,
    *,
    prefix: Optional[str] = None,
    fallback: str = "resource",
    ext: str = ".json",
) -> str:
    stem_src = resource.get("name") or resource.get("title") or fallback
    stem = to_fhir_id(stem_src)
    if prefix:
        return f"{prefix}-{stem}{ext}"
    return f"{stem}{ext}"
