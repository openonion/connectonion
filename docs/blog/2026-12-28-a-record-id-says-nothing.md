# A record ID says nothing

`co cloudflare` could show a domain's DNS records and not touch them. It can now add one or change one:

```bash
co cloudflare dns-add example.com A shop.example.com 203.0.113.10 --yes
co cloudflare dns-change example.com <record-id> --content 203.0.113.20 --yes
```

Most of our commands preview without asking the service anything. This one asks first. Cloudflare names a record by a long ID, and "change 372e67954025e0ba to 203.0.113.20" is not something a person can approve. So the preview shows the record's name, type and present value next to the new one. After the change, the old value is printed again, so there is something to go back to. We left out deleting.

`co cloudflare pages` lists your Pages projects, and the deployments of one.

Mastodon has a similar trap. A reply only reaches somebody if it names them, and unless you say otherwise it goes out with your account's usual visibility, which is often public, even when the post was for followers only. `co mastodon reply` reads the post first, names its author and keeps its audience:

```bash
co mastodon replies
co mastodon reply <status-id> "Thanks!" --yes
```

These follow the published API descriptions and were tested against stand-in answers. They have not changed a real DNS record or posted a real reply yet.
