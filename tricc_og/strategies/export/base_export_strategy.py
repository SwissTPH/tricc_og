import abc
import logging
import datetime
from tricc_og.models.operation import TriccOperator, TriccOperation

logger = logging.getLogger('default')


class BaseExportStrategy:
    processes = ['main']
    output_path = None
    project = None
    # list of supported processes for the strategy, 
    # the order of the list will be apply
    
    def __init__(self, project, output_path):
        self.output_path = output_path
        self.project = project
    
    @abc.abstractmethod
    def execute(self, processes=[]):
        pass

    @staticmethod
    def tricc_operation_equal(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    
    @staticmethod
    def tricc_operation_notequal(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_not(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_and(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_or(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_or_and(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_native(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_istrue(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_isfalse(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_selected(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_more_or_equal(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_less_or_equal(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_more(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_less(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_between(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_case(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_if(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_contains(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_exists(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_has_qualifier(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_zscore(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_izscore(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_age_day(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_age_month(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")
    @staticmethod
    def tricc_operation_age_year(ref_expressions):
        raise NotImplementedError(f"This type of opreration  is not supported in this strategy")

    OPERATOR_EXPORT = {
    }

    def get_tricc_operation_expression(self, operation):
        """Get the expression for a TriccOperation using named method approach."""
        if operation.operator in self.OPERATOR_EXPORT:
            return self.OPERATOR_EXPORT[operation.operator](self, operation.reference)
        else:
            # Fallback to named method
            method_name = f"tricc_operation_{operation.operator.value.replace('-', '_')}"
            method = getattr(self, method_name, None)
            if method:
                return method(operation.reference)
            else:
                raise ValueError(f"No handler for operator {operation.operator}")

## Utils
    def do_clean(self, **kwargs):
        pass
    def get_kwargs(self):
        return {}
