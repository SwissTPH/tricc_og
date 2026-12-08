"""Built-in WHO growth standard tables for ``Zscore`` / ``Izscore`` (oo fix/20261203-dmn-builtin-zscore).

Ported from tricc_oo ``data/anthro`` (``registry.py``, ``ranges.py``): each WHO table is a
decision table with inputs ``sex`` (``"male"`` / ``"female"``) and ``x`` and outputs ``l``,
``m``, ``s``. Consecutive ``{y, l, m, s}`` points become half-open rows ``[y, next y)``. A
project table with the same id wins. The data files and their source are in
``tricc_og/data/anthro`` (``SOURCES.md``).
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from tricc_og.builders.decision_table import DecisionTable, TableColumn

ANTHRO_DIR = Path(__file__).resolve().parent.parent / "data" / "anthro"
#: upper bound of the last age bin (days); the WHO tables end at 1856 days
LAST_AGE_MAX = 1855.0

#: table id -> (data file, what x reads)
WHO_TABLES: Dict[str, tuple] = {
    "wfa": ("wfa.json", "age in days"),
    "wfl": ("wfl.json", "length in cm, 45-110"),
    "wfh": ("wfh.json", "height in cm, 65-120"),
    "lhfa": ("lhfa.json", "age in days"),
    "bfa": ("bfa.json", "age in days"),
    "hcfa": ("hcfa.json", "age in days"),
    "acfa": ("acfa.json", "age in days, from 91"),
    "tsfa": ("tsfa.json", "age in days, from 91"),
    "ssfa": ("ssfa.json", "age in days, from 91"),
}
WHO_TABLE_ALIASES: Dict[str, str] = {"lfa": "lhfa", "hfa": "lhfa", "bmi": "bfa"}


def _ranges(points: List[Dict[str, Any]], last_max: Optional[float]) -> List[tuple]:
    ordered = sorted(points, key=lambda p: float(p["y"]))
    rows = []
    for i, point in enumerate(ordered):
        low = float(point["y"])
        if i + 1 < len(ordered):
            high = float(ordered[i + 1]["y"])
        elif last_max is not None:
            high = float(last_max)
        elif i > 0:
            width = low - float(ordered[i - 1]["y"])
            high = low + (width if width > 0 else 1.0)
        else:
            high = low + 1.0
        if high <= low:
            high = low + 1.0
        rows.append((low, high, float(point["l"]), float(point["m"]), float(point["s"])))
    return rows


def _cell(value: float) -> str:
    text = format(float(value), "f").rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


@lru_cache(maxsize=16)
def builtin_table(table_id: str) -> Optional[DecisionTable]:
    """The WHO table ``table_id`` (or an alias) as a decision table; None when unknown."""
    tid = str(table_id or "").strip().strip("'\"").lower()
    tid = WHO_TABLE_ALIASES.get(tid, tid)
    entry = WHO_TABLES.get(tid)
    if entry is None:
        return None
    filename, x = entry
    with (ANTHRO_DIR / filename).open(encoding="utf-8") as handle:
        data = json.load(handle)
    last_max = LAST_AGE_MAX if x.startswith("age") else None
    rules = []
    for sex in ("male", "female"):
        for low, high, ll, m, s in _ranges(data[sex], last_max):
            rules.append([f'"{sex}"', f"[{_cell(low)}..{_cell(high)})", _cell(ll), _cell(m), _cell(s)])
    return DecisionTable(
        id=tid,
        title=f"WHO LMS {tid}",
        hit_policy="first",
        inputs=[TableColumn(name="sex", type="string"), TableColumn(name="x", type="decimal")],
        outputs=[TableColumn(name=n, type="decimal") for n in ("l", "m", "s")],
        rules=rules,
    )
