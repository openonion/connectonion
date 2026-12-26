# Four prices for one gift

*2026-12-26*

How much free credit does a new ConnectOnion account get? Our own repository had four answers. A menu in the code said $0.10, or $1 if you starred the repo. The models page said 100K tokens. The product page said $5. By this month the real number was zero, and none of those lines had noticed.

The menu had a second problem. It opened GitHub, asked "Have you starred our repository?", and if you answered yes it printed this:

```
✓ We verified your star. Thanks for supporting us!
You now have 100k free tokens!
```

It had checked nothing. When we went to fix the sentence we found that no command could open the menu any more, so we deleted all 200 lines of it.

The replacement is one command per account you can prove is yours:

```bash
co credit github
co credit gmail
co credit outlook
```

Your browser opens the provider's own sign-in page. It shows us who you are and gives `co` no access to your mail or your repositories. Each account counts once. For Gmail and Outlook that means personal addresses; if yours is a work address, use GitHub.

The star is now a request, printed after the sign-in opens. GitHub's Acceptable Use Policies rule out activity "incentivized by" rewards such as credits, so paying for stars was never ours to offer.

The amount is no longer written in `co` or in these docs. The server sends it with the sign-in address, and `co credit` prints what it was told. If the number changes, there is one place to change it.
