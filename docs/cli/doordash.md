# co doordash

Find food or groceries on [DoorDash](https://www.doordash.com), fill a cart, and get the link where a person checks it and pays.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co doordash search "pad thai"                  # restaurants
co doordash stores grocery                     # shops: grocery, convenience or retail
co doordash menu STORE_ID                      # a restaurant's menu
co doordash menu STORE_ID --find "oat milk"    # products in a shop
co doordash menu STORE_ID --item ITEM_ID       # one product, with the menu_id that add needs
co doordash add STORE_ID MENU_ID ITEM_ID --name "Oat milk" --count 2 --yes
co doordash cart                               # open carts; with a CART_UUID, what is in one
co doordash checkout CART_UUID                 # full price, and the link to pay
co doordash empty CART_UUID --yes              # delete a cart
```

`co` can't order. DoorDash's own program has an order command that charges the saved card at once; `co` leaves it out, and `checkout` gives the person a link instead.

## Setup

DoorDash's program, `dd-cli`, is in a limited beta with a waitlist.

1. Join the waitlist at [developer.doordash.com](https://developer.doordash.com/en-US/mcp/).
2. Download `dd-cli` from [DoorDash's releases](https://github.com/doordash-oss/doordash-cli/releases) and check its SHA256. It runs on macOS with Apple silicon and on Linux x86_64. The npm packages `doordash-cli` and `dd-cli` are not DoorDash's.
3. Run `dd-cli login`. DoorDash's program keeps the login; `co` never sees it.

## Good to know

- Answers are `dd-cli`'s own JSON, unchanged.
- `add` puts in one item at a time and fails with DoorDash's reason when an item is not available, so nothing goes missing quietly.
- An option such as sauce or size goes in `--choices`, with its ID from the menu.
- DoorDash wants a reason with every call. `co` always sends the same sentence, "Fill a cart that the account holder will check and pay for.", and nothing about the person.
- `--address` takes an ID from `co doordash addresses`. Without it DoorDash uses the default address.

Sources: [command reference](https://developer.doordash.com/en-US/docs/cli/reference/commands), [DoorDash's repository](https://github.com/doordash-oss/doordash-cli). Issue: #4346. For a whole shopping list in the United States or Canada, see [co instacart](instacart.md).
