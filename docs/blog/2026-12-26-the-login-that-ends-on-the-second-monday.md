# The login that ends on the second Monday

The plan was a weekly answer about a website: every Monday, which pages gained and which lost, from Google Analytics and Search Console together. Both commands existed. The sign-in was a gcloud line with three long permissions.

One of the three is `cloud-platform`, which covers every cloud project the person owns. We tried to leave it out, with the exact command from our own guide. gcloud 594 refused it: that permission is required in any list. The guide had been wrong. So `co ga4 login` now talks to Google itself and asks for two read-only permissions.

Google's page on expiry had the next surprise. While an app is in "Testing", every login ends after seven days. A report that runs weekly would work once and then fail, on the second Monday. The guide now says which setting to change first, and when Google names an end date, the command prints it.

Then the word "gained". We simulated 4,000 pages whose readership had not changed. A rule of "20 percent more or less" called 29 percent of them winners or losers. Comparing the difference with the square root of the sum called 4.4 percent. Small pages now get "too little to say".

One field took a while to trust. Google's reference calls the first unfinished day `first_incomplete_date`. Google's published schema calls it `firstIncompleteDate`. We read both, because missing it would show a drop every Monday that never happened.

The setup is in the [guide](../cli/experimental-integrations.md#ga4).
