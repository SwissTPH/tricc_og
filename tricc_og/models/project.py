from typing import Dict, List, Optional, Union, Set, Annotated
from pydantic import BaseModel, Field
from tricc_og.models.base import TriccBaseAbstractModel, TriccContext, TriccActivity
from tricc_og.models.tricc import TriccNodeType


class TriccProject(TriccBaseAbstractModel, TriccContext):
    title: str = "My project"
    description: str = ""
    lang_code: str = "en"
    order: List["TriccRefMixin"] = None
    # implementation graph
    # segment are dict of segment svc mapping list of activity svc
    segments: Dict[str, List[str]] = {}
    implementations: Set[TriccActivity] = {}
    # authored graph -- to be replaced by activities
    activities: Dict[str, TriccActivity] = {}
    # list of context:
    contexts : Set[TriccContext] = set()
    # TODO manage trad properly
    def get_keyword_trad(self, keyword):
        return keyword
    # dict of code_system_id: codesystem
    code_systems: Dict[str, dict] = {}
    # dict of valueset_id: valueset
    value_sets: Dict[str, dict] = {}
    media_path: str = None

    class Config:
        # Allow arbitrary types for validation
        arbitrary_types_allowed = True

    def get_context(self, system, code, version=None):
        for context in self.contexts:
            if (
                code == context.code and
                system == context.system and
                version == context.version
            ):
                return context
        context = TriccContext(
                code=code,
                system=system,
                display=code,
            )
        if version:
            context.version = version
        self.contexts.add(context)
        return context