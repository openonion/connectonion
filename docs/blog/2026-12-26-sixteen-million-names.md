# Sixteen million names

*2026-12-26*

A quantum circuit can be a text file of six lines, so an agent can write one. IBM lets anyone run small circuits on real machines, ten minutes in 28 days. Most tries should cost none of that, so `co quantum` starts with a simulator on your own computer.

Qiskit, IBM's library, includes an exact one. Each qubit doubles the numbers it has to keep. We did the sum: 24 qubits are sixteen million numbers, 256 MB. We wrote 24 down as the limit.

Then we ran it. The circuit put 24 qubits in both states and measured them twice. It ended with:

```
MemoryError: Unable to allocate 31.5 GiB
```

The numbers did fit. Before it picks two results, the simulator writes out the name of every possible one: sixteen million names, each 24 characters long. We measured instead of calculating. 16 qubits took 0.5 GB and two seconds. 18 took 1.4 GB. 20 took 5.4 GB. The limit is now 18, and a larger circuit is told so before it starts.

The names held a second surprise. A circuit that sets only the first qubit answers `001`. Qiskit writes the first bit last. An agent that reads from left to right would report the wrong coin, so every answer says which end to start from.

```bash
co quantum run dice.qasm --simulator
```

`co quantum` is experimental. If a circuit gives counts you do not expect, write to aaron@openonion.ai with the file and the output.
