"""migration/23: the build does not depend on the hash seed.

Python randomises the order of a ``set`` of strings per process (``PYTHONHASHSEED``),
so an order that comes from a set changes from one run to the next. Each probe runs
in a fresh interpreter with several seeds and must print the same thing every time.
"""

import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REQUIRES = os.path.join(HERE, "data", "projects", "requires")
SEEDS = ("1", "2", "3", "4", "5", "6")

IMPLEMENTATIONS = """
import json
from tricc_og.models.ordered_set import OrderedSet
from tricc_og.strategies.transform.unlooped import UnlooopStrategy
from tricc_og.tests.helpers import load_yaml_project

project = load_yaml_project("og_plan_order.yaml")
UnlooopStrategy(project).execute()
assert isinstance(project.implementations, OrderedSet)
print(json.dumps([c.scv() for c in project.implementations]))
"""

REQUIRES_READS = """
import json, sys, tempfile
from tricc_og.runner import build_project, load_project_config
from tricc_og.strategies.transform.unlooped import UnlooopStrategy

folder = sys.argv[1]
config = load_project_config(folder)
consult = next(i for i in config.interventions if i.id == "consult")
project = build_project(folder, config, consult, tempfile.mkdtemp())
UnlooopStrategy(project).execute()
reads = [
    data["data"].code
    for container in project.implementations
    for _, data in container.graph.nodes(data=True)
    if str(getattr(data.get("data"), "code", "")).startswith("enc_")
]
print(json.dumps(reads))
"""


def _run(script, *args, seed):
    env = dict(os.environ, PYTHONHASHSEED=seed)
    out = subprocess.run(
        [sys.executable, "-c", script, *args],
        env=env, capture_output=True, text=True, check=False,
        cwd=os.path.dirname(os.path.dirname(HERE)),
    )
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_implementations_keep_the_order_the_transform_adds_them():
    """``project.implementations`` is an ordered set: the containers in the order the
    unloop adds them (each loop copy just before the container it was cut from)."""
    orders = {seed: _run(IMPLEMENTATIONS, seed=seed) for seed in SEEDS}
    assert all(order == orders[SEEDS[0]] for order in orders.values()), orders
    # iter_export_containers order; the loop copy test#200, cut while unlooping
    # `testing`, is added just before it
    assert orders[SEEDS[0]] == [
        "treatment", "test#200", "testing", "examination", "registration", "dose",
        "test", "danger_signs", "measure", "measure::4",
    ]


@pytest.mark.parametrize("seed", SEEDS)
def test_requires_encounter_reads_follow_the_flow(seed):
    """The encounter reads of the questions asked again come in the order the flow
    asks them, not in the hash order of ``required & asked``."""
    assert _run(REQUIRES_READS, REQUIRES, seed=seed) == [
        "enc_weight", "enc_muac", "enc_temp", "enc_resp_rate",
    ]
