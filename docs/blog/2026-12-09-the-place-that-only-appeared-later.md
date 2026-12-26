# The place that only appeared later

We cut the reader's rail down to three places: Home, Bots and Memory. Every test passed, the screenshots were right, and the preview shipped. Then we opened it on a real notebook and Bots wasn't there.

Opening Memory brought it back. Going Home kept it. A fresh reload of Home took it away again.

## Two readers, one rule

The rail has a simple rule: a place shows once it holds something. Bots holds agents, machines and agent sessions, so it shows once any of those has a page.

The rule was right, and so was the data it saw. The problem was which data it saw. The reader comes in two forms.

- **The offline snapshot** is a file you open from disk. It draws Home from a small Today shell and then, right after boot, loads the rest of the notebook from the same file.
- **The live reader**, the one the Host serves, draws Home from the same shell but loads the rest only when you open a page that needs it, such as a list, a search or Memory.

The Today shell leaves agent sessions out on purpose: there are hundreds of them, and Home never shows them. On the live Home, then, the rail counted agents, machines and sessions among the pages it had loaded, found none, and hid Bots. Opening Memory loaded the notebook, and Bots appeared.

Every rail test opened the offline snapshot, so every test saw the whole notebook.

## The fix is a number

Home doesn't need the sessions, only to know they exist. The snapshot now carries how many sessions the shell held back, and the rail counts those until the full notebook arrives. The top bar's "pages without a Chinese version" count already works this way.

The new test serves the page the way the Host does, with the notebook behind `/rem/data.json`. It checks that Home shows Home, Bots and Memory without asking for the full notebook. It failed on the release and passes now.

The lesson for the reader's tests: a page that loads lazily has two first screens, and both need a test.
