"""Build a TRICC project folder (``tricc.yaml``), one project per intervention.

Same layout as tricc_oo (feature/20260907-project-config): output goes to
``{output}/{Strategy}/{intervention_id}/``. Without interventions, every top-level
drawing in the folder is one implicit intervention (oo fix 20261203-drawio-folder-tricc-yaml:
``tricc.yaml`` and the decision tables are never fed to an input strategy).
"""

from __future__ import annotations

import glob
import logging
import os
from importlib import import_module
from typing import Dict, List, Optional

import yaml

from tricc_og.builders.terminology import load_terminology
from tricc_og.models.project_config import TriccInterventionConfig, TriccProjectConfig

logger = logging.getLogger("default")

CONFIG_NAMES = ("tricc.yaml", "tricc.yml")
STRATEGY_EXTENSIONS = {
    "YamlStrategy": (".yaml", ".yml"),
    "DrawioStrategy": (".drawio",),
}

INPUT_STRATEGIES = {
    "YamlStrategy": "tricc_og.strategies.input.yaml",
    "DrawioStrategy": "tricc_og.strategies.input.drawio",
}
TRANSFORM_STRATEGIES = {
    "UnlooopStrategy": "tricc_og.strategies.transform.unlooped",
}
OUTPUT_STRATEGIES = {
    "XLSFormStrategy": "tricc_og.strategies.export.xls_form",
    "XLSFormCHTStrategy": "tricc_og.strategies.export.xlsform_cht",
    "XLSFormCHTHFStrategy": "tricc_og.strategies.export.xlsform_cht_hf",
    "FHIRStrategy": "tricc_og.strategies.export.fhir_form",
    "OpenSRPStrategy": "tricc_og.strategies.export.opensrp",
}


def strategy_class(name: str, table: Dict[str, str]):
    if name not in table:
        raise ValueError(f"unknown strategy {name}; known: {', '.join(sorted(table))}")
    return getattr(import_module(table[name]), name)


def find_config(folder: str) -> Optional[str]:
    for name in CONFIG_NAMES:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return None


def load_project_config(folder: str) -> TriccProjectConfig:
    path = find_config(folder)
    if path is None:
        raise FileNotFoundError(f"no tricc.yaml in {folder}")
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return TriccProjectConfig(**data)


def resolve_globs(folder: str, patterns: List[str], extensions=None) -> List[str]:
    """Files matching the globs (relative to the folder), in listed order, unique."""
    found, seen = [], set()
    for pattern in patterns or []:
        if str(pattern).startswith("http"):
            logger.warning(f"Drive URL {pattern} is not fetched by the og runner; skipped")
            continue
        matches = sorted(glob.glob(os.path.join(folder, pattern)))
        if not matches:
            logger.warning(f"no file matches {pattern}")
        for match in matches:
            if not os.path.isfile(match):
                continue
            if extensions and not match.lower().endswith(extensions):
                continue
            real = os.path.realpath(match)
            if real not in seen:
                seen.add(real)
                found.append(match)
    return found


def project_files(folder: str, config: TriccProjectConfig, strategy: str) -> List[str]:
    """Implicit intervention: the folder's top-level drawings for that strategy, without
    ``tricc.yaml`` and without the decision tables."""
    excluded = {os.path.realpath(p) for p in resolve_globs(folder, config.decision_tables)}
    excluded |= {os.path.realpath(os.path.join(folder, n)) for n in CONFIG_NAMES}
    files = []
    for path in sorted(glob.glob(os.path.join(folder, "*"))):
        if not path.lower().endswith(STRATEGY_EXTENSIONS.get(strategy, ())):
            continue
        if os.path.realpath(path) in excluded:
            logger.warning(f"{os.path.basename(path)} is project data, not a drawing; skipped")
            continue
        files.append(path)
    return files


def intervention_inputs(folder, config, intervention) -> Dict[str, List[str]]:
    activity = intervention.activity
    if isinstance(activity, dict):
        return {
            strategy: resolve_globs(folder, globs, STRATEGY_EXTENSIONS.get(strategy))
            for strategy, globs in activity.items()
        }
    strategy = config.input_strategy
    return {strategy: resolve_globs(folder, activity, STRATEGY_EXTENSIONS.get(strategy))}


def build_project(folder: str, config: TriccProjectConfig, intervention: TriccInterventionConfig,
                  media_path: str):
    """Load one intervention: terminology first, then blocks and activities."""
    inputs = intervention_inputs(folder, config, intervention)
    if len(inputs) > 1:
        logger.error(
            f"intervention {intervention.id}: mixing input strategies "
            f"({', '.join(inputs)}) is not supported by tricc_og yet; using the first"
        )
    strategy_name, files = next(iter(inputs.items()))
    cls = strategy_class(strategy_name, INPUT_STRATEGIES)
    name = intervention.intervention_name()
    strategy = cls(files, name, intervention.title or config.title or name)
    os.makedirs(media_path, exist_ok=True)
    if hasattr(strategy, "new_project"):
        project = strategy.new_project(media_path)
    else:
        project = None
    if project is not None:
        project.title = intervention.title or config.title or name
        project.description = intervention.description or ""
        project.config = config
        project.intervention = intervention
        project.parameters = dict(config.parameters)
        project.lang_code = config.default_language()
        terminology = resolve_globs(folder, config.terminology)
        count = load_terminology(project, terminology, config.default_code_system)
        logger.info(f"{count} concepts from {len(terminology)} CodeSystem(s)")
        load_project_tables(project, folder, config)
        if config.libraries:
            from tricc_og.strategies.transform.calls import load_libraries

            count = load_libraries(project, resolve_globs(folder, config.libraries))
            logger.info(f"{count} function(s) from the project libraries")
        block_files = [os.path.join(folder, b.path) for b in config.blocks]
        project = strategy.execute(block_files + files, media_path, project=project)
        if project is not None and intervention.requires:
            from tricc_og.strategies.transform.requires import required_concepts, required_options

            project.attributes["required_concepts"] = required_concepts(folder, config, intervention)
            project.attributes["required_options"] = required_options(folder, config, intervention)
    else:
        project = strategy.execute(files, media_path)
        if project is not None:
            project.config = config
            project.intervention = intervention
    return project


def load_project_tables(project, folder, config) -> None:
    """Decision tables (task 18); a no-op until the loader is available."""
    try:
        from tricc_og.builders.decision_table import load_decision_tables
    except ImportError:
        if config.decision_tables:
            logger.warning("decision tables are listed but not supported yet")
        return
    load_decision_tables(project, resolve_globs(folder, config.decision_tables), config)


def run_project(folder: str, output: str, output_strategies: Optional[List[str]] = None,
                transform: str = "UnlooopStrategy", interventions: Optional[List[str]] = None):
    """Build every intervention with every output strategy. Returns {(strategy, id): status}."""
    config = load_project_config(folder)
    if not config.interventions:
        name = config.id or os.path.basename(os.path.abspath(folder))
        implicit = TriccInterventionConfig(
            id=name, title=config.title,
            activity=[os.path.relpath(p, folder)
                      for p in project_files(folder, config, config.input_strategy)],
        )
        config.interventions = [implicit]
    results = {}
    for intervention in config.interventions:
        if interventions and intervention.id not in interventions:
            continue
        for out_name in output_strategies or config.output_strategies:
            out_dir = os.path.join(output, out_name, intervention.id)
            os.makedirs(out_dir, exist_ok=True)
            try:
                project = build_project(folder, config, intervention,
                                        os.path.join(out_dir, "media-tmp"))
                if project is None:
                    raise RuntimeError("nothing loaded")
                strategy_class(transform, TRANSFORM_STRATEGIES)(project).execute()
                exporter = strategy_class(out_name, OUTPUT_STRATEGIES)(project, out_dir, None)
                exporter.execute()
                results[(out_name, intervention.id)] = "ok"
            except Exception as exc:  # report every job, do not stop at the first
                logger.exception(f"{out_name} / {intervention.id} failed: {exc}")
                results[(out_name, intervention.id)] = f"failed: {type(exc).__name__}: {exc}"
    return results
