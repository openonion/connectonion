# Two people called Alice

Bob's notes included the same sentence under two teams. Each sentence linked to a different Alice. A people merge made the lines identical. Undo found the first line and restored the link there. Now the two teams had each other's Alice.

The command already remembered what each line said. It now keeps the original position, the number of identical lines after the merge, and a digest of the saved page. When the page is unchanged, Undo knows exactly which line to put back.

If someone has edited the page, an ambiguous match stays untouched. An older receipt with no positions also leaves the links alone. In either case the command reports `links_unknown` so the owner knows what remains to check. This also matters when a previous Undo stopped after writing the page and before removing the alias.

The tests for #4722 place the two people in both orders and repeat the operation after a later edit and an interruption.
