"""co cloud (#4251): what runs on AWS, Google Cloud and Azure and what it costs, through each maker's own program."""

import json
import re
import shlex
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional

import typer

from .api import ExperimentError, emit, group
from .native import Official


class Program(Official):
    def _start(self) -> list[str]:
        """On Windows these are .cmd files. That is safe here: every word is fixed or checked, longer text goes in by stdin."""
        found = shutil.which(self.program)
        return [found] if found else super()._start()

    def ask(self, *words: str, stdin: str = ""):
        """gcloud prints an empty list next to its error, so only the exit code says whether there is an answer."""
        command = [*self._start(), *words]
        try:
            ran = subprocess.run(command, input=stdin, capture_output=True, encoding="utf-8", errors="replace", timeout=180)
        except subprocess.TimeoutExpired:
            raise ExperimentError(f"No answer from {self.program} in 3 minutes. Next: try it again")
        if ran.returncode == 0:
            return json.loads(ran.stdout)
        reason = " ".join((ran.stderr.strip() or ran.stdout).split())[:500]
        raise ExperimentError(f"{self.program} answered: {reason} Next: fix that, or sign in with {self.sign_in}")


GOOGLE_SDK = "install the Google Cloud SDK, https://cloud.google.com/sdk/docs/install"
AWS = Program("aws", "aws login (or aws configure, or aws sso login)", installer="install the AWS CLI, https://aws.amazon.com/cli/")
GCLOUD = Program("gcloud", "gcloud auth login", installer=GOOGLE_SDK)
BQ = Program("bq", "gcloud auth login", installer=GOOGLE_SDK)
AZ = Program("az", "az login", installer="install the Azure CLI, https://learn.microsoft.com/cli/azure/install-azure-cli")
PROGRAMS = {"aws": AWS, "google": GCLOUD, "azure": AZ}
Cloud = Enum("Cloud", {name: name for name in PROGRAMS}, type=str)

EXPORT = re.compile(r"[a-z][a-z0-9-]+\.\w+\.gcp_billing_export_(resource_)?v1_\w+")
GOOGLE_SQL = '''SELECT service.description AS service, currency,
  SUM(cost) + SUM(IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) c), 0)) AS cost
FROM `{table}` WHERE invoice.month = "{month}" GROUP BY 1, 2'''
AZURE_COST = "/subscriptions/{subscriptionId}/providers/Microsoft.CostManagement/query?api-version=2025-03-01"
AZURE_DATABASES = ("microsoft.sql/servers/databases", "microsoft.sql/managedinstances", "microsoft.documentdb/databaseaccounts",
                   "microsoft.dbforpostgresql/flexibleservers", "microsoft.dbformysql/flexibleservers")

cloud_app = group(
    "cloud", "what is running on AWS, Google Cloud and Azure, and what it cost this month.",
    "the maker's own program, signed in: aws, gcloud or az", "running aws",
    writes="Read-only. To change something, use aws, gcloud or az itself.")


def _who(cloud: str) -> dict:
    """The account that the answers are about."""
    if cloud == "aws":
        one = AWS.ask("sts", "get-caller-identity", "--output=json")
        return {"account": one["Account"], "signed_in_as": one["Arn"]}
    if cloud == "azure":
        one = AZ.ask("account", "show", "--output=json")
        return {"subscription": one["name"], "id": one["id"], "signed_in_as": one["user"]["name"]}
    core = GCLOUD.ask("config", "list", "--format=json").get("core", {})
    for name, step in (("account", "gcloud auth login"), ("project", "gcloud config set project <id> (gcloud projects list)")):
        if not core.get(name):
            raise ExperimentError(f"gcloud has no {name} chosen. Next: {step}")
    return {"project": core["project"], "signed_in_as": core["account"]}


@cloud_app.command("status", epilog="Example: co cloud status")
def status():
    """Say for each cloud whether its program is installed and signed in, and to which account. Read-only."""
    for cloud in PROGRAMS:
        try:
            emit({"cloud": cloud, "ready": True, **_who(cloud)})
        except ExperimentError as error:
            emit({"cloud": cloud, "ready": False, "why": str(error)})


def _aws(regions: list) -> list:
    """What to ask: the kind of thing, where, the words for the program, and how to shorten its answer."""
    def servers(found):
        return [{"name": next((tag["Value"] for tag in one.get("Tags", []) if tag["Key"] == "Name"), None),
                 "id": one["InstanceId"], "size": one["InstanceType"], "state": one["State"]["Name"],
                 "where": one["Placement"]["AvailabilityZone"], "started": one["LaunchTime"]}
                for lot in found["Reservations"] for one in lot["Instances"]]

    def databases(found):
        return [{"name": one["DBInstanceIdentifier"], "kind": one["Engine"], "size": one["DBInstanceClass"],
                 "state": one["DBInstanceStatus"], "where": one.get("AvailabilityZone")} for one in found["DBInstances"]]

    return [
        *[("servers", where, ["ec2", "describe-instances", f"--region={where}", "--output=json"], servers) for where in regions],
        *[("databases", where, ["rds", "describe-db-instances", f"--region={where}", "--output=json"], databases)
          for where in regions],
        ("buckets", "all regions", ["s3api", "list-buckets", "--output=json"], lambda found: [
            {"name": one["Name"], "made": one["CreationDate"]} for one in found["Buckets"]])]


def _google(project: str) -> list:
    return [
        ("servers", project, ["compute", "instances", "list", "--format=json"], lambda found: [
            {"name": one["name"], "size": one["machineType"].split("/")[-1], "state": one["status"],
             "where": one["zone"].split("/")[-1], "started": one.get("lastStartTimestamp")} for one in found]),
        ("databases", project, ["sql", "instances", "list", "--format=json"], lambda found: [
            {"name": one["name"], "kind": one["databaseVersion"], "size": one["settings"].get("tier"), "state": one["state"],
             "where": one["region"]} for one in found]),
        ("buckets", project, ["storage", "buckets", "list", "--format=json"], lambda found: [
            {"name": one["name"], "where": one["location"]} for one in found])]


def _azure(subscription: str) -> list:
    def rows(found):
        return [{"name": one["name"], "kind": one["type"], "where": one["location"]} for one in found]
    return [
        ("servers", subscription, ["vm", "list", "--show-details", "--output=json"], lambda found: [
            {"name": one["name"], "size": one["hardwareProfile"]["vmSize"], "state": one.get("powerState"),
             "where": one["location"]} for one in found]),
        ("databases", subscription, ["resource", "list", "--output=json"], lambda found: rows(
            one for one in found if one["type"].lower() in AZURE_DATABASES and not one["name"].endswith("/master"))),
        ("buckets", subscription, ["storage", "account", "list", "--output=json"], rows)]


def _look(program: Program, looks: list, limit: int) -> dict:
    """Ask everything at once. What was refused is listed as not read, so that it cannot pass for nothing there."""
    def one(look):
        try:
            return look[3](program.ask(*look[2]))
        except ExperimentError as error:
            return str(error)
    found, unread = {"servers": [], "databases": [], "buckets": []}, {}
    with ThreadPoolExecutor(8) as pool:
        for (kind, where, _, _), rows in zip(looks, pool.map(one, looks)):
            if isinstance(rows, str):
                unread.setdefault((kind, rows), []).append(where)
            else:
                found[kind] += rows
    commands = [" ".join([program.program, *words]).replace(f"--region={where}", "--region=REGION") for _, where, words, _ in looks]
    return {**{kind: rows[:limit] for kind, rows in found.items()},
            "in_all": {kind: len(rows) for kind, rows in found.items()},
            "not_read": [{"what": kind, "where": where, "why": why} for (kind, why), where in unread.items()],
            "commands": list(dict.fromkeys(commands))}


@cloud_app.command("running", epilog="Example: co cloud running aws")
def running(
    cloud: Cloud = typer.Argument(..., help="aws, google or azure"),
    limit: int = typer.Option(50, min=1, max=1000, help="Most servers, databases and buckets to print, of each"),
):
    """List servers, databases and buckets with their state, the stopped ones too, in every AWS region. Read-only.

    Not listed: every other kind of service. co cloud cost shows all that costs money.
    """
    who = _who(cloud.value)
    if cloud == "aws":
        who["regions"] = sorted(one["RegionName"] for one in AWS.ask("ec2", "describe-regions", "--output=json")["Regions"])
        looks = _aws(who["regions"])
    else:
        looks = _google(who["project"]) if cloud == "google" else _azure(who["subscription"])
    emit({"cloud": cloud.value, **who, **_look(PROGRAMS[cloud.value], looks, limit)})


def _aws_cost(first: datetime, after: datetime) -> dict:
    end = min(after, datetime.now(timezone.utc) + timedelta(days=1))  # AWS leaves the end day itself out
    words = ["ce", "get-cost-and-usage", f"--time-period=Start={first:%Y-%m-%d},End={end:%Y-%m-%d}", "--granularity=MONTHLY",
             "--metrics=UnblendedCost", "--group-by=Type=DIMENSION,Key=SERVICE", "--output=json"]
    found = AWS.ask(*words)
    rows = [(one["Keys"][0], one["Metrics"]["UnblendedCost"]["Amount"], one["Metrics"]["UnblendedCost"]["Unit"])
            for month in found["ResultsByTime"] for one in month["Groups"]]
    return _bill(rows, "aws " + " ".join(words), bool(found.get("NextPageToken")))


def _google_cost(first: datetime, table: Optional[str]) -> dict:
    if not table:
        raise ExperimentError("Google Cloud has no command for costs. It can write them to a BigQuery table, from the day you "
                              "switch that on. Next: https://console.cloud.google.com/billing/export, then --table with its name")
    if not EXPORT.fullmatch(table):
        raise ExperimentError(f"{table} is no billing export table. Next: --table PROJECT.DATASET.gcp_billing_export_v1_XXXXXX")
    sql = GOOGLE_SQL.format(table=table, month=f"{first:%Y%m}")
    found = BQ.ask("--format=json", "--headless", "query", "--nouse_legacy_sql", "--max_rows=1000", stdin=sql)
    return {"covers": "the whole billing account, not only one project",
            **_bill([(one["service"], one["cost"], one["currency"]) for one in found],
                    "bq query --nouse_legacy_sql " + shlex.quote(" ".join(sql.split())))}


def _azure_cost(first: datetime, after: datetime) -> dict:
    body = json.dumps({
        "type": "ActualCost", "timeframe": "Custom",
        "timePeriod": {"from": f"{first:%Y-%m-%dT00:00:00Z}", "to": f"{after - timedelta(days=1):%Y-%m-%dT23:59:59Z}"},
        "dataset": {"granularity": "None", "aggregation": {"totalCost": {"name": "PreTaxCost", "function": "Sum"}},
                    "grouping": [{"type": "Dimension", "name": "ServiceName"}]}})
    found = AZ.ask("rest", "--method=post", f"--url={AZURE_COST}", "--body=@-", stdin=body)["properties"]
    rows = [dict(zip([column["name"] for column in found["columns"]], row)) for row in found["rows"]]
    return _bill([(one["ServiceName"], one["PreTaxCost"], one["Currency"]) for one in rows],
                 f"az rest --method=post --url='{AZURE_COST}' --body={shlex.quote(body)}", bool(found.get("nextLink")))


def _bill(rows: list, command: str, more: bool = False) -> dict:
    """Rows of service, amount and currency, as one bill: the dearest first, what cost nothing left out."""
    totals = {money: round(sum(float(amount) for _, amount, currency in rows if currency == money), 2) for _, _, money in rows}
    services = [{"service": name, "cost": round(float(amount), 2), "currency": currency} for name, amount, currency in rows]
    services = sorted((one for one in services if one["cost"]), key=lambda one: -one["cost"])
    note = "There were more services than fit in one answer, so the total is not the whole bill." if more else \
        None if rows else "The cloud has no costs for this month: none were made, or it has not counted them yet."
    return {"total": totals, "services": services, "note": note, "command": command}


def _once_a_day(name: str, fetch) -> dict:
    """AWS charges for each question, so its answer is kept until the day (UTC) is over."""
    from ....environment import global_config_dir

    path, today = global_config_dir() / "cloud-costs.json", f"{datetime.now(timezone.utc):%Y-%m-%d}"
    kept = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if kept.get(name, {}).get("asked", "").startswith(today):
        return {**kept[name], "kept_from_earlier_today": True}
    kept[name] = {"asked": f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%MZ}", **fetch()}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".new").write_text(json.dumps(kept), encoding="utf-8")
    path.with_suffix(".new").replace(path)
    return kept[name]


@cloud_app.command("cost", epilog="Example: co cloud cost aws --month 2026-12")
def cost(
    cloud: Cloud = typer.Argument(..., help="aws, google or azure"),
    month: Optional[str] = typer.Option(None, help="Such as 2026-12; otherwise this month so far (UTC)"),
    table: Optional[str] = typer.Option(None, help="Google only: the billing export table in BigQuery"),
):
    """Print what a month cost, by service, in the account's currency. Read-only, but AWS charges $0.01 for each question.

    An AWS answer is kept for the day and asked once. Clouds count late: the last day or two can still grow.
    """
    now = datetime.now(timezone.utc)
    if month and not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month):
        raise ExperimentError(f"{month} is not a month. Next: write it as {now:%Y-%m}")
    first = datetime.strptime(month or f"{now:%Y-%m}", "%Y-%m").replace(tzinfo=timezone.utc)
    if first > now:
        raise ExperimentError(f"{month} has not begun. Next: leave out --month for this month so far")
    after = (first + timedelta(days=32)).replace(day=1)
    who = _who(cloud.value)
    if cloud == "aws":
        bill = _once_a_day(f"{who['account']} {first:%Y-%m}", lambda: _aws_cost(first, after))
    else:
        bill = _google_cost(first, table) if cloud == "google" else _azure_cost(first, after)
    emit({"cloud": cloud.value, **who, "month": f"{first:%Y-%m}", **bill})
