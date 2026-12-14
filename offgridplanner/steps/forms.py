import logging

from django.core.exceptions import ValidationError
from django.forms import ModelForm
from django.utils.translation import gettext_lazy as _

from config.settings.base import DEFAULT_CURRENCY
from offgridplanner.projects.helpers import FORM_FIELD_METADATA
from offgridplanner.projects.widgets import OptimizeComponentWidget
from offgridplanner.steps.models import CustomDemand
from offgridplanner.steps.models import EnergySystemDesign
from offgridplanner.steps.models import GridDesign

logger = logging.getLogger(__name__)


def build_help_text_icon(help_text, *, add_documentation_link=True):
    documentation_link = "https://thailand.offgridplanner.org/en/documentation/#sources"
    click_text = ". Click the icon for more information about default parameters."
    if add_documentation_link:
        question_icon = f'<a href="{documentation_link}" target="_blank" rel="noreferrer"><span class="icon icon-question" data-bs-toggle="tooltip" title="{help_text}{click_text}"></span></a>'
    else:
        question_icon = f'<span class="icon icon-question" data-bs-toggle="tooltip" title="{help_text}"></span>'
    return question_icon


def set_field_metadata(field, meta, currency):
    label = (
        _(field.label.title()) if meta.get("verbose") == "" else _(meta.get("verbose"))
    )  # Set verbose name

    question_icon = build_help_text_icon(_(meta.get("help_text")))

    field.label = label + question_icon if meta.get("help_text") != "" else label
    field.help_text = _(meta.get("help_text", ""))  # Set help text
    unit_template = _(meta.get("unit", ""))
    if "currency" in unit_template:
        field.is_currency = True
    else:
        field.is_currency = False
    field.widget.attrs["unit"] = unit_template.replace("currency", currency)


def is_currency_field(field):
    return getattr(field, "is_currency", False)


class CustomModelForm(ModelForm):
    """Automatically assign labels, help_text and units to the fields"""

    def __init__(self, *args, **kwargs):
        set_db_column_attr = kwargs.pop("set_db_column_attribute", False)
        super().__init__(*args, **kwargs)

        self.exchange_rate = 1.0
        self.currency = DEFAULT_CURRENCY

        if hasattr(self.instance, "project") and self.instance.project:
            self.exchange_rate = self.instance.project.exchange_rate
            self.currency = self.instance.project.currency

        for field_name, field in self.fields.items():
            # Set metadata for the field (help text, units)
            if field_name in FORM_FIELD_METADATA:
                meta = FORM_FIELD_METADATA[field_name]
                set_field_metadata(field, meta, self.currency)
                # Set the db column as an attribute for the fields (relevant for group_form_by_component)
                if set_db_column_attr is True:
                    model_field = self._meta.model._meta.get_field(field_name)  # noqa: SLF001
                    field.db_column = model_field.db_column

            # Set the custom widget for the optimized/fixed capacity field
            if "settings_design" in field_name:
                field.widget = OptimizeComponentWidget(
                    attrs={
                        "value": str(self.initial[field_name]).lower(),
                        "component": field.db_column.split("__")[0],
                    }
                )
            # Apply exchange rate to currency fields
            if is_currency_field(field):
                if self.initial.get(field_name) is not None:
                    original_value = self.initial[field_name]
                    try:
                        decimal_places = 1 if self.currency == "THB" else 2
                        self.initial[field_name] = round(
                            float(original_value) * self.exchange_rate, decimal_places
                        )
                    except (TypeError, ValueError):
                        logger.warning(
                            "Failed to apply exchange rate to %s value", field_name
                        )

    def clean(self):
        cleaned_data = super().clean()
        exchange_rate = self.exchange_rate or 1.0

        for field_name, field in self.fields.items():
            if is_currency_field(field):
                value = cleaned_data.get(field_name)
                if value is not None:
                    try:
                        cleaned_data[field_name] = float(value) / exchange_rate
                    except (TypeError, ValueError):
                        logger.warning(
                            "Failed to apply exchange rate to %s value", field_name
                        )

        return cleaned_data


class CustomDemandForm(CustomModelForm):
    percentage_fields = ["low", "middle", "high"]
    percentage_display_fields = ["low", "middle", "high", "annual_demand_increase"]
    w_to_kw_factor = 1000

    class Meta:
        model = CustomDemand
        exclude = ["project", "uploaded_data"]

    def __init__(self, *args, **kwargs):
        initial = kwargs.get("initial", {})
        instance = kwargs.get("instance")

        if instance is not None:
            for field in self.percentage_display_fields:
                # Serve number to user in 0-100 format
                initial[field] = self.change_percentage_format(
                    getattr(instance, field),
                    upper_limit=100,
                )

            calibration_field = instance.calibration_option
            if calibration_field:
                initial[calibration_field] = (
                    getattr(instance, calibration_field) / self.w_to_kw_factor
                )  # Change units from W to kW for display in form
            kwargs["initial"] = initial

        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        percentage_values = {
            field: cleaned_data[field] for field in self.percentage_fields
        }
        total = round(sum(percentage_values.values(), 0))
        if total != 100:  # noqa: PLR2004
            error_message = _("The sum of all shares must equal 100%.")
            raise ValidationError(error_message)

        for field, value in self.cleaned_data.items():
            if field in self.percentage_display_fields:
                # Save number to database in 0-1 format
                self.cleaned_data[field] = self.change_percentage_format(
                    value,
                    upper_limit=1,
                )
            if field in ["annual_peak_consumption", "annual_total_consumption"]:
                if self.cleaned_data[field] is not None:
                    self.cleaned_data[field] *= self.w_to_kw_factor

        return cleaned_data

    def clean_annual_demand_increase(self):
        value = self.cleaned_data.get("annual_demand_increase")
        if value == 0:
            return None
        return value

    @staticmethod
    def change_percentage_format(value, upper_limit=1):
        if value is None:
            return None
        # Changes the value from a percentage range 0-1 to 0-100 and viceversa
        upper_limit_one = 1
        upper_limit_hundred = 100
        if upper_limit == upper_limit_one:
            value /= 100.0
        elif upper_limit == upper_limit_hundred:
            value *= 100
            value = round(value, 1)
        else:
            msg = "Upper limit must be either 1 or 100"
            raise ValueError(msg)

        return value


class GridDesignForm(CustomModelForm):
    class Meta:
        model = GridDesign
        exclude = ["project"]


class EnergySystemDesignForm(CustomModelForm):
    class Meta:
        model = EnergySystemDesign
        # NOTE: currently, for the optimization we assume constant efficiency and max_load=1, so having these parameters in the form is misleading
        exclude = [
            "project",
            "diesel_genset_parameters_min_efficiency",
            "diesel_genset_parameters_max_load",
        ]

    def clean(self):
        cleaned_data = super().clean()

        def _is_selected_lbl(component):
            # Return the label for the corresponding "is_selected" form field
            return f"{component}_settings_is_selected"

        def _switch_related_fields(key_component, component_group):
            # Switch a group of components to selected if a key component is selected
            key_component_is_selected = cleaned_data.get(
                _is_selected_lbl(key_component)
            )
            if key_component_is_selected:
                # Remove the key component as it is already selected
                component_group.remove(key_component)
                for component in component_group:
                    cleaned_data[_is_selected_lbl(component)] = True

        # If h2_storage is selected, select all other hydrogen components (as they do not have a checkbox each)
        _switch_related_fields(
            "h2_storage", ["h2_storage", "fuel_cell", "electrolyzer"]
        )
        return cleaned_data
