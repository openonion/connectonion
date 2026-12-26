# co instacart

Turn a shopping list into an [Instacart](https://www.instacart.com) page where a person picks a shop, checks the cart and pays. United States and Canada.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co instacart shops 94103                                     # which shops deliver there
co instacart list "whole milk=1 gallon" "eggs=12" "bananas"  # how Instacart would read the list
co instacart list "whole milk=1 gallon" "eggs=12" "bananas" --yes
```

The last command creates the page and prints its link:

```json
{"open_this": "https://...", "items": 3, "next": "Give the person the link. They pick a shop, ..."}
```

`co` never orders and never pays. The person does both on Instacart's page.

## Setup

Make a key in the Instacart Developer Dashboard. Instacart decides who gets access.

```bash
co env set INSTACART_API_KEY <key> --secret
```

A development key works only with `--test`, which uses Instacart's development server.

## Writing the list

- One item per argument: `"flour=2 lb"`, `"eggs=12"` for twelve pieces, or `"bananas"` for one.
- Units are Instacart's own, such as each, package, can, bunch, lb, oz, kg, g, gallon, liter and ml. `co` refuses any other, because Instacart could not match the quantity.
- `--diet VEGAN` applies to every item. The filter goes by the shop's data, so for an allergy the person must read each label.
- Instacart searches for each name in the shop that the person picks. Ask them to check every match: a list says "milk", and a shop has twenty.
- The link opens without a sign-in, so leave out anything private. The page expires after 30 days, or after `--days`.

Sources: [shopping list page](https://docs.instacart.com/developer_platform_api/api/products/create_shopping_list_page), [units](https://docs.instacart.com/developer_platform_api/api/units_of_measurement), [terms](https://docs.instacart.com/developer_platform_api/guide/terms_and_policies/developer_terms). Issue: #4346. For restaurants, see [co doordash](doordash.md).
