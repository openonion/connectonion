# Pairing your own REM devices

Use a distinct ConnectOnion identity on each machine. Check the other
machine's complete public address before approving it. Approval lets REM
treat this device as yours. It grants no Host administrator access.

## With your own mailbox

On both machines connect the same Google account and run the following.

```sh
co rem devices scan --nightly
```

For Microsoft, use `co rem devices scan --outlook --nightly` on both.
This publishes an unsent signed draft in your personal mailbox. Outlook
requires Mail.ReadWrite for these drafts. A read-only shared mailbox is
unsuitable. Enable either or both providers. Omit `--nightly` to run once.

Each new key appears as a question in Today. Approve or decline the full
address. The CLI equivalent for approval is `co rem devices mine ADDRESS`.
A scan publishes updated decisions. A device only accepts a signed affirmation
naming itself from a primary it has already pinned with
`co rem devices pin PRIMARY_ADDRESS`. Without that pin, approve on both.
A mailbox or a successful ping alone cannot make another device yours.

Check both live keys using an existing authenticated SSH alias with
`co rem devices verify ADDRESS --ssh HOST`. Add `--outlook` to verify the
Microsoft account instead. The host must already have your SSH key and its
host key must be known. A device without a mailbox can use `--ssh-only`.

## Without a mailbox

On the inviting machine run `co rem devices invite` from your home directory.
On the new machine run `co rem devices join - --ssh HOST`. At the hidden
prompt paste the private code or full link. This preview requires an existing
SSH route to the inviting computer. The link is CLI input. Avoid placing it
in shell history or a shared chat.

The invitation replaces any previous one and expires in 15 minutes. A proof
bound to both keys and their fresh sealed handshake consumes it once. Five
failed proofs burn it. The derived key stays outside the notebook and is
discarded when consumed, replaced or found expired. Today shows a successful
join or attempted reuse. No mailbox message or invitation secret is sent.

## Revoke

Run `co rem devices not-mine ADDRESS`. The decision is permanent for this
key. It blocks future checks and removes eligibility for new remote work.
Run discovery again to publish the rejection. Other devices learn about it
on a subsequent scan of the same mailbox. Without mailbox discovery, revoke
directly on every affected device. Already running work can continue.
Use `co rem devices nightly disable` to stop the daily job independently.

Coverage uses synthetic notebooks, a simulated Microsoft account and a
socket pair exercising the real sealed exchange. Real accounts, timed
overnight wake, relay redemption and active session teardown are outside
this check.
