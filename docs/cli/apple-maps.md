# co maps with Apple Maps

`co maps place` and `co maps route` can ask Apple Maps instead of Google. The answers have the same shape.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co maps place "coffee near Town Hall Sydney" --with apple
co maps route "Town Hall Sydney" "Bondi Beach" --with apple
co maps route "Town Hall Sydney" "Bondi Beach" --with apple --mode walk    # or bicycle
co env set CO_MAPS apple                                                   # use it every time
```

Without `--with` and `CO_MAPS`, `co maps` uses the service whose key is saved, and Google when both are.

## Before you use it: Apple's licence

Apple's [developer agreement](https://developer.apple.com/support/terms/apple-developer-program-license-agreement) says that its Maps service is "for use by You only in connection with Your Applications, websites, or web applications" (section 1.2). An agent that works on your own app or website fits that. Looking something up for yourself is not mentioned there. Read its extra terms for maps too (Attachment 6). [As a developer quoted them](https://developer.apple.com/forums/thread/79041), they forbid collecting the answers in a database and showing them on a map that is not Apple's. `co` stores no answers.

## Setup

You need an Apple developer account. There are two ways in.

**A token from the website.** In [your account](https://developer.apple.com/account) open Services, then Maps > Configure > Tokens, and make one of the type Server API. It lasts seven days.

```bash
co env set APPLE_MAPS_TOKEN <token> --secret
```

**A key that stays.** Apple's guide describes a [Maps ID and a private key](https://developer.apple.com/documentation/applemapsserverapi/creating-a-maps-identifier-and-a-private-key), a `.p8` file. Some developers [report](https://developer.apple.com/forums/thread/843129) that their account no longer shows it. With the file, save three settings:

```bash
co env set APPLE_MAPS_KEY_ID ABC123DEFG
co env set APPLE_MAPS_TEAM_ID DEF123GHIJ
co env set APPLE_MAPS_PRIVATE_KEY "$(grep -v -e ----- AuthKey_ABC123DEFG.p8 | tr -d '\n')" --secret
```

Copy the last line as it is. It leaves out the file's first and last line, which begin with dashes. With them, `co env set` takes the key for an option and prints it on the screen.

Apple swaps either one for a token that works for half an hour. `co` keeps that one in its own folder until it ends, and never prints it.

## Check the destination

Apple takes the best match for a name and does not ask. In the [example in its own reference](https://developer.apple.com/documentation/applemapsserverapi/-v1-directions), "San Francisco City Hall, CA" becomes a public library more than two kilometres away. So `route` prints the `origin` and `destination` that Apple took. For a certain place, use its street address, or its latitude and longitude as `"37.7793,-122.4193"`.

## Limits

- 25,000 calls a day for each developer team. After that Apple answers with an error until later.
- No ratings, no opening hours and no public transport times: use `--with google` for those.
- For mainland China use `co amap` or `co baidumap`.

Sources: [Apple Maps Server API](https://developer.apple.com/documentation/applemapsserverapi), [tokens](https://developer.apple.com/documentation/applemapsserverapi/creating-and-using-tokens-with-maps-server-api), [tokens from the website](https://developer.apple.com/documentation/mapkitjs/creating-a-maps-token). Issue [#4297](https://github.com/openonion/connectonion/issues/4297).
