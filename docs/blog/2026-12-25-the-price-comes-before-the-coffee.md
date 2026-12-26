# The price comes before the coffee

Luckin Coffee opened its ordering system to AI agents this year. You sign in on its site, copy a token, and an agent can find a store, choose a drink and place the order. We wrote `co luckin` so that any agent with a terminal can do it.

The first plan was to wrap the command line that Luckin ships. Its site also publishes the address of its server, with a table for each of the eight calls. So `co luckin` talks to the server directly, and there is no second program to install or keep up to date.

Then came the preview. In most `co` commands, a write without `--yes` prints what would be sent and contacts nobody. For a coffee that preview would be useless. A person deciding whether to buy wants the price, and only Luckin knows it, because coupons are applied on its side. So `co luckin order` asks Luckin for the total first:

```bash
co luckin order 245062453 17443 --option 热
```

It prints the store, its hours, the drink, the discount and the final price. The order is placed when the same command runs with `--yes`.

Changing the size took some reading. One developer reported that every attempt to change an option failed as an illegal parameter. They had tried 0 and 1 for a field called `operation`. Luckin's table says to send 3. Each change also returns a new code for the drink, and the next change has to start from that one. The command does both, and reads the options back at the end, so an order stops if Luckin did not keep one of them.

Payment stays with a person. Luckin returns a WeChat payment link that works only as a QR code, so the command draws the code in the terminal, or saves it as a picture when nobody is looking at the terminal.

`co luckin` is experimental. If your order goes wrong, write to aaron@openonion.ai or [open an issue](https://github.com/openonion/connectonion/issues) with the command and what it printed, without the token.
