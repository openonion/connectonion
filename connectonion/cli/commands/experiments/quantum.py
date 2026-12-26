"""Quantum circuits (#4300): run one on this computer for free, or on one of IBM's real quantum computers."""

import contextlib
import io
import logging
import re
from typing import Optional

import typer

from .api import ExperimentError, emit, group, key, mutation, text_file

INSTALL = "pip install qiskit-ibm-runtime qiskit-qasm3-import"

quantum_app = group(
    "quantum",
    "run a small quantum circuit, on this computer or on one of IBM's real machines.",
    f"{INSTALL}, IBM's own free packages (about 180 MB). --simulator needs no account. For a real machine, an IBM Quantum "
    "account from quantum.cloud.ibm.com, its free plan included, and its API key: co env set QISKIT_IBM_TOKEN <key> --secret",
    "run dice.qasm --simulator",
    writes="Sends a circuit to IBM only with run --yes, and that uses machine time from your plan. cancel acts at once.",
)

LOCAL_QUBITS = 18  # each qubit doubles the memory: 18 take 1.4 GB, 20 take 5 GB, 24 asked for 31 GB
MOST_SECONDS = 60  # a small circuit needs a few; IBM ends the job there, so a mistake cannot use up the free minutes
ORDER = "Read each key from the right: its last character is the first bit in the file."
JOB = typer.Argument(..., help="The job id that co quantum run printed")


def _libraries() -> None:
    try:
        import qiskit_ibm_runtime  # noqa: F401
        import qiskit_qasm3_import  # noqa: F401
    except ImportError:
        raise ExperimentError("Qiskit, IBM's free library for quantum circuits, is not installed. "
                              f"Next: {INSTALL}") from None
    # It warns on every command that a key was given.
    logging.getLogger("qiskit_ibm_runtime.qiskit_runtime_service").setLevel(logging.ERROR)


def _circuit(path: str):
    """The circuit in an OpenQASM 3 file, or the line that is wrong."""
    from openqasm3.parser import QASM3ParsingError
    from qiskit import qasm3

    text, said = text_file(path), io.StringIO()
    try:
        with contextlib.redirect_stderr(said):  # the parser prints the line there and raises only "parse failed"
            circuit = qasm3.loads(text)
    except (QASM3ParsingError, qasm3.QASM3Error) as error:
        reason = said.getvalue().strip() or str(error).strip('"')
        raise ExperimentError(f"{path} is not a circuit in OpenQASM 3: {reason}\n"
                              "Next: fix that line. A file starts with OPENQASM 3.0; include \"stdgates.inc\";") from None
    if not any(step.operation.name == "measure" for step in circuit.data):
        raise ExperimentError(f"{path} measures nothing, so there would be no result. Next: end it with c = measure q;")
    return circuit


def _simulate(circuit, shots: int) -> dict:
    from qiskit.exceptions import QiskitError
    from qiskit.primitives import StatevectorSampler

    if circuit.num_qubits > LOCAL_QUBITS:
        raise ExperimentError(f"The simulator here takes up to {LOCAL_QUBITS} qubits and this circuit has "
                              f"{circuit.num_qubits}. Next: leave out --simulator to preview a real machine")
    try:
        return StatevectorSampler().run([circuit], shots=shots).result()[0].join_data().get_counts()
    except QiskitError as error:
        raise ExperimentError(f"The simulator here cannot run this circuit: {error.message}. It takes plain gates with the "
                              "measurements at the end. Next: leave out --simulator to preview a real machine") from None


@contextlib.contextmanager
def _ibm():
    """Every refusal of IBM's service, and a network that is down, in one line."""
    from qiskit_ibm_runtime.api.exceptions import RequestsApiError
    from qiskit_ibm_runtime.exceptions import IBMError

    try:
        yield
    except (IBMError, RequestsApiError) as error:
        unreachable = getattr(error, "status_code", None) == -1  # the library's number for no answer at all
        said = "it cannot be reached" if unreachable else str(error).strip("'\"")[:300]
        raise ExperimentError(f"IBM's quantum service did not do this: {said}\n"
                              "Next: check your internet connection, then co quantum machines") from None


def _service():
    from qiskit_ibm_runtime import QiskitRuntimeService
    from qiskit_ibm_runtime.accounts import InvalidAccountError

    from ....environment import setting

    token, instance = key("QISKIT_IBM_TOKEN"), setting("QISKIT_IBM_INSTANCE")
    try:
        # Without an instance named, the library looks through the account's own and prefers a free one.
        return QiskitRuntimeService(channel="ibm_quantum_platform", token=token, instance=instance or None)
    except InvalidAccountError:
        raise ExperimentError("IBM refused the API key. Create one at quantum.cloud.ibm.com. "
                              "Next: co env set QISKIT_IBM_TOKEN <key> --secret") from None


def _time_left(service) -> dict:
    """What the plan still allows. IBM counts seconds on some plans and resource units (ru) on others."""
    usage = service.usage()
    left = {name: usage[name] for name in ("usage_remaining_seconds", "usage_remaining_ru") if usage.get(name) is not None}
    return {**left, "none_left": bool(usage.get("usage_limit_reached")), "more_at": usage.get("time_available_at")}


def _machine(service, name: Optional[str], qubits: int):
    from qiskit.providers.exceptions import QiskitBackendNotFoundError

    try:
        return service.backend(name) if name else service.least_busy(min_num_qubits=qubits)
    except QiskitBackendNotFoundError:
        what = f"called {name}" if name else f"with {qubits} qubits that is up"
        raise ExperimentError(f"Your account has no machine {what}. Next: co quantum machines") from None


@quantum_app.command("machines", epilog="Example: co quantum machines")
def machines():
    """List IBM's machines your account can use: size, whether each is up, and how many jobs wait. Read-only."""
    _libraries()
    found = []
    with _ibm():
        service = _service()
        left = _time_left(service)
        for machine in service.backends():
            now = machine.status()
            found.append({"machine": machine.name, "qubits": machine.num_qubits, "up": now.operational, "note": now.status_msg,
                          "jobs_waiting": now.pending_jobs})
    emit({"machines": sorted(found, key=lambda one: (not one["up"], one["jobs_waiting"])), "time": left})


@quantum_app.command("run", epilog="Example: co quantum run dice.qasm --simulator  |  co quantum run dice.qasm --shots 100 --yes")
def run(
    file: str = typer.Argument(..., help="An OpenQASM 3 file, or - to read it from stdin"),
    shots: int = typer.Option(100, min=1, max=100_000, help="How many times to run the circuit"),
    simulator: bool = typer.Option(False, "--simulator", help="Run on this computer: free, exact, no account"),
    machine: Optional[str] = typer.Option(None, help="A name from co quantum machines. Default: the shortest queue"),
    yes: bool = typer.Option(False, "--yes", help="Send it to the real machine now"),
):
    """Run a circuit here with --simulator and print the counts, or preview a real machine. Sends the job to IBM with --yes."""
    _libraries()
    circuit = _circuit(file)
    if simulator:
        emit({"machine": "simulator on this computer", "shots": shots, "counts": _simulate(circuit, shots), "note": ORDER})
        return
    with _ibm():
        service = _service()
        _send(circuit, _machine(service, machine, circuit.num_qubits), shots, _time_left(service), yes)


def _send(circuit, machine, shots: int, left: dict, yes: bool) -> None:
    from qiskit.transpiler import generate_preset_pass_manager
    from qiskit_ibm_runtime import SamplerV2

    if circuit.num_qubits > machine.num_qubits:
        raise ExperimentError(f"{machine.name} has {machine.num_qubits} qubits and the circuit needs {circuit.num_qubits}. "
                              "Next: co quantum machines")
    if yes and left["none_left"]:
        when = left["more_at"] or "a time IBM does not give"
        raise ExperimentError(f"Your plan has no machine time left. More comes back at {when}. "
                              "A job sent now would only wait. Next: co quantum run <file> --simulator")
    fitted = generate_preset_pass_manager(optimization_level=2, backend=machine, seed_transpiler=1).run(circuit)
    now = machine.status()
    body = {"shots": shots, "steps_on_this_machine": dict(fitted.count_ops()), "depth": fitted.depth(), "time": left,
            "up": now.operational, "jobs_waiting": now.pending_jobs, "stops_after_seconds": MOST_SECONDS}
    note = ("This uses machine time from the plan's allowance, usually a few seconds. The job can wait in the queue for minutes "
            "or hours, and co quantum cancel takes it back until it runs. Real machines make errors, so two runs differ.")
    if not mutation(yes, "run the circuit on a real quantum computer", body, target={"machine": machine.name}, note=note):
        return
    sampler = SamplerV2(mode=machine)
    sampler.options.max_execution_time = MOST_SECONDS
    job = sampler.run([fitted], shots=shots).job_id()
    emit({"job": job, "machine": machine.name, "shots": shots, "next": f"co quantum result {job}"})


def _job(job_id: str):
    from qiskit_ibm_runtime.exceptions import RuntimeJobNotFound

    if not re.fullmatch(r"[A-Za-z0-9-]+", job_id):
        raise ExperimentError(f"{job_id} is not a job id. Next: use the id that co quantum run printed")
    try:
        return _service().job(job_id)
    except RuntimeJobNotFound:
        raise ExperimentError(f"IBM knows no job {job_id} in this account. "
                              "Next: check the id that co quantum run printed") from None


@quantum_app.command("result", epilog="Example: co quantum result d1a2b3c4d5e6f7g8h9i0")
def result(job_id: str = JOB):
    """Tell whether a job is queued, running or done, and print the raw counts once it is done. Read-only."""
    _libraries()
    with _ibm():
        job = _job(job_id)
        status = job.status()
        answer = {"job": job_id, "status": status.lower(), "machine": job.backend().name}
        if status == "DONE":
            counts = job.result()[0].join_data().get_counts()
            answer |= {"shots": sum(counts.values()), "counts": counts, "note": ORDER}
        elif status == "ERROR":
            answer["reason"] = job.error_message()
        elif status != "CANCELLED":
            answer["next"] = f"co quantum result {job_id}"
    emit(answer)


@quantum_app.command("cancel", epilog="Example: co quantum cancel d1a2b3c4d5e6f7g8h9i0")
def cancel(job_id: str = JOB):
    """Take back a job that has not finished. Stops it at once; time already used is not given back."""
    _libraries()
    from qiskit_ibm_runtime.exceptions import RuntimeInvalidStateError

    with _ibm():
        job = _job(job_id)
        try:
            job.cancel()
        except RuntimeInvalidStateError:
            raise ExperimentError(f"The job is already {job.status().lower()}. Next: co quantum result {job_id}") from None
        emit({"job": job_id, "status": job.status().lower()})
