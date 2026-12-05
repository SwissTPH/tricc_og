"""Cross-implementation parity: tricc_og vs tricc_oo on the same demo.drawio.

Both projects convert `tests/data/demo.drawio` into an XLSForm. They are
independent implementations, so the *names* differ (tricc_oo prefixes nodes with
the page/system name, tricc_og does not). What should hold across the two is the
**order in which questions are asked**.

Comparing a single run of each is not sound: both walkers are order-unstable, so
two runs of the *same* project can disagree as much as the two projects do (see
`test_walk_order_is_deterministic`). Instead each build runs `RUNS` times, and
only the pairwise orderings that hold in *every* run of a project are compared.
That strips the run-to-run noise and leaves the genuine design differences.

Each project is driven through its own CLI (`tests/build.py`, the same entry
point its launch.json "demo" config uses) in a subprocess under its own
virtualenv, so the two dependency sets never have to coexist.

tricc_oo is located via ``TRICC_OO_PATH``, falling back to the sibling
``../tricc_oo`` checkout; the test skips when it is not there.

    pytest tricc_og/tests/test_og_oo_parity.py -s   # prints the parity report
"""

from __future__ import annotations

import itertools
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
import pytest

# How many times to build on each side. More runs classify more orderings as
# genuinely unstable; 5 is enough to expose the known instabilities cheaply.
RUNS = int(os.environ.get("TRICC_PARITY_RUNS", "5"))

# --- thresholds -------------------------------------------------------------
MIN_OG_QUESTIONS_KEPT = 0.95  # share of tricc_og questions tricc_oo also emits
MIN_ORDER_AGREEMENT = 0.85    # share of stable orderings the two agree on
MAX_DISAGREEING_PAIRS = 12    # today: 10, all from the one divergence below

OG_ROOT = Path(__file__).resolve().parents[2]
OG_DRAWIO = OG_ROOT / "tricc_og" / "tests" / "data" / "demo.drawio"

# The two CLIs spell their metadata differently: tricc_og wants a display name
# (-d) plus a code (-c) and refuses to build without them, while in tricc_oo -d
# *is* the form id. Mirror each project's own launch.json "demo" config.
OG_ARGS = ["-d", "Demo", "-c", "001"]
OO_ARGS: list[str] = []

# Row types that are structure or plumbing rather than something asked of a user.
NON_QUESTION_TYPES = {
    "begin group", "end group", "begin_group", "end_group",
    "begin repeat", "end repeat", "begin_repeat", "end_repeat",
    "calculate", "hidden", "start", "end", "today", "deviceid",
}


# --- locating the two projects ---------------------------------------------

def _is_oo_checkout(root: Path) -> bool:
    return (root / "tests" / "build.py").is_file() and (root / "tricc_oo").is_dir()


def _oo_root() -> Path | None:
    # An explicit TRICC_OO_PATH wins outright: silently falling back to the
    # sibling checkout would hide a typo and test the wrong tree.
    env = os.environ.get("TRICC_OO_PATH")
    if env:
        root = Path(env)
        return root if _is_oo_checkout(root) else None
    sibling = OG_ROOT.parent / "tricc_oo"
    return sibling if _is_oo_checkout(sibling) else None


def _python_for(root: Path) -> str:
    """Each project pins its own interpreter; prefer its venv over ours."""
    venv = root / ".venv" / "bin" / "python"
    return str(venv) if venv.is_file() else sys.executable


# --- running a build --------------------------------------------------------

def _run_build(
    root: Path, build_rel: str, drawio: Path, out_dir: Path, extra: list[str]
) -> Path:
    """Run a project's build.py on `drawio` and return the XLSForm it wrote."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        _python_for(root), build_rel,
        "-i", str(drawio),
        "-l", "w",
        "-o", str(out_dir),
        "-O", "XLSFormStrategy",
        *extra,
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(root),  # both builds resolve ./locales relative to their root
        capture_output=True,
        text=True,
        timeout=1800,
        env={**os.environ, "PYTHONPATH": str(root)},
    )
    if proc.returncode != 0:
        pytest.fail(
            f"{root.name} build failed (exit {proc.returncode})\n"
            f"cmd: {' '.join(cmd)}\n"
            f"--- stdout ---\n{proc.stdout[-4000:]}\n"
            f"--- stderr ---\n{proc.stderr[-4000:]}"
        )
    xlsx = sorted(
        p for p in out_dir.rglob("*.xlsx") if not p.name.startswith(("~$", "."))
    )
    assert xlsx, f"{root.name} build produced no .xlsx in {out_dir}"
    return xlsx[0]


def _questions(xlsx: Path) -> list[str]:
    """The survey rows a user actually sees, in sheet order."""
    df = pd.read_excel(xlsx, sheet_name="survey").fillna("")
    return [
        name
        for _, row in df.iterrows()
        if (name := str(row["name"]).strip())
        and str(row["type"]).strip() not in NON_QUESTION_TYPES
    ]


# --- normalisation ----------------------------------------------------------

def detect_prefix(names: list[str], reference: set[str]) -> str:
    """Find the `word_` prefix that, stripped, best lines names up with `reference`.

    tricc_oo emits `demo_is_happy` where tricc_og emits `is_happy`; rather than
    hard-coding "demo_", pick the leading token that maximises the match.
    """
    candidates = Counter(n.split("_", 1)[0] + "_" for n in names if "_" in n)
    best, best_score = "", 0
    for prefix in candidates:
        score = sum(
            1 for n in names if n.startswith(prefix) and n[len(prefix):] in reference
        )
        if score > best_score:
            best, best_score = prefix, score
    return best


def _strip(names: list[str], prefix: str) -> list[str]:
    if not prefix:
        return list(names)
    return [n[len(prefix):] if n.startswith(prefix) else n for n in names]


# --- ordering analysis ------------------------------------------------------

def _before_pairs(run: list[str], universe: list[str]) -> set[tuple[str, str]]:
    """All (x, y) with x asked before y in this run."""
    pos = {n: i for i, n in enumerate(run)}
    return {
        (x, y)
        for x, y in itertools.permutations(universe, 2)
        if pos.get(x, len(run)) < pos.get(y, len(run))
    }


def _stable_pairs(runs: list[list[str]], universe: list[str]) -> set[tuple[str, str]]:
    """Orderings that hold in *every* run - i.e. not an artefact of walk order."""
    return set.intersection(*(_before_pairs(r, universe) for r in runs))


class Parity:
    def __init__(self, og_runs: list[list[str]], oo_runs: list[list[str]]):
        # Normalise each side's names against the other's.
        self.og_prefix = detect_prefix(og_runs[0], set(oo_runs[0]))
        self.oo_prefix = detect_prefix(oo_runs[0], set(og_runs[0]))
        self.og_runs = [_strip(r, self.og_prefix) for r in og_runs]
        self.oo_runs = [_strip(r, self.oo_prefix) for r in oo_runs]

        self.og_set = set(self.og_runs[0])
        self.oo_set = set(self.oo_runs[0])
        self.shared = sorted(self.og_set & self.oo_set)

        self.og_stable = _stable_pairs(self.og_runs, self.shared)
        self.oo_stable = _stable_pairs(self.oo_runs, self.shared)

        # Only judge orderings both implementations hold stably.
        comparable = {frozenset(p) for p in self.og_stable} & {
            frozenset(p) for p in self.oo_stable
        }
        self.comparable = comparable
        self.agreeing = {p for p in self.og_stable if p in self.oo_stable}
        self.disagreeing = {
            p for p in self.og_stable if frozenset(p) in comparable and p not in self.oo_stable
        }

    @property
    def total_pairs(self) -> int:
        n = len(self.shared)
        return n * (n - 1) // 2

    @property
    def og_kept(self) -> float:
        return len(self.shared) / len(self.og_set) if self.og_set else 0.0

    @property
    def oo_kept(self) -> float:
        return len(self.shared) / len(self.oo_set) if self.oo_set else 0.0

    def determinism(self, which: str) -> float:
        stable = self.og_stable if which == "og" else self.oo_stable
        return len(stable) / self.total_pairs if self.total_pairs else 1.0

    def distinct_orderings(self, which: str) -> int:
        runs = self.og_runs if which == "og" else self.oo_runs
        return len({tuple(r) for r in runs})

    @property
    def order_agreement(self) -> float:
        return len(self.agreeing) / len(self.comparable) if self.comparable else 0.0

    def report(self) -> str:
        lines = [
            "",
            f"runs per project: {RUNS}    "
            f"prefix stripped  og={self.og_prefix!r} oo={self.oo_prefix!r}",
            f"questions        og={len(self.og_set)} oo={len(self.oo_set)} "
            f"shared={len(self.shared)}",
            f"og questions kept by oo : {self.og_kept:.0%}",
            f"oo questions kept by og : {self.oo_kept:.0%}",
            "",
            f"og order determinism    : {self.determinism('og'):.0%} of "
            f"{self.total_pairs} pairs stable "
            f"({self.distinct_orderings('og')} distinct orderings in {RUNS} runs)",
            f"oo order determinism    : {self.determinism('oo'):.0%} of "
            f"{self.total_pairs} pairs stable "
            f"({self.distinct_orderings('oo')} distinct orderings in {RUNS} runs)",
            "",
            f"comparable orderings    : {len(self.comparable)}",
            f"order agreement         : {self.order_agreement:.0%} "
            f"({len(self.agreeing)}/{len(self.comparable)})",
            "",
            "only in tricc_og: " + (", ".join(sorted(self.og_set - self.oo_set)) or "-"),
            "only in tricc_oo: " + (", ".join(sorted(self.oo_set - self.og_set)) or "-"),
            "",
            "disagreements (og order shown, oo does the opposite):",
        ]
        lines += [f"    {x} before {y}" for x, y in sorted(self.disagreeing)] or ["    -"]
        lines += ["", "first observed run of each:", f"    og: {self.og_runs[0]}",
                  f"    oo: {self.oo_runs[0]}"]
        return "\n".join(lines)


# --- fixture ----------------------------------------------------------------

@pytest.fixture(scope="module")
def parity(tmp_path_factory) -> Parity:
    oo_root = _oo_root()
    if oo_root is None:
        pytest.skip("tricc_oo checkout not found (set TRICC_OO_PATH or clone ../tricc_oo)")
    assert OG_DRAWIO.is_file(), f"missing fixture {OG_DRAWIO}"

    tmp = tmp_path_factory.mktemp("og_oo_parity")
    # Feed both builds byte-identical input, whatever each checkout has on disk.
    drawio = tmp / "demo.drawio"
    shutil.copyfile(OG_DRAWIO, drawio)

    og_runs, oo_runs = [], []
    for i in range(RUNS):
        og_runs.append(_questions(_run_build(
            OG_ROOT, "tricc_og/tests/build.py", drawio, tmp / f"og{i}", OG_ARGS)))
        oo_runs.append(_questions(_run_build(
            oo_root, "tests/build.py", drawio, tmp / f"oo{i}", OO_ARGS)))
    return Parity(og_runs, oo_runs)


# --- tests ------------------------------------------------------------------

def test_both_pipelines_produce_a_survey(parity: Parity):
    assert len(parity.og_set) > 5, parity.report()
    assert len(parity.oo_set) > 5, parity.report()


def test_question_sets_match(parity: Parity):
    """Almost every question tricc_og asks should still be asked by tricc_oo."""
    assert parity.og_kept >= MIN_OG_QUESTIONS_KEPT, (
        f"tricc_oo keeps only {parity.og_kept:.0%} of tricc_og's questions "
        f"(need {MIN_OG_QUESTIONS_KEPT:.0%})\n{parity.report()}"
    )


def test_form_starts_with_the_same_question(parity: Parity):
    """Whatever else drifts, the two forms must open on the same question."""
    og_first = {r[0] for r in parity.og_runs}
    oo_first = {r[0] for r in parity.oo_runs}
    assert og_first == oo_first, parity.report()


def test_question_order_matches(parity: Parity):
    """Orderings both sides hold stably should nearly all agree."""
    assert parity.order_agreement >= MIN_ORDER_AGREEMENT, (
        f"order agreement {parity.order_agreement:.0%} is below "
        f"{MIN_ORDER_AGREEMENT:.0%}\n{parity.report()}"
    )
    assert len(parity.disagreeing) <= MAX_DISAGREEING_PAIRS, parity.report()


def test_question_sets_are_identical(parity: Parity):
    """Neither side should ask a question the other does not.

    tricc_og used to only fold a node's help into the `help` column while
    tricc_oo also expanded it into an opt-in select plus the note it reveals;
    since tricc_og gained the same expansion the two sets match exactly.
    """
    assert parity.og_set - parity.oo_set == set(), parity.report()
    assert parity.oo_set - parity.og_set == set(), parity.report()


def test_help_is_expanded_into_an_optin_and_a_note(parity: Parity):
    """The help expansion itself: `<question>_more_info{,_optin}`, in that order."""
    for runs, side in ((parity.og_runs, "og"), (parity.oo_runs, "oo")):
        names = runs[0]
        assert "m_select_1_more_info_optin" in names, f"{side}: {names}"
        assert "m_select_1_more_info" in names, f"{side}: {names}"
        assert (
            names.index("m_select_1")
            < names.index("m_select_1_more_info_optin")
            < names.index("m_select_1_more_info")
        ), f"{side}: {names}"


def test_known_order_divergences_are_still_the_only_ones(parity: Parity):
    """Pin the structural divergence behind the ordering disagreements.

    Asserted as a subset so a lucky run that stabilises an otherwise volatile
    pair cannot flake the test; the count cap in `test_question_order_matches`
    catches a real regression.
    """
    page2 = {"discuss", "next_time", "agree", "why_p2", "sorry_p2"}
    # The one structural divergence: the two notes on the "not happy" branch.
    # tricc_og emits them inside page 1; tricc_oo re-enters page 1 after page 2
    # and emits them in a trailing group. Any *other* disagreement that shows up
    # here is a pair tricc_oo still orders differently from run to run (see
    # test_oo_walk_order_is_deterministic), not a design difference.
    known = {(node, p2) for node in ("sorry", "now_eat") for p2 in page2}
    # Since tricc_og's walk was made deterministic these 10 pairs are the whole
    # of the disagreement: everything else the two implementations emit, they
    # emit in the same relative order.
    assert known <= parity.disagreeing, (
        "a known divergence disappeared - if that was intentional, update this "
        f"test\nmissing: {sorted(known - parity.disagreeing)}\n{parity.report()}"
    )


def test_og_walk_order_is_deterministic(parity: Parity):
    """Repeated tricc_og builds of one input must give one question order.

    Regression guard for the lxml-Element-through-`set()` bug in
    tricc_og/parsers/xml.py: Elements hash by identity, so merging two findall()
    results through a set ordered nodes and edges by object address, and the
    exported question order moved with every run.
    """
    assert parity.distinct_orderings("og") == 1, parity.report()


@pytest.mark.xfail(
    strict=True,
    reason="tricc_oo still merges lxml Elements through set() in its own "
           "parsers/xml.py (get_tricc_type_list / get_edges_list), so its walk "
           "order moves between runs; drop this marker once oo carries the "
           "same fix tricc_og got",
)
def test_oo_walk_order_is_deterministic(parity: Parity):
    """Repeated tricc_oo builds of one input must give one question order."""
    assert parity.distinct_orderings("oo") == 1, parity.report()


def test_print_parity_report(parity: Parity, capsys):
    """Not an assertion - emits the report under `pytest -s`."""
    with capsys.disabled():
        print(parity.report())
