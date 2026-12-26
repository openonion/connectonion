# co library

See which library books are due, and renew them if nobody is waiting.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co library list                        # what you borrowed, the one due first on top
co library list --due-within 3         # due in three days or fewer, overdue ones too
co library holds                       # books kept for you, and which are ready
co library renew --due-within 3        # shows which ones the library would renew
co library renew --due-within 3 --yes  # renews them
co library renew 35 --yes              # one book, by its item number from the list
```

## Setup: the library has to allow it

This works with libraries that run [Koha](https://koha-community.org), an open source library system. Koha has an interface for other programs, ILS-DI. It is off until the library turns it on, and it answers only the internet addresses the library lists.

The interface asks for no password. An allowed address can read and renew for every member, so a library will allow only a computer it trusts. That fits a school, a club or an office library, or a library that you run. Most public libraries will say no, and the next section is for them.

Ask the library to set two of Koha's preferences: `ILS-DI` on, and your address in `ILS-DI:AuthorizedIPs`. Then:

```bash
co env set KOHA_URL https://library.example   # the address of its catalogue
co env set KOHA_CARD <card number> --secret
```

Every answer has `card_holder`, such as "Tanya D.". Check it the first time: with a mistyped number you would see another member's books.

## Any other library: read its emails

Most libraries send an email before a book is due. That needs no permission from the library:

```bash
co gmail search "from:library subject:due newer_than:7d"
co gcalendar create --help      # put the date in the calendar
```

Renewing stays on the library's own page.

## What renewing does

Without `--yes` nothing changes, and `library_allows` says for each book whether the library would renew it now. With `--yes`, books the library refuses are listed with the reason, such as "someone else is waiting for it". The new due dates are read from the library again after renewing.

A renewal cannot be taken back. It uses up one of the few that a library allows, and some libraries charge for it. To run this every morning, see [schedule](schedule.md).

## Privacy

What someone reads is private. Titles go from the library to your computer and to whoever reads the output, a model included. Koha also sends the member's birth date and other details; `co library` prints none of them except the short name.

Sources: [Koha's web service preferences](https://koha-community.org/manual/22.05/en/html/webservicespreferences.html), [interfaces in Koha](https://wiki.koha-community.org/wiki/APIs_and_protocols_supported_by_Koha). Issue #4394.
