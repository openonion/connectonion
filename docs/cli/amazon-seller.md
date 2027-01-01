# co amazon-seller

The orders of your own Amazon shop, and what is running low. Read-only.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co amazon-seller orders --since 2026-12-01
co amazon-seller orders --status unshipped    # what still has to leave, and until when
co amazon-seller stock --low 10               # what has 10 or fewer left to sell
```

## Setup

This is for a seller's own shop, through Amazon's Selling Partner API.

1. In Seller Central, under Apps and Services, Develop Apps, register as a private developer. Amazon reviews the request and can refuse it.
2. Make an app and give it the role **Product Listing**. That one role covers all three things `co` reads.
3. Choose Authorize app for your own shop, as its primary user. Amazon shows a refresh token.
4. Save the settings:

   ```bash
   co env set AMAZON_CLIENT_ID <id> --secret
   co env set AMAZON_CLIENT_SECRET <secret> --secret
   co env set AMAZON_REFRESH_TOKEN <token> --secret
   co env set AMAZON_COUNTRY AU
   co env set AMAZON_SELLER_ID <id>      # only for stock that you ship yourself
   ```

`AMAZON_COUNTRY` is one of US, CA, MX, BR, IE, ES, UK, FR, BE, NL, DE, IT, SE, ZA, PL, EG, TR, SA, AE, IN, SG, AU, JP. `co` reads one country at a time.

Amazon says that sellers who use this API only for their own business [pay no extra fee](https://developer.amazonservices.com/spp-announcement).

## Orders

Each order shows what was bought, its status, who ships it, the last moment to ship, and what you receive. Buyers' names, emails and addresses are not in it: `co` never asks Amazon for them.

A page holds 50 orders, or up to 100 with `--limit`. When there are more, `next` holds the command for the next page. Amazon allows 20 requests for orders in a row and then one every three minutes, so use a large page and `--status` instead of many small ones.

## Stock

The lowest comes first. `can_sell` is what a customer can buy now. Units on their way to Amazon (`on_the_way`) and units Amazon cannot sell (`broken`) are listed next to it and do not count.

- **Shipped by Amazon:** always read.
- **Shipped by you:** read when `AMAZON_SELLER_ID` is saved. Amazon only knows the number you gave it.

One command reads all pages, up to 50 of each kind, and says so when a shop is larger. A product that you no longer sell can still be in Amazon's list, with 0.

## Agents on Amazon

Since March 4, 2026 Amazon's agreement with sellers asks AI agents to [identify themselves as automated and to stop when Amazon asks](https://sellercentral.amazon.com/seller-forums/discussions/t/84e3f6b1-42f7-4cf3-a189-a5cc8d78d838). Every request from `co` carries `ConnectOnion/<version> (...; Agent=automated)` as its user agent. Read the policy in Seller Central before you let an agent run this on its own.

Not included: changing stock, prices, shipping, messages to buyers, reports and advertising.

Sources: [Orders](https://developer-docs.amazon/sp-api/docs/get-order-information), [who may read what](https://developer-docs.amazon/sp-api/docs/role-mappings), [Amazon's API models](https://github.com/amzn/selling-partner-api-models). Issue [#4294](https://github.com/openonion/connectonion/issues/4294).
