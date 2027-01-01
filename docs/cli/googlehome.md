# co googlehome

Read and control the devices in your Google Home, through the server Google runs for its users' own agents.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

**Who can use it:** so far only subscribers of Google Home Premium Advanced (20 US dollars a month) in the United States. Google has not said when other countries follow. Everywhere else, use `co hass` (Home Assistant).

```bash
co googlehome devices                                      # names, IDs, rooms, traits
co googlehome state "Living room"                          # every device whose name or room fits
co googlehome commands "Living room lamp"                  # what it can be told, with limits
co googlehome set "Living room lamp" OnOff.On              # preview
co googlehome set "Living room lamp" OnOff.On --yes
co googlehome events --since today                         # or 2026-12-24T18:00
co googlehome events --captions                            # with what cameras saw, in words
```

## Setup

Google asks every user for a project of their own. This takes about ten minutes, once.

1. Create a project at <https://console.cloud.google.com/projectcreate>.
2. In that project, open APIs & Services > Enabled APIs & services, add **Home API** and enable it.
3. Open Google Auth Platform. Fill in the app name and your email, and choose **External** as the audience.
4. Under Audience, publish the app. Google asks for the address of a website, a privacy policy and terms for that. Or leave it in Testing and add yourself as a test user; then you sign in again every 7 days.
5. Under Clients, create an OAuth client of the type **Web application** with exactly this redirect URI: `http://127.0.0.1:8989/oauth/callback`
6. Save its ID and secret, and sign in:

```bash
co env set GOOGLEHOME_CLIENT_ID <id> --secret
co env set GOOGLEHOME_CLIENT_SECRET <secret> --secret
co googlehome login                # prints a link
co googlehome login '<address>'    # the whole address you land on; that page cannot load, and that is expected
```

The sign-in is kept encrypted by `co` and renews itself. Take it back in the Google Home app or in your Google Account.

## Giving a device a command

`set` takes a command that Google lists for that very device, and `co` refuses any other before it sends anything. Look first:

```bash
co googlehome commands "Living room lamp"
co googlehome set "Living room lamp" LevelControl.MoveToLevel '{"level": 102}' --yes
```

Mind the limits it shows: a level that goes to 254 makes 102 a brightness of 40 percent. After `--yes`, `co` prints the state it reads back.

When two devices share a name, `co` lists their IDs and does nothing. Google itself blocks some actions, such as unlocking a door or disarming an alarm, and `co` passes on its refusal.

## Privacy

- Camera descriptions talk about people. They come only with `--captions`.
- What a command prints goes to whichever model your agent uses. The history shows when people are at home.
- Tell the people you live with that an agent is connected, as Google advises.

## Limits

- `events` stops at 500 for each home and then says `"more": true`. Use a later `--since`.
- Google limits how often you may ask and gives no number.
- Not included: creating automations, camera pictures.

Sources: [Google's setup](https://developers.home.google.com/mcp/home), [tool reference](https://developers.home.google.com/reference/home/mcp), [who can use it](https://techcrunch.com/2026/09/16/your-ai-agents-can-now-control-your-google-home-devices/). Issue [#4385](https://github.com/openonion/connectonion/issues/4385).
