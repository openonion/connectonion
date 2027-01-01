"""`co cloud` (#4251), offline: the makers' programs are stand-ins with invented accounts."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import cloud
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
TABLE = "demo.billing.gcp_billing_export_v1_0A1B2C_3D4E5F_678901"
SERVER = {"InstanceId": "i-1", "InstanceType": "t3.micro", "State": {"Name": "running"}, "LaunchTime": "2026-12-01T00:00:00Z",
          "Placement": {"AvailabilityZone": "us-east-1a"}, "Tags": [{"Key": "Name", "Value": "forgotten"}]}


def spent(service, amount):
    return {"Keys": [service], "Metrics": {"UnblendedCost": {"Amount": amount, "Unit": "USD"}}}


@pytest.fixture
def program(monkeypatch, tmp_path):
    """The makers' programs. answers maps a word of the command to an answer, or to an error text; calls holds what ran."""
    fake = SimpleNamespace(calls=[], stdin=[], installed=True, answers={
        "sts": {"Account": "123456789012", "Arn": "arn:aws:iam::123456789012:user/ada"},
        "describe-regions": {"Regions": [{"RegionName": "us-east-1"}, {"RegionName": "eu-west-1"}]},
        "describe-instances": {"Reservations": []}, "describe-db-instances": {"DBInstances": []}, "list-buckets": {"Buckets": []},
        "config": {"core": {"account": "ada@example.com", "project": "demo"}}, "compute": [], "sql": [], "storage": [],
        "show": {"name": "Shop", "id": "22", "user": {"name": "ada@example.com"}}, "vm": [], "resource": [],
    })

    def run(words, input="", **_):
        fake.calls.append(words)
        fake.stdin.append(input)
        # The most exact word first: --region=eu-west-1 before describe-instances.
        answer = next(fake.answers[word] for word in reversed(words) if word in fake.answers)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, str):
            return SimpleNamespace(returncode=1, stdout="[]", stderr=answer)
        return SimpleNamespace(returncode=0, stdout=json.dumps(answer), stderr="")

    monkeypatch.setattr(cloud.shutil, "which", lambda name: name if fake.installed else None)
    monkeypatch.setattr(cloud.subprocess, "run", run)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    return fake


def ask(*words):
    result = runner.invoke(app, ["cloud", *words])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, ["cloud", *words])
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def test_status_gives_one_line_a_cloud_and_a_signed_out_one_is_no_failure(program):
    program.answers["show"] = "ERROR: Please run 'az login' to setup account."
    lines = [json.loads(line) for line in runner.invoke(app, ["cloud", "status"]).stdout.splitlines()[:3]]
    assert [(line["cloud"], line["ready"]) for line in lines] == [("aws", True), ("google", True), ("azure", False)]
    assert "sign in with az login" in lines[2]["why"]


def test_a_missing_program_says_where_to_get_it(program):
    program.installed = False
    assert "Next: install the AWS CLI" in refused("running", "aws")


def test_gcloud_without_an_account_or_a_project_says_which_step_is_missing(program):
    program.answers["config"] = {}
    assert "gcloud auth login" in refused("running", "google")
    program.answers["config"] = {"core": {"account": "ada@example.com"}}
    assert "gcloud config set project" in refused("running", "google")


def test_a_server_in_another_region_is_found(program):
    program.answers["--region=us-east-1"] = {"Reservations": [{"Instances": [SERVER]}], "DBInstances": []}
    found = ask("running", "aws")
    assert found["servers"][0]["name"] == "forgotten" and found["servers"][0]["where"] == "us-east-1a"
    assert found["regions"] == ["eu-west-1", "us-east-1"]
    assert found["commands"][0] == "aws ec2 describe-instances --region=REGION --output=json"


def test_the_empty_list_that_gcloud_prints_beside_an_error_is_not_nothing_there(program):
    program.answers["sql"] = "ERROR: Cloud SQL Admin API is disabled."
    found = ask("running", "google")
    assert found["databases"] == [] and found["not_read"][0]["what"] == "databases"
    assert "Cloud SQL Admin API is disabled" in found["not_read"][0]["why"]


def test_one_refusal_in_every_region_is_said_once_with_the_regions(program):
    program.answers["describe-db-instances"] = "AccessDenied"
    assert [one["where"] for one in ask("running", "aws")["not_read"]] == [["eu-west-1", "us-east-1"]]


def test_more_than_the_limit_is_counted(program):
    program.answers["storage"] = [{"name": f"b{n}", "location": "EU"} for n in range(5)]
    found = ask("running", "google", "--limit", "2")
    assert len(found["buckets"]) == 2 and found["in_all"]["buckets"] == 5


def test_azure_lists_databases_without_the_system_one_of_each_server(program):
    kind = "Microsoft.Sql/servers/databases"
    program.answers["resource"] = [{"name": name, "type": kind, "location": "westeurope"} for name in ("shop/orders", "shop/master")]
    assert [one["name"] for one in ask("running", "azure")["databases"]] == ["shop/orders"]


def test_aws_is_asked_about_costs_once_a_day_because_it_charges(program):
    program.answers["ce"] = {"ResultsByTime": [{"Groups": [spent("Tax", "1.5"), spent("RDS", "41.88"), spent("SQS", "0.0000001")]}]}
    first, again = ask("cost", "aws", "--month", "2026-11"), ask("cost", "aws", "--month", "2026-11")
    assert first["total"] == {"USD": 43.38} and [one["service"] for one in first["services"]] == ["RDS", "Tax"]
    assert again["kept_from_earlier_today"] and again["total"] == first["total"]
    assert sum("ce" in words for words in program.calls) == 1
    assert "--time-period=Start=2026-11-01,End=2026-12-01" in first["command"]


def test_another_account_does_not_get_the_kept_answer(program):
    program.answers["ce"] = {"ResultsByTime": []}
    ask("cost", "aws")
    program.answers["sts"] = {"Account": "999999999999", "Arn": "arn:aws:iam::999999999999:user/ada"}
    assert "kept_from_earlier_today" not in ask("cost", "aws")


def test_a_refused_cost_question_is_not_kept(program):
    program.answers["ce"] = "AccessDeniedException"
    assert "AccessDeniedException" in refused("cost", "aws")
    program.answers["ce"] = {"ResultsByTime": []}
    assert "no costs for this month" in ask("cost", "aws")["note"]


def test_google_costs_without_the_export_say_how_to_get_it(program):
    assert "billing/export" in refused("cost", "google")


def test_a_table_name_cannot_carry_sql(program):
    assert "is no billing export table" in refused("cost", "google", "--table", "a.b.gcp_billing_export_v1_X` WHERE 1=1 --")
    assert not any("bq" in words for words in program.calls)


def test_google_costs_are_after_credits_and_name_what_they_cover(program):
    program.answers["query"] = [{"service": "Compute Engine", "cost": "18.309", "currency": "EUR"}]
    found = ask("cost", "google", "--table", TABLE, "--month", "2026-12")
    assert found["total"] == {"EUR": 18.31} and "whole billing account" in found["covers"]
    assert 'invoice.month = "202612"' in program.stdin[-1] and TABLE in program.stdin[-1]


def test_azure_costs_are_read_by_column_name_and_say_when_they_are_cut(program):
    program.answers["rest"] = {"properties": {
        "nextLink": "https://example.com/next", "rows": [["EUR", 4.9112, "SQL Database"], ["EUR", 30.7, "Virtual Machines"]],
        "columns": [{"name": "Currency"}, {"name": "PreTaxCost"}, {"name": "ServiceName"}]}}
    found = ask("cost", "azure", "--month", "2026-02")
    assert found["services"][0] == {"service": "Virtual Machines", "cost": 30.7, "currency": "EUR"}
    assert "not the whole bill" in found["note"]
    assert json.loads(program.stdin[-1])["timePeriod"]["to"] == "2026-02-28T23:59:59Z"


@pytest.mark.parametrize("month", ["2026-13", "december", "2099-01"])
def test_what_is_no_past_month_is_refused_before_anything_is_asked(program, month):
    assert "Next:" in refused("cost", "aws", "--month", month) and program.calls == []


def test_a_program_that_never_answers_ends_with_one_line(program):
    program.answers["sts"] = subprocess.TimeoutExpired("aws", 180)
    assert "No answer from aws" in refused("cost", "aws")
