"""CHT health-facility XLSForm export.

Same CHT inputs wrapper as community CHT, but no contact sex/name injection
and no AgeIn* operators (HF apps do not rely on CHT contact-summary DOB).
"""

from __future__ import annotations

from tricc_og.builders.tricc_to_xls_form import empty_survey_df
from tricc_og.strategies.export.xlsform_cht import XLSFormCHTStrategy


class XLSFormCHTHFStrategy(XLSFormCHTStrategy):
    def get_contact_inputs(self, df_input):
        return df_input

    def get_contact_inputs_calculate(self, df_input):
        return df_input

    def get_cht_summary(self):
        return empty_survey_df()

    def tricc_operation_age_day(self, ref_expressions, original_references=None):
        raise NotImplementedError("AgeInDays is not compatible with XLSFormCHTHFStrategy")

    def tricc_operation_age_year(self, ref_expressions, original_references=None):
        raise NotImplementedError("AgeInYears is not compatible with XLSFormCHTHFStrategy")

    def tricc_operation_age_month(self, ref_expressions, original_references=None):
        raise NotImplementedError("AgeInMonths is not compatible with XLSFormCHTHFStrategy")
