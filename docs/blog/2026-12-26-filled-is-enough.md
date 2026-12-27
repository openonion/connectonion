# "(filled)" is enough

To press a button for you, `co browser` lists what is on the page and asks a model which line matches. A filled password field now looks like this in that list:

```text
[1] input "(filled)" placeholder="Password" type=password
```

The model has two questions about a password field: where is it, and does it still need filling? That line answers both. The value stays in the page.

We hide it in the script that builds the list, before anything leaves the browser, so the debug file and the error messages get the same line. A "show password" button turns the field into an ordinary text field, so the script leaves a mark on it and still recognises it afterwards.

Two smaller places follow the same rule. `co browser status` and `co browser tab ls` show a typing command without its text. `keyboard_type` no longer repeats what it typed when the focused field is a password.

The tests type a made-up password into a page and search every one of these places for it.
