# The link that only mentioned Twitter

`get_social_links()` returned this for a page whose footer linked to `https://notwitter.com/example`:

```python
{'twitter': 'https://notwitter.com/example'}
```

The check was `if any(domain in href for domain in patterns)`. Substring matching over the whole URL. `notwitter.com` contains `twitter.com`, so the link counted. So does `mygithub.com`, and so does the relative path `/twitter.com/about`, which is not a link to anywhere in particular but looks like one to a substring search. The function's answer is what an agent uses to decide where a company actually is on the social web, so a wrong host is worse than no answer: a researcher follows `notwitter.com` and reports a Twitter account that does not exist.

The fix parses the URL and compares the host: a link belongs to a platform when its hostname equals the platform's domain or is a subdomain of it. `twitter.com` and `www.twitter.com` count; `notwitter.com` does not. Relative links and unparseable hrefs are dropped, because they have no host to compare.

Host matching is not a security boundary — `urlparse` does not fetch anything, and a page can still lie about where its links point. But it is the difference between "this URL's host is twitter.com" and "this URL's text contains twitter.com", and only the first is a claim the tool can make. The tests pin all three: a lookalike domain, a path segment that reads like a domain, and a real subdomain that should still count.

The general shape of the bug is worth naming, because it recurs: matching a pattern against a whole string instead of against the field the pattern describes. The string here was a URL; the field was its host. The same mistake shows up in path filters, log greps, and allowlists — anywhere a substring is easier to write than a parse, and wrong in the cases that matter.
