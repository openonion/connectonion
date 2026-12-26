# The log arrived with an error

*2026-12-26*

A deployment fails, and the reason is in its build log. Vercel's own program prints that log with `vercel inspect <deployment> --logs`, so `co vercel logs` was going to be a few lines around it.

We ran Vercel's program against a stand-in for its server with one broken deployment. The log came out complete: `Error: Cannot find module './cart'`. The program then ended with exit code 1.

Exit code 1 is how a program says that it failed. This one had not. Vercel's source explains it: the code repeats the state of the deployment, and an answer about a broken deployment is marked as broken. A wrapper that reads the code first throws the log away and reports a failure without a reason, in the one case the command exists for. Ours was written that way. `co vercel logs` now takes the log when there is one.

Supabase's program had a quieter surprise. We asked it to count rows, and it counted. The rows were in the test database on our computer. That is its default, and the only sign was one line beside the answer: `Target: local stack`. An agent asked "how many orders do we have?" would have reported the test data. `co supabase query` asks the hosted project, wants `--local` for the other one, and names the database in every answer.

n8n's program lists failed runs without saying why they failed. We ran a real n8n with a workflow that breaks every ten seconds. `co n8n executions --failed` opens each run and adds the two things worth knowing:

```json
{"workflow": "Send invoices", "status": "error", "step": "Billing API", "reason": "Billing API answered 503"}
```

All three only read, and all three are experimental. If one of them hides a reason you needed, write to aaron@openonion.ai with the command and what it printed.
