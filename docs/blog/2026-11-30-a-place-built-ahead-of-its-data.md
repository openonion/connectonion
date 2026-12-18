# A place built ahead of its data

The owner opened REM one morning and asked a fair question: the reader used to have Devices, so why was it gone? Had the local scan stopped working? Had the reader lost the row?

Neither had happened. Devices had shipped a few releases earlier as a first-class category. It had a rail row, a record table and its own headings. The catch was that nothing anywhere wrote a `devices/*.md` page. A search of the history for anything that wrote to that folder found one commit, and that commit only added the category to some lists. Real notebooks had no `devices/` directory at all.

The rail was doing what it was built to do. A category added after the first eight shows only once it holds a page. That rule came from an earlier complaint about a rail full of empty places, and it is right. But it means a reader with no data cannot be told apart from a broken one. Half a feature looks exactly like a missing one.

## The tempting fix

The quickest change would have been to show the Devices row all the time. We decided against it. Forcing the row would bring back the empty place the rail rule was written to remove, and it would teach the owner that a visible row means nothing. The fix had to be data: one honest page.

The obvious first page is the machine the notebook runs on. The hard part was deciding what that page may say.

## Evidence, field by field

A device list nobody trusts is worse than none, because every later decision would point at it: which machine may receive which credential, and which one was lost. So the first producer follows one rule. Every fact cites the local source that proved it, and a fact nothing proved says so.

On a test laptop, call it `example-laptop`, the page came out like this:

- **Host** comes from the hostname the operating system reports. It is cited.
- **Address** is the public half of the agent identity in `~/.co`. The producer derives the public key and nothing more; the signing key and the recovery phrase never reach the page text. When there is no identity, the field reads `Unknown (no agent identity in …; run co init)`, which is also what to do about it.
- **Kind** says `laptop` only because `pmset` reported an internal battery. A Linux box with a battery under `/sys/class/power_supply` gets the same answer, and a container marker file gives `container`. Without one of those, Kind is Unknown. We chose a battery over the Mac model identifier, because a battery is a physical fact and a model identifier is only a name we would have to keep mapping.
- **Location** is always Unknown. We could have guessed from a time zone, but a time zone is where a clock is set, not where a machine sits. Writing a city because it seemed plausible is exactly how a device list stops being trustworthy.
- **Role** is owner and **Status** is active, cited to the notebook root on this machine and to the CLI that wrote the page.

"Unknown (why)" is not an unfinished field. It tells the next producer what to look for, and it tells the owner the notebook did not make the answer up.

## Two smaller rules that mattered

**One machine, one page.** The page is found again by its address, not its name, so renaming the laptop updates the same page instead of starting a second one.

**Lost is a state, not a deletion.** If the owner marks a device `revoked` or `lost`, the next run keeps that status. A machine you sold is precisely the one you need to keep seeing, and the producer never deletes a page.

## Owner-private, and what it cost

A device page names your machines and the folders they hold. So every page under `devices/` is now a private page: out of public snapshots and public queries, and never something to share with a partner. The owner's own reader still finds a device page by any word in it, because it searches the owner's local snapshot. The cost is elsewhere: device pages are excluded from public queries and public snapshots, and the query service skips them at cover level. Even at the owner's level it matches them by title only, since a private page keeps no indexed body. We wrote that down rather than loosen the rule.

## How we checked it

The test we cared about most runs the reader's own rail rule in Node against a real snapshot of a test notebook. Before the producer runs, Devices is hidden. After it runs, Devices appears. Other tests cover the remaining claims: no source means no page; one source means one page with its citation; a missing field says Unknown; a renamed host is still one page; revoked stays revoked; a real identity puts only the public address on the page. The page is written on every `co rem init`, and `co rem map devices` refreshes it on demand. The full REM suite passed with the change, 9,239 tests and none failing.

This slice covers only the machine itself. Paired phones, device anchors in the vault and peer machines come next, and each will be held to the same standard: a page exists because a source named the device.
