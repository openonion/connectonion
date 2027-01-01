# Google Search Console from the terminal

Use `co gsc sites` to see which properties the current Google identity can access.
Copy the exact property ID, including the trailing slash for URL prefixes.
Successful commands print JSON to stdout. Errors exit nonzero.

## Connect a Google identity

Enable the [Search Console API](https://developers.google.com/webmaster-tools/v1/prereqs)
in a Google Cloud project. Use an identity with access to the property.
Search Console uses [Google Application Default Credentials](https://cloud.google.com/docs/authentication/application-default-credentials).
Your browser session and `co auth google` for Gmail are separate.

For a human operator, `co ga4 login` signs in once for `co gsc` and `co ga4`,
with two read-only permissions, and leaves your gcloud login alone
([setup, step by step](experimental-integrations.md#sign-in-once-for-ga4-and-search-console)):

```sh
co ga4 login --input-file ~/Downloads/client_secret.json
co gsc sites
```

The gcloud way still works. In a dedicated shell, use an isolated gcloud
configuration so the login leaves your usual cloud account alone. gcloud
refuses a list of scopes without `cloud-platform`, which covers all your
Google Cloud projects.

```sh
export CLOUDSDK_CONFIG="$HOME/.config/gcloud-gsc"
gcloud auth application-default login --client-id-file="$HOME/.config/gsc-client.json" \
  --scopes=https://www.googleapis.com/auth/webmasters.readonly,https://www.googleapis.com/auth/cloud-platform
export GOOGLE_APPLICATION_CREDENTIALS="$CLOUDSDK_CONFIG/application_default_credentials.json"
co gsc sites
```

If GOOGLE_APPLICATION_CREDENTIALS is already set it takes precedence. For
automation, set it to a trusted ADC file for an identity with property access.
Keep credentials and reports out of source control. If the wrong properties
appear, check the chosen account before proceeding. For HTTP 403 check API
enablement, the OAuth grant and property permissions. Existing user credentials
cannot gain extra scopes by running a command.

## Investigate search traffic and indexing

```sh
co gsc performance sc-domain:example.com --start 2026-01-01 --end 2026-01-31 --by query --limit 20
co gsc performance https://docs.example.com/ --start 2026-01-01 --end 2026-01-31 --by page,query --limit 100 --offset 0
co gsc inspect https://docs.example.com/ https://docs.example.com/guide
co gsc sitemaps https://docs.example.com/
co gmail search 'from:sc-noreply@google.com newer_than:7d'
```

Dates are inclusive Pacific calendar days. Keys follow the order in `--by`.
CTR is a fraction. Increase the zero-based offset to fetch another page.
[Search Analytics](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)
returns top rows and can omit queries. Sitemap counts describe submissions.
[URL Inspection](https://developers.google.com/webmaster-tools/v1/urlInspection.index/inspect)
reports Google's stored index information for a single URL. A sitemap with
hundreds of links cannot establish how many are indexed. Gmail search reads
alerts from the separately connected mailbox and sends nothing.

## Submit a sitemap

Only operators who need to submit should authorize the full
`https://www.googleapis.com/auth/webmasters` scope with a write-capable account.
Use a separate configuration for that login to preserve read-only reporting.
Verify the property and sitemap before adding the required confirmation flag.

```sh
co gsc submit https://docs.example.com/ https://docs.example.com/sitemap.xml --yes
```

A successful empty response prints `{}`. Submission does not guarantee indexing.
