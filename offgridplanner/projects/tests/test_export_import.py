import json
from http import HTTPStatus
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.forms.models import model_to_dict
from django.urls import reverse

from config.settings.base import EXAMPLE_PROJECT_PATH
from offgridplanner.optimization.models import DemandCoverage
from offgridplanner.optimization.models import DurationCurve
from offgridplanner.optimization.models import Emissions
from offgridplanner.optimization.models import EnergyFlow
from offgridplanner.optimization.models import Results
from offgridplanner.projects.models import Project
from offgridplanner.projects.views import populate_project_from_export
from offgridplanner.users.tests.factories import UserFactory


@pytest.fixture
def example_project_data():
    with Path(EXAMPLE_PROJECT_PATH).open() as f:
        return json.load(f)


@pytest.fixture
def project(db, example_project_data):
    user = UserFactory()
    proj_id = populate_project_from_export(example_project_data, user)
    project = Project.objects.get(id=proj_id)

    # Give the project a full set of results so the export/import roundtrip
    # exercises every model, not just the ones present in the example file.
    simulation = project.simulation
    simulation.status_grid = "finished"
    simulation.status_supply = "finished"
    simulation.save()
    Results.objects.create(
        simulation=simulation,
        n_consumers=42,
        n_poles=7,
        cost_grid=1234.5,
        lcoe=0.42,
        res=65.5,
        upfront_invest_total=9999.99,
    )
    Emissions.objects.create(project=project, data={"co2": [1, 2, 3]})
    DurationCurve.objects.create(project=project, data={"demand": [4, 5, 6]})
    EnergyFlow.objects.create(project=project, data={"pv_to_dc_bus": [7, 8, 9]})
    DemandCoverage.objects.create(project=project, data={"total_demand": [10, 11]})

    return Project.objects.get(id=proj_id)


@pytest.fixture
def auth_client(client, project):
    client.force_login(project.user)
    return client


def assert_model_fields_equal(instance_a, instance_b, exclude):
    dict_a = model_to_dict(instance_a, exclude=exclude)
    dict_b = model_to_dict(instance_b, exclude=exclude)
    assert dict_a.keys() == dict_b.keys()
    for field, value_a in dict_a.items():
        value_b = dict_b[field]
        if isinstance(value_a, float) or isinstance(value_b, float):
            assert value_a == pytest.approx(value_b)
        else:
            assert value_a == value_b, field


@pytest.mark.django_db
class TestProjectExportImportRoundtrip:
    def test_export_view_returns_ok_json(self, auth_client, project):
        response = auth_client.get(
            reverse("projects:project_export", args=[project.id])
        )
        assert response.status_code == HTTPStatus.OK
        export_dict = json.loads(response.content)
        assert "proj" in export_dict
        assert "simulation" in export_dict
        assert "results" in export_dict

    def test_import_view_creates_new_project(self, auth_client, project):
        export_response = auth_client.get(
            reverse("projects:project_export", args=[project.id])
        )
        upload = SimpleUploadedFile(
            "export.json",
            export_response.content,
            content_type="application/json",
        )
        projects_before = set(Project.objects.values_list("id", flat=True))

        import_response = auth_client.post(
            reverse("projects:project_import"), data={"file": upload}
        )

        assert import_response.status_code == HTTPStatus.FOUND
        new_ids = set(Project.objects.values_list("id", flat=True)) - projects_before
        assert len(new_ids) == 1

    def test_import_produces_identical_model_instances(self, auth_client, project):
        export_response = auth_client.get(
            reverse("projects:project_export", args=[project.id])
        )
        upload = SimpleUploadedFile(
            "export.json",
            export_response.content,
            content_type="application/json",
        )
        projects_before = set(Project.objects.values_list("id", flat=True))

        auth_client.post(reverse("projects:project_import"), data={"file": upload})

        new_id = (
            set(Project.objects.values_list("id", flat=True)) - projects_before
        ).pop()
        imported_project = Project.objects.get(id=new_id)

        assert_model_fields_equal(
            project,
            imported_project,
            exclude=["id", "user", "options", "start_date"],
        )
        assert imported_project.nodes.data == project.nodes.data
        assert imported_project.links.data == project.links.data
        assert_model_fields_equal(
            project.customdemand,
            imported_project.customdemand,
            exclude=["id", "project"],
        )
        assert_model_fields_equal(
            project.griddesign,
            imported_project.griddesign,
            exclude=["id", "project"],
        )
        assert_model_fields_equal(
            project.energysystemdesign,
            imported_project.energysystemdesign,
            exclude=["id", "project"],
        )

        original_simulation = project.simulation
        imported_simulation = imported_project.simulation
        assert_model_fields_equal(
            original_simulation,
            imported_simulation,
            exclude=["id", "project", "token_grid", "token_supply"],
        )
        assert_model_fields_equal(
            original_simulation.results,
            imported_simulation.results,
            exclude=["id", "simulation"],
        )
        assert imported_project.emissions.data == project.emissions.data
        assert imported_project.durationcurve.data == project.durationcurve.data
        assert imported_project.energyflow.data == project.energyflow.data
        assert imported_project.demandcoverage.data == project.demandcoverage.data
