"""`co quantum` (#4300), offline. IBM's packages are the user's own install, so its service is a small fake here;
the tests that need the real simulator run only where Qiskit is installed."""

import json
import sys
from types import ModuleType, SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, quantum
from connectonion.cli.main import app

runner = CliRunner()
DICE = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[3] q;\nbit[3] c;\nh q;\nc = measure q;\n'


class IBMError(Exception):
    pass


class RequestsApiError(IBMError):
    status_code = -1


class NotFound(IBMError):
    pass


class AlreadyOver(IBMError):
    pass


class BadKey(IBMError):
    pass


class NoMachine(Exception):
    pass


class Job:
    def __init__(self, status):
        self.now = status

    def job_id(self):
        return "job1"

    def status(self):
        return self.now

    def backend(self):
        return SimpleNamespace(name="ibm_bench")

    def error_message(self):
        return "The machine lost its cooling"

    def result(self):
        counts = {"001": 60, "111": 40}
        return [SimpleNamespace(join_data=lambda: SimpleNamespace(get_counts=lambda: counts))]

    def cancel(self):
        if self.now == "DONE":
            raise AlreadyOver("409")
        self.now = "CANCELLED"


def machine(name, qubits, waiting, up=True):
    now = SimpleNamespace(operational=up, status_msg="active" if up else "maintenance", pending_jobs=waiting)
    return SimpleNamespace(name=name, num_qubits=qubits, status=lambda: now)


@pytest.fixture
def ibm(monkeypatch, tmp_path):
    """IBM's library and service. sent holds every job; the parts can be replaced."""
    ibm = SimpleNamespace(settings={"QISKIT_IBM_TOKEN": "fake-secret"}, sent=[], job=Job("QUEUED"), fail=None,
                          usage={"usage_remaining_seconds": 540, "usage_limit_reached": False},
                          machines=[machine("ibm_busy", 156, 40), machine("ibm_down", 156, 0, up=False), machine("ibm_free", 5, 2)])

    class Service:
        def __init__(self, channel, token, instance):
            ibm.asked = {"token": token, "instance": instance}
            if ibm.fail:
                raise ibm.fail

        def usage(self):
            return ibm.usage

        def backends(self):
            return ibm.machines

        def backend(self, name):
            found = [one for one in ibm.machines if one.name == name]
            if not found:
                raise NoMachine(name)
            return found[0]

        def least_busy(self, min_num_qubits):
            return next(one for one in reversed(ibm.machines) if one.num_qubits >= min_num_qubits and one.status().operational)

        def job(self, job_id):
            if job_id != "job1":
                raise NotFound(job_id)
            return ibm.job

    class Sampler:
        def __init__(self, mode):
            self.mode, self.options = mode, SimpleNamespace()

        def run(self, circuits, shots):
            ibm.sent.append((self.mode.name, shots, self.options.max_execution_time))
            return ibm.job

    fitted = SimpleNamespace(count_ops=lambda: {"rz": 6, "measure": 3}, depth=lambda: 4)
    for name, parts in {
        "qiskit": {}, "qiskit_qasm3_import": {}, "qiskit.providers": {}, "qiskit_ibm_runtime.api": {},
        "qiskit.providers.exceptions": {"QiskitBackendNotFoundError": NoMachine},
        "qiskit.transpiler": {"generate_preset_pass_manager": lambda **_: SimpleNamespace(run=lambda circuit: fitted)},
        "qiskit_ibm_runtime": {"QiskitRuntimeService": Service, "SamplerV2": Sampler},
        "qiskit_ibm_runtime.accounts": {"InvalidAccountError": BadKey},
        "qiskit_ibm_runtime.api.exceptions": {"RequestsApiError": RequestsApiError},
        "qiskit_ibm_runtime.exceptions": {"IBMError": IBMError, "RuntimeJobNotFound": NotFound, "RuntimeInvalidStateError": AlreadyOver},
    }.items():
        module = ModuleType(name)
        vars(module).update(parts)
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", ibm.settings.get)
    monkeypatch.setattr(quantum, "_circuit", lambda path: SimpleNamespace(num_qubits=3))
    return ibm


def co(*args):
    result = runner.invoke(app, ["quantum", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["quantum", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_machines_that_are_up_come_first_by_queue_with_the_time_left(ibm):
    answer = co("machines")
    assert [one["machine"] for one in answer["machines"]] == ["ibm_free", "ibm_busy", "ibm_down"]
    assert answer["time"]["usage_remaining_seconds"] == 540 and answer["time"]["none_left"] is False


def test_a_real_machine_is_previewed_and_nothing_is_sent(ibm):
    preview = co("run", "dice.qasm")
    assert preview["target"] == {"machine": "ibm_free"} and preview["body"]["jobs_waiting"] == 2
    assert preview["body"]["time"]["usage_remaining_seconds"] == 540 and "co quantum cancel" in preview["note"]
    assert not ibm.sent


def test_yes_sends_the_job_with_a_limit_on_machine_time_and_returns_its_id(ibm):
    answer = co("run", "dice.qasm", "--shots", "20", "--machine", "ibm_busy", "--yes")
    assert answer["job"] == "job1" and answer["next"] == "co quantum result job1"
    assert ibm.sent == [("ibm_busy", 20, quantum.MOST_SECONDS)]


def test_with_no_time_left_nothing_is_sent_and_it_says_when_more_comes_back(ibm):
    ibm.usage = {"usage_remaining_seconds": 0, "usage_limit_reached": True, "time_available_at": "2027-01-04T09:30:00Z"}
    assert co("run", "dice.qasm")["body"]["time"]["none_left"] is True
    assert "2027-01-04T09:30:00Z" in failure("run", "dice.qasm", "--yes")
    assert not ibm.sent


def test_a_machine_that_is_unknown_or_too_small_is_refused(ibm):
    assert "no machine called nope" in failure("run", "dice.qasm", "--machine", "nope", "--yes")
    ibm.machines = [machine("ibm_tiny", 2, 0)]
    assert "has 2 qubits and the circuit needs 3" in failure("run", "dice.qasm", "--machine", "ibm_tiny", "--yes")
    assert not ibm.sent


def test_result_says_queued_then_the_raw_counts(ibm):
    waiting = co("result", "job1")
    assert waiting["status"] == "queued" and "counts" not in waiting
    ibm.job = Job("DONE")
    done = co("result", "job1")
    assert (done["machine"], done["shots"], done["counts"]) == ("ibm_bench", 100, {"001": 60, "111": 40})
    assert "from the right" in done["note"]


def test_a_job_that_failed_gives_ibms_reason(ibm):
    ibm.job = Job("ERROR")
    assert co("result", "job1")["reason"] == "The machine lost its cooling"


def test_cancel_takes_a_waiting_job_back_and_says_when_it_is_too_late(ibm):
    assert co("cancel", "job1")["status"] == "cancelled"
    ibm.job = Job("DONE")
    assert "already done" in failure("cancel", "job1")


def test_a_job_id_is_checked_before_it_becomes_part_of_an_address(ibm):
    assert "not a job id" in failure("result", "../usage")
    assert "knows no job other" in failure("result", "other")


@pytest.mark.parametrize("error,said", [
    (BadKey("no"), "refused the API key"), (RequestsApiError("HTTPConnectionPool(...)"), "cannot be reached"),
    (IBMError("Service is in maintenance"), "Service is in maintenance"),
])
def test_what_goes_wrong_at_ibm_is_told_in_one_line_without_the_key(ibm, error, said):
    ibm.fail = error
    message = failure("machines")
    assert said in message and "fake-secret" not in message


def test_the_instance_is_passed_on_only_when_it_was_set(ibm):
    co("machines")
    assert ibm.asked["instance"] is None
    ibm.settings["QISKIT_IBM_INSTANCE"] = "crn:v1:mine"
    co("machines")
    assert ibm.asked["instance"] == "crn:v1:mine"


def test_without_ibms_packages_it_names_them(monkeypatch):
    monkeypatch.setitem(sys.modules, "qiskit_ibm_runtime", None)
    assert quantum.INSTALL in failure("run", "dice.qasm", "--simulator")


@pytest.fixture
def circuit(tmp_path):
    pytest.importorskip("qiskit_ibm_runtime")
    pytest.importorskip("qiskit_qasm3_import")

    def write(text):
        file = tmp_path / "circuit.qasm"
        file.write_text(text, encoding="utf-8")
        return str(file)

    return write


def test_the_simulator_needs_no_account_and_counts_every_shot(circuit):
    answer = co("run", circuit(DICE), "--simulator", "--shots", "400")
    assert sum(answer["counts"].values()) == 400 and set(answer["counts"]) <= {f"{n:03b}" for n in range(8)}


def test_the_first_bit_is_the_last_character(circuit):
    assert co("run", circuit(DICE.replace("h q;", "x q[0];")), "--simulator")["counts"] == {"001": 100}


@pytest.mark.parametrize("text,said", [
    (DICE.replace("h q;", "h q"), "line 6"), (DICE.replace("h q;", "foo q;"), "'foo' is not defined"),
    (DICE.replace("c = measure q;", ""), "measures nothing"), (DICE.replace("[3]", "[19]"), "up to 18 qubits"),
    (DICE + "if (c[0]) { x q[0]; }\n", "measurements at the end"),
])
def test_a_circuit_that_cannot_run_here_says_why(circuit, text, said):
    assert said in failure("run", circuit(text), "--simulator")
