# The cart stops before the card

*2026-12-26*

"We're out of milk and eggs" is a sentence. Turning it into a full cart is twenty minutes of tapping. An agent can do the tapping, and the person should still be the one who pays.

Two services we looked at have an official way to split the work like that. Instacart takes a shopping list and returns a page. The person opens it, picks a shop, checks what was matched, and pays there. `co instacart list` makes that page.

DoorDash has a program of its own, `dd-cli`, in a limited beta. It can search, fill a cart and place an order on the saved card. `co doordash` wraps everything up to the last step. There is no order command in it at all. `co doordash checkout` prints the full price and DoorDash's own link for paying in the browser.

Finding the right `dd-cli` took some care. npm has a package called `dd-cli` and one called `doordash-cli`, and DoorDash publishes neither. Its own program comes from the releases page of its GitHub repository. An agent told to "install the DoorDash CLI" could easily pick the wrong one and sign in with it, so the error message now names the right place and warns about the others.

`dd-cli` also asks for a reason with every call, "who it's for and why", and sends it to DoorDash. An agent would happily explain the whole family dinner. `co` always sends the same neutral sentence.

```bash
co instacart list "whole milk=1 gallon" "eggs=12" "bananas"
```

Both commands are experimental. If the wrong thing lands in a cart, write to aaron@openonion.ai with the command you ran.
