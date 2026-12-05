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
from tricc_og.strategies.transform.calls import apply_calls
from tricc_og.strategies.transform.option_codes import apply_option_codes
from tricc_og.strategies.transform.requires import apply_requires
from tricc_og.strategies.transform.segments import apply_segment_instances
from tricc_og.strategies.transform.saves import apply_save_calculates
from tricc_og.strategies.transform.versions import apply_versions
from tricc_og.models.tricc import TriccNodeType
from tricc_og.strategies.transform.base_transform_strategy import BaseTransformStrategy
from tricc_og.visitors.tricc_project import (
    bind_block_arguments,
    block_args_key,
    instantiate_activity,
    instantiate_block,
    resolve_as_group,
    unroll_cycles,
    render_templates_in_place,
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
        # "Q" = "OPT": an option code written as an identifier is the code (oo step 3)
        apply_option_codes(project, containers)
        # calls (functions, decision tables, retrievals): after gotos/blocks are resolved
        # so rendered copies are covered; bound in walk order (migration/20)
        expanded = apply_calls(project, containers)
        if expanded:
            logger.info(f"{expanded} expression(s) with calls bound and expanded")
        # requires: required concepts read from the encounter (migration/20)
        apply_requires(project, containers)
        # one instance per segment, reuse inside a segment (migration/19)
        containers = apply_segment_instances(project, containers)
        # same concept in one segment: one node, its formulas merged as versions
        apply_versions(project, containers)
        # save: X → one calculate X over all its savers
        apply_save_calculates(project, containers)
        for container in containers:
            start = list(container.starts)[0] if container.starts else container
            try:
                nx.find_cycle(container.graph, start.scv())
                logger.info(f"unlooping {container.scv()}")
                for new in unroll_cycles(container.graph, start):
                    project.activities[new.scv()] = new
                    project.implementations.add(new)
            except NetworkXNoCycle:
                pass
            except Exception as exc:
                logger.warning(f"unloop skipped for {container.scv()}: {exc}")
            project.implementations.add(container)
        # a code held in several systems: one export name per concept (W_EXPORT_NAME)
        from tricc_og.builders.tricc_to_xls_form import set_export_systems

        set_export_systems(iter_export_containers(project))
        return project

    def resolve_activity_links(self, project, containers):
        """Replace every goto with the activity, or with a repeat of it."""
        by_scv = {c.scv(): c for c in containers}
        instances = {}
        blocks = {}
        as_group = {}
        # a block page is a template: only its rendered copies are exported
        pending = [c for c in containers if not (c.attributes or {}).get("block")]
        resolved = []
        # A repeated activity may itself contain gotos, so new containers join the
        # queue; the instance cache is what stops a self-reaching activity looping.
        inherited_args = dict(getattr(getattr(project, "intervention", None), "args", None) or {})
        for container in pending:
            if (container.attributes or {}).get("params"):
                render_templates_in_place(
                    container, bind_block_arguments(container, {}, inherited=inherited_args)
                )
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
                if (target.attributes or {}).get("block") or (link_node.attributes or {}).get("block"):
                    intervention = getattr(project, "intervention", None)
                    values = bind_block_arguments(
                        target,
                        (link_node.attributes or {}).get("args"),
                        getattr(intervention, "args", None),
                    )
                    key = (target.scv(), block_args_key(values))
                    if key not in blocks:
                        copy = instantiate_block(target, values, len(blocks) + 1)
                        blocks[key] = copy
                        by_scv[copy.scv()] = copy
                        project.activities[copy.scv()] = copy
                        pending.append(copy)
                        logger.info(f"block {target.scv()} rendered as {copy.scv()} for {values}")
                    target = blocks[key]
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
                wanted = resolve_as_group(link_node, target)
                if as_group.setdefault(target.scv(), wanted) != wanted:
                    # one shared container cannot be both a group and inline (oo stops here)
                    logger.error(
                        f"E_AS_GROUP_CONFLICT: {target.scv()} is called with asGroup "
                        f"true and false; kept as a group"
                    )
                    as_group[target.scv()] = True
                target.attributes["as_group"] = as_group[target.scv()]
                nx.relabel_nodes(
                    container.graph, {link_node.scv(): target.scv()}, copy=False
                )
                container.graph.nodes[target.scv()]["data"] = target
                # Two consecutive gotos to the same (reused) container collapse onto one
                # node; the edge between them becomes a self-loop. With node reuse that
                # is one collection, not a loop to unroll.
                loops = list(nx.selfloop_edges(container.graph, keys=True))
                if loops:
                    container.graph.remove_edges_from(loops)
                    logger.info(f"{container.scv()}: dropped self-loop on reused {target.scv()}")
        return resolved

    @staticmethod
    def _goto_nodes(container):
        return [
            data["data"]
            for _scv, data in list(container.graph.nodes(data=True))
            if isinstance(data.get("data"), TriccSequence)
            and data["data"].type == TriccNodeType.goto
        ]
