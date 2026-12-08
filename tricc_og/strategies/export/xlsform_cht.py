"""CHT (Community Health Toolkit) XLSForm export.

Prepends the CHT `inputs` / `user` / `contact` groups and hidden source fields
that CHT injects at runtime, then appends a version calculate.
"""

from __future__ import annotations

import logging

import pandas as pd

from tricc_og.builders.tricc_to_xls_form import SURVEY_MAP, empty_survey_df, survey_row
from tricc_og.strategies.export.xls_form import XLSFormStrategy

logger = logging.getLogger("default")

NO_LABEL = "NO_LABEL"


class XLSFormCHTStrategy(XLSFormStrategy):
    # CHT forms run in Enketo through cht-core and use CHT idioms (an ``inputs``
    # group relative to ``./source``, ``../inputs/...`` lookups). ODK Validate
    # judges them against JavaRosa, so it is not the right check here.
    odk_validate = False

    def inherited_value_expression(self, ref_expressions):
        """CHT keeps the current answer: ``coalesce(., …)`` (oo xlsform_cht GET_INHERITED_VALUE)."""
        return self.tricc_operation_coalesce([".", *ref_expressions])

    def get_empty_label(self):
        return NO_LABEL

    def finalize_survey(self, container=None):
        cht_input = self.get_cht_input()
        if cht_input is not None and not cht_input.empty:
            names = set(cht_input["name"].astype(str))
            self.df_survey = (
                self.df_survey[~self.df_survey["name"].astype(str).isin(names)]
                .reset_index(drop=True)
            )
            parts = [cht_input, self.df_survey]
            summary = self.get_cht_summary()
            if summary is not None and not summary.empty:
                parts.append(summary)
            self.df_survey = pd.concat(parts, ignore_index=True)

    def get_cht_summary(self):
        return empty_survey_df()

    def get_contact_inputs(self, df_input: pd.DataFrame):
        if df_input is None or "name" not in df_input.columns:
            return df_input
        names = set(df_input["name"].astype(str))
        if "sex" not in names:
            df_input.loc[len(df_input)] = survey_row(
                type="hidden", name="sex", label="Sex", appearance="hidden"
            )
        if "name" not in names:
            df_input.loc[len(df_input)] = survey_row(
                type="hidden", name="name", label="Name", appearance="hidden"
            )
        return df_input

    def get_contact_inputs_calculate(self, df_input: pd.DataFrame):
        if df_input is None:
            return df_input
        df_input.loc[len(df_input)] = survey_row(
            type="calculate",
            name="patient_sex",
            label="Sex",
            appearance="hidden",
            calculation="../inputs/contact/sex",
        )
        df_input.loc[len(df_input)] = survey_row(
            type="calculate",
            name="patient_name",
            label="Name",
            appearance="hidden",
            calculation="../inputs/contact/patient_name",
        )
        return df_input

    def get_cht_input(self, **kwargs):
        df = empty_survey_df()
        df.loc[len(df)] = survey_row(
            type="begin_group", name="inputs", label=NO_LABEL, appearance="field-list",
            relevance='./source = "user"',
        )
        df.loc[len(df)] = survey_row(
            type="hidden", name="source", label="Source", default="user", appearance="hidden"
        )
        df.loc[len(df)] = survey_row(
            type="hidden", name="source_id", label="Source ID", appearance="hidden"
        )
        df.loc[len(df)] = survey_row(
            type="begin_group", name="user", label=NO_LABEL, appearance="field-list"
        )
        df.loc[len(df)] = survey_row(
            type="string", name="contact_id", label=NO_LABEL, appearance="hidden"
        )
        df.loc[len(df)] = survey_row(
            type="string", name="facility_id", label=NO_LABEL, appearance="hidden"
        )
        df.loc[len(df)] = survey_row(
            type="string", name="name", label=NO_LABEL, appearance="hidden"
        )
        df.loc[len(df)] = survey_row(type="end_group", name="user end")
        df.loc[len(df)] = survey_row(
            type="begin_group", name="contact", label=NO_LABEL, appearance="field-list"
        )
        self.get_contact_inputs(df)
        df.loc[len(df)] = survey_row(
            type="hidden", name="external_id", label=NO_LABEL, appearance="hidden"
        )
        df.loc[len(df)] = survey_row(
            type="string", name="_id", label=NO_LABEL, appearance="hidden"
        )
        df.loc[len(df)] = survey_row(type="end_group", name="contact end")
        df.loc[len(df)] = survey_row(type="end_group", name="input end")
        df.loc[len(df)] = survey_row(
            type="hidden", name="data_load", label=NO_LABEL, appearance="hidden"
        )
        self.get_contact_inputs_calculate(df)
        for name, expr in (
            ("created_by_person_uuid", "../inputs/user/contact_id"),
            ("created_by_place_uuid_user", "../inputs/user/facility_id"),
            ("created_by", "../inputs/user/name"),
            ("created_by_place_uuid", "../inputs/contact/_id"),
            ("source_id", "../inputs/source_id"),
            ("patient_uuid", "../inputs/user/facility_id"),
        ):
            df.loc[len(df)] = survey_row(type="calculate", name=name, calculation=expr)
        return df

    def tricc_operation_age_day(self, ref_expressions, original_references=None):
        return "int(today() - date(${date_of_birth}))"

    def tricc_operation_age_month(self, ref_expressions, original_references=None):
        return "int((today() - date(${date_of_birth})) div 30.4375)"

    def tricc_operation_age_year(self, ref_expressions, original_references=None):
        return "int((today() - date(${date_of_birth})) div 365.25)"
