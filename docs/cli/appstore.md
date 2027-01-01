# co appstore

Look after the test version of your iPhone app: its builds, its testers, the notes they read, and what they send back. It uses Apple's App Store Connect API.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co appstore apps                                          # names, bundle IDs, Apple IDs
co appstore builds com.example.app                        # version, state, until when it can be tested
co appstore testers com.example.app                       # groups and testers
co appstore add-tester com.example.app sam@example.com --group "Friends"
co appstore notes BUILD_ID                                # what testers read under What to Test
co appstore notes BUILD_ID --input-file notes.txt
co appstore feedback com.example.app                      # comments, screenshots, crashes
co appstore crash-log CRASH_ID > crash.txt
```

`add-tester` and `notes --input-file` print a preview. The same command with `--yes` does it.

## Setup

You need a paid Apple developer account. In [App Store Connect](https://appstoreconnect.apple.com), open your profile, scroll to Individual API Key and choose Generate API Key. Without that button, an admin of your team has to allow it first. Apple lets you download the `.p8` file once.

```bash
co env set APPSTORE_KEY_ID 2X9R4HXF34
co env set APPSTORE_PRIVATE_KEY "$(grep -v -e ----- AuthKey_2X9R4HXF34.p8 | tr -d '\n')" --secret
```

Copy the second line as it is. It leaves out the file's first and last line, which begin with dashes. With them, `co env set` takes the key for an option and prints it on the screen.

This key can do what you can do. A key of the whole team works too, and also needs `co env set APPSTORE_ISSUER_ID <id>`, from Users and Access > Integrations.

`co` signs a new token for each request. Apple accepts it for ten minutes, and it is never printed.

## What happens when

- **Adding a tester:** Apple sends that person an email that invites them to test, as soon as the group has a build they can use. The email cannot be taken back. Somebody who already tests another app of yours joins the group with the same record, and somebody already in the group gets nothing.
- **Changing notes:** testers see the new text in TestFlight. The preview shows the old text, so that you can put it back. When a build has notes in several languages, say which one with `--language`.
- **Feedback:** the links to screenshots come from Apple and work for a limited time, for anybody who has them. The address of the tester is left out.

## Limits

- Not included: uploading a build (Xcode does that), submitting for review, groups, removing testers, prices and sales.
- `testers` shows up to 200, and says how many more there are.

Sources: [API keys](https://developer.apple.com/documentation/appstoreconnectapi/creating-api-keys-for-app-store-connect-api), [tokens](https://developer.apple.com/documentation/appstoreconnectapi/generating-tokens-for-api-requests), [testers and feedback](https://developer.apple.com/documentation/appstoreconnectapi/prerelease-versions-and-beta-testers). Issue [#4287](https://github.com/openonion/connectonion/issues/4287).
