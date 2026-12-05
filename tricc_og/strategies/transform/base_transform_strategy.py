import abc

import logging

logger = logging.getLogger("default")


class BaseTransformStrategy:
    def __init__(self, project, **kwargs):
        self.project = project

    @abc.abstractmethod
    def execute(self, **kwargs):
        pass
