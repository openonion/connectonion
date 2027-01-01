# co film

Pick tonight's film: what you liked before, and films you have not seen, with their true length, year and director.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co film import ./letterboxd-export.zip              # your ratings, diary, hearts and watchlist
co film liked --since 2025                          # what you rated 4 or more, or gave a heart
co film facts "Perfect Days" --year 2023            # length, director, genres, and whether you saw it
co film search "science fiction" --under 120        # films you have not seen, the best known first
co film search --by "Wim Wenders" --since 1980
co film watched "Perfect Days" --year 2023 --rating 4.5
```

Every command prints JSON. The agent makes the choice. `co film` gives it the facts, so that it does not suggest a film you saw last month or guess how long one is.

## Setup

Facts need no account and no key. To bring in what you liked, open letterboxd.com on a computer and go to **Settings > Data > Export your data**. Give the zip to `co film import` as it was downloaded.

No Letterboxd account? Tell it film by film with `co film watched`.

## Where things stay

- Your films are one file on your computer, `films.json` in co's own folder. Nothing goes to Letterboxd or to anyone else.
- `import` replaces the last import. What you noted with `co film watched` stays as you said it.
- Wikidata is asked about films in general. Your list is compared on your computer.

## What the answers mean

- **`already_seen`** in a search counts the matching films that were left out because you saw them. Titles are compared without accents, punctuation or a leading "The", and the year may differ by one, because a festival and a cinema can show a film in different years. A film saved under a very different title is not recognised.
- **`minutes`** is the longest cut, `other_cuts` the shorter ones. `--under` keeps a film only if its longest cut fits. `null` means that Wikidata has no length.
- **`wikipedias`** is how many languages have an article. It says how well known a film is, and nothing about how good.
- **`on_your_watchlist`** marks a film you once meant to see.

Search looks at the 200 best-known films that fit and shows 10 of them (`--limit`). It takes Wikidata's genres in English: `drama`, `film noir`, `science fiction`. It knows no moods. For "something slow", let the agent choose from the list.

## Sources and rules

- **Facts:** [Wikidata](https://www.wikidata.org/wiki/Wikidata:Data_access), given to the public domain (CC0). Anyone can edit it, so a fact can be wrong or missing. `page` is where to correct it.
- **Letterboxd:** its [API](https://letterboxd.com/api-beta/) is not open for this kind of use, so `co film` reads only the file you export yourself.
- **TMDB** is not used. It needs a key, and its terms on machine learning have to be cleared with TMDB first.
- Where a film can be watched is not here. It differs by country and needs its own source.

Issue: [#4368](https://github.com/openonion/connectonion/issues/4368).
