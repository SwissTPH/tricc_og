"""Helpers for YAML-driven tricc_og tests."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Union

from tricc_og.models.base import TriccActivity, TriccBaseModel
from tricc_og.models.project import TriccProject
from tricc_og.strategies.input.yaml import YamlStrategy

DATA_YAML = Path(__file__).resolve().parent / "data" / "yaml"


def load_yaml_project(
    yaml_path: Union[str, Path],
    media_path: Optional[str] = None,
    code: str = "yaml_test",
    display: str = "YAML test",
) -> TriccProject:
    yaml_path = Path(yaml_path)
    if not yaml_path.is_absolute():
        candidate = DATA_YAML / yaml_path
        yaml_path = candidate if candidate.exists() else Path(yaml_path)
    if not yaml_path.exists():
        raise FileNotFoundError(f"YAML fixture not found: {yaml_path}")

    if media_path is None:
        media_path = str(yaml_path.parent / "media-tmp")
    os.makedirs(media_path, exist_ok=True)

    strategy = YamlStrategy(str(yaml_path), code=code, display=display)
    project = strategy.execute([str(yaml_path)], media_path)
    if project is None:
        raise RuntimeError(f"Failed to load project from {yaml_path}")
    return project


def get_container(project: TriccProject, authored_id: str) -> TriccActivity:
    container = project.get_by_authored_id(authored_id)
    if container is None:
        raise AssertionError(f"No container with id/code {authored_id}")
    return container


def get_node_by_code(container: TriccActivity, code: str) -> Optional[TriccBaseModel]:
    for _, data in container.graph.nodes(data=True):
        node = data.get("data")
        if node is not None and getattr(node, "code", None) == code:
            return node
    return None


def get_node_by_authored_id(container: TriccActivity, authored_id: str) -> Optional[TriccBaseModel]:
    for _, data in container.graph.nodes(data=True):
        node = data.get("data")
        if node is None:
            continue
        if node.attributes.get("id") == authored_id or getattr(node, "code", None) == authored_id:
            return node
    return None


def graph_successors(container: TriccActivity, node) -> list:
    scv = node if isinstance(node, str) else node.scv()
    result = []
    for _, target, _key, data in container.graph.out_edges(scv, keys=True, data=True):
        result.append((container.graph.nodes[target]["data"], data))
    return result
