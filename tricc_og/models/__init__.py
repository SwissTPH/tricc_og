from .base import *
from .operation import *
from .project import TriccProject

# Rebuild models to resolve forward references
TriccBaseModel.model_rebuild()
TriccActivity.model_rebuild()
TriccSegment.model_rebuild()
TriccIntervention.model_rebuild()
TriccTask.model_rebuild()
TriccSequence.model_rebuild()
TriccLogic.model_rebuild()
TriccOperation.model_rebuild()
TriccProject.model_rebuild()
