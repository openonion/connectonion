# co quantum

Run a small quantum circuit, on this computer for free or on one of IBM's real quantum computers.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co quantum run dice.qasm --simulator         # on this computer: free, no account
co quantum machines                          # IBM's machines, which are up, their queues, your time left
co quantum run dice.qasm --shots 100         # preview: machine, queue, time left
co quantum run dice.qasm --shots 100 --yes   # sends it and prints a job id
co quantum result <job-id>                   # queued, running, or the counts
co quantum cancel <job-id>
```

## Setup

```bash
pip install qiskit-ibm-runtime qiskit-qasm3-import   # IBM's own free packages, about 180 MB
```

The simulator needs nothing else. For a real machine, make a free account at [quantum.cloud.ibm.com](https://quantum.cloud.ibm.com), create an API key there, and save it:

```bash
co env set QISKIT_IBM_TOKEN <key> --secret
```

An account with several instances can name one in `QISKIT_IBM_INSTANCE`. Otherwise IBM's library picks a free one first.

## A circuit

The input is an OpenQASM 3 file. Three coins, tossed at once, make a dice with eight sides:

```
OPENQASM 3.0;
include "stdgates.inc";
qubit[3] q;
bit[3] c;
h q;
c = measure q;
```

```
$ co quantum run dice.qasm --simulator
{"machine": "simulator on this computer", "shots": 100, "counts": {"001": 7, "101": 17, "110": 10, "010": 13, ...}}
```

Read each key from the right: the last character is the first bit in the file. A circuit that turns only `q[0]` to 1 prints `001`.

## A real machine

- The preview shows the machine, how many jobs wait, the time your plan has left, and the circuit in the steps that machine knows.
- `--yes` sends the job and returns at once. It can wait for minutes or hours. `result` says where it is.
- IBM ends a job from `co` after 60 seconds of machine time, so a mistake cannot use up a month's allowance.
- With no time left, `co` sends nothing and says when more comes back. IBM's library would send the job anyway, to wait.
- Real machines make errors, so two runs differ. `co` prints the raw counts and the machine's name and claims no more than that.

IBM's free plan gives the equivalent of up to 10 minutes of machine time in any 28 days, in one region (us-east).

## Limits

- The simulator takes up to 18 qubits (1.4 GB of memory) and circuits whose measurements come at the end. A real machine also takes `if` and measurements in between.
- `co` corrects no errors and runs one circuit at a time.

If your agent already uses MCP, IBM's Qiskit team publishes its own server: [qiskit-ibm-runtime-mcp-server](https://pypi.org/project/qiskit-ibm-runtime-mcp-server/).

Sources: [plans](https://quantum.cloud.ibm.com/docs/en/guides/plans-overview), [usage](https://quantum.cloud.ibm.com/docs/en/api/qiskit-runtime-rest/tags/instances), [Qiskit MCP servers](https://quantum.cloud.ibm.com/docs/en/guides/qiskit-mcp-servers). Issue: [#4300](https://github.com/openonion/connectonion/issues/4300).

IBM and Qiskit are trademarks of IBM. `co` is not made or endorsed by IBM.
