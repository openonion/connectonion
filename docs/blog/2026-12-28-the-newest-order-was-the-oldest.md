# The newest order was the oldest

`co shopify orders` said it read recent orders. Shopify sorts orders from the oldest unless you ask otherwise, and we did not ask. On a shop with more than one page of orders, an agent asked about this week would have been handed the shop's first twenty orders ever.

We found it while adding what the command lacked, by running it against the public demo shop Shopify keeps for trying out its API. Our tests had used stand-in answers, which come in whatever order we write them.

```bash
co shopify orders --since 2027-01-01
co shopify order "#1001"
```

Orders now come newest first, with their date and total. `order` shows what was bought, how many and at what price. No customer data is read.

Three more connections got the question people ask most:

```bash
co clickup mine <workspace-id> --today
co ticktick today
co salesforce fields Opportunity
```

The first two gather your tasks from every list. The third prints an object's field names, types and allowed values, because until now an agent had to guess them to write a query. `co clickup create` also takes `--due` and `--assignee`.

The Shopify commands ran against the demo shop. ClickUp, TickTick and Salesforce were tested against stand-in answers built from their API descriptions, not on real accounts.
