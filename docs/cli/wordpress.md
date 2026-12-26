# co wordpress

Put a Markdown article on your own WordPress site as a draft, look at it, publish it, change it, and put the old text back.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co wordpress pages --search pricing                    # posts and pages, drafts included
co wordpress draft ./article.md                        # makes a draft, prints the preview link
co wordpress draft ./about.md --page                   # a page instead of a post
co wordpress publish 42 --yes
co wordpress read 42                                   # the HTML, and its version
co wordpress update 42 ./article.md --version 2026-12-26T09:30:00 --yes
co wordpress unpublish 42 --yes                        # back to a draft
```

`publish`, `update` and `unpublish` print a preview until you add `--yes`.

## Setup

1. Your site needs `https`. A site on your home network can use `http`, but WordPress then turns application passwords off unless its environment type is `local`.
2. On the site, add a user with the **Editor** role for this. An application password can do everything its user can, and an editor cannot change themes, plugins or users.
3. Sign in as that user, open **Profile**, and make a password under **Application Passwords**.

```bash
co env set WORDPRESS_URL https://www.example.com
co env set WORDPRESS_USERNAME <user name>
co env set WORDPRESS_APP_PASSWORD "xxxx xxxx xxxx xxxx xxxx xxxx" --secret
```

The site's own sign-in password does not work here. Sites hosted on WordPress.com are not covered.

## What happens to the file

- The first `#` heading becomes the title and leaves the text, because the theme prints the title itself. `--title` overrides it.
- Pictures with a path are uploaded to the media library, with their alt text. Paths start at the article's folder. Pictures with a web address stay where they are. A file that is not a picture is refused.
- **A picture is public as soon as it is uploaded**, even while the article is a draft: anyone who has its address can open it.
- A table becomes a table block. The rest opens in WordPress's editor as Classic text, which has a "Convert to blocks" button.
- An `.html` file is sent as it is.

## Changing a page

`read` and `draft` print a `version`, the time of the last change. `update` asks for it, and refuses when somebody changed the text on the site since. WordPress has no way to lock a page during the write, so an edit made in that same moment can still be lost from the page. WordPress keeps it under Revisions.

Before it writes, `update` saves the old text to `wordpress-<id>-<version>.html` in the current folder. Its answer has `put_back`, the one command that restores the old text and title.

Each `update` uploads the article's pictures again. Remove the copies you no longer need in the media library.

## Limits

No themes, plugins, users, categories, tags, featured image or scheduling. No Webflow yet.

Sources: [WordPress REST API](https://developer.wordpress.org/rest-api/), [application passwords](https://make.wordpress.org/core/2020/11/05/application-passwords-integration-guide/). Issue [#4377](https://github.com/openonion/connectonion/issues/4377).
