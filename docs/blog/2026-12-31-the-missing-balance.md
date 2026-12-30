# The missing balance

We made the first request in `co status` fail three times on purpose. Twice we still got the balance. The third time both connections failed, and the command left the balance blank.

The first request signs you in. If the connection drops, the server may already have issued a token. Sending the login again seemed like a lot to do to find out how much credit was left.

An account that has signed in before usually has a token already. When it names the same identity, we can use it to read the profile once. We check the address in the reply before printing any amounts. The profile leaves out the email address, so the email line says it's unavailable.

The third run mattered for a different reason. A script can read the exit code without reading a word of the output. We found that an HTTP 503 could print an error and exit successfully. Now a script gets exit code 1 if the account lookup fails. It can tell that case apart from a real balance of zero.
