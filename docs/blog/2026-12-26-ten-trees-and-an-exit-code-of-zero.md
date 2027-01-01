# Ten trees and an exit code of zero

*2026-12-26*

"Put ten trees around the house and show me" is a fair thing to ask an agent. A Godot project is a folder of text files, so writing the trees was the easy half. We wrote a yard, a house and a short script, and Godot drew it: ten green cones in a ring, with their shadows.

The other half is knowing when it went wrong. We put a word into a variable meant for a number and ran the game without a window. Godot printed the error and ended with exit code 0. A script that crashed halfway: 0 again. The import step said nothing about either.

Godot has an option for this, `--check-only`. We pointed it at a correct script that adds a point to the score. It answered "Identifier not found: Score". The score lives in an autoload, a script that Godot loads for the whole game, and that option does not know about those. An agent that believed it would start repairing healthy code.

So `co godot check` starts the project and loads every scene, script and resource inside it, where the score exists. It then reads what Godot said:

```json
{"ok": false, "files": 9, "errors": [{"error": "Parse Error: Cannot assign a value of type \"String\" as \"int\".", "at": "res://lamp.gd:3"}]}
```

Pictures had their own trap. `--headless` is the way to run Godot on a server, and Godot also has a film mode. Together they crashed. The film mode needs a screen to draw on, so on a server `co godot shot` brings a virtual one.

`co godot` is experimental. If it calls a good project broken, write to aaron@openonion.ai with the command and what it printed.
