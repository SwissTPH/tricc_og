"""Transform: build the implementation graph from the authored containers.

Two steps, in order:

1. **Resolve activity links.** A ``goto`` is a reference to an activity. When the
   author gave it a ``repeat`` it is a fresh collection, so the target is
   instantiated for that repeat and becomes its own container; otherwise the goto
   resolves to the shared activity, because that is one collection reached from
   several places. No bridge/wait nodes: an og activity is a subgraph container,
   so entering and leaving it is the container boundary (migration/05).
2. **Unloop**, when NetworkX still finds a cycle.
"""

import logging

import networkx as nx
from networkx.exception import NetworkXNoCycle

from tricc_og.models.base import TriccSequence
from tricc_og.models.tricc import TriccNodeType
from tricc_og.strategies.transform.base_transform_strategy import BaseTransformStrategy
from tricc_og.visitors.tricc_project import (
    instantiate_activity,
    iter_export_containers,
    unloop_from_node,
)

logger = logging.getLogger("default")


class UnlooopStrategy(BaseTransformStrategy):
    def execute(self, **kwargs):
        project = self.project
        if project.implementations:
            return project
        containers = list(iter_export_containers(project))
        containers = self.resolve_activity_links(project, containers)
        for container in containers:
            start = list(container.starts)[0] if container.starts else container
            try:
                nx.find_cycle(container.graph, start.scv())
                logger.info(f"unlooping {container.scv()}")
                unloop_from_node(container.graph, start, getattr(project, "order", None))
            except NetworkXNoCycle:
                pass
            except Exception as exc:
                logger.warning(f"unloop skipped for {container.scv()}: {exc}")
            project.implementations.add(container)
        return project

    def resolve_activity_links(self, project, containers):
        """Replace every goto with the activity, or with a repeat of it."""
        by_scv = {c.scv(): c for c in containers}
        instances = {}
        pending = list(containers)
        resolved = []
        # A repeated activity may itself contain gotos, so new containers join the
        # queue; the instance cache is what stops a self-reaching activity looping.
        while pending:
            container = pending.pop(0)
            resolved.append(container)
            for link_node in self._goto_nodes(container):
                target_scv = (link_node.attributes or {}).get("activity")
                target = by_scv.get(target_scv) or project.activities.get(target_scv)
                if target is None:
                    logger.warning(
                        f"{container.scv()}: goto {link_node.scv()} points at "
                        f"{target_scv}, which is not an activity"
                    )
                    continue
                repeat = link_node.repeat
                # repeat 1 is the base collection, not another one
                if repeat not in (None, 0, 1):
                    key = (target.scv(), repeat)
                    if key not in instances:
                        instance = instantiate_activity(target, repeat)
                        instances[key] = instance
                        by_scv[instance.scv()] = instance
                        project.activities[instance.scv()] = instance
                        pending.append(instance)
                        logger.info(
                            f"activity {target.scv()} instantiated for repeat {repeat}"
                        )
                    target = instances[key]
                nx.relabel_nodes(
                    container.graph, {link_node.scv(): target.scv()}, copy=False
                )
                container.graph.nodes[target.scv()]["data"] = target
        return resolved

    @staticmethod
    def _goto_nodes(container):
        return [
            data["data"]
            for _scv, data in list(container.graph.nodes(data=True))
            if isinstance(data.get("data"), TriccSequence)
            and data["data"].type == TriccNodeType.goto
        ]
