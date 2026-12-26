# co godot

Check, run, picture, film and export a [Godot](https://godotengine.org) game project, without opening the editor.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co godot check ./game                                      # every broken scene, script and resource, with its line
co godot run ./game --seconds 10                           # play without a window: its prints and its errors
co godot shot ./game --output now.png                      # what the player sees after 1 second
co godot film ./game --seconds 10 --output play.avi        # a film with sound
co godot export ./game --preset Web --output build/index.html
```

A Godot project is a folder of plain text files, so an agent writes the scenes (`.tscn`) and scripts (`.gd`) itself. These commands tell it what it got.

## Setup

Install Godot 4 from [godotengine.org](https://godotengine.org/download) or a package manager. `co` looks for `godot` and `godot4` on the PATH and for `Godot.app` in Applications. Anywhere else:

```bash
co env set GODOT_PATH <path to the program>
```

On a server without a screen, `shot` and `film` also need `apt-get install -y xvfb libgl1-mesa-dri`.

## A scene to start with

Two files make a project. `project.godot`:

```ini
config_version=5

[application]
config/name="Yard"
run/main_scene="res://yard.tscn"
```

`yard.tscn`, one red box, a light and a camera:

```ini
[gd_scene load_steps=3 format=3]

[sub_resource type="StandardMaterial3D" id="red"]
albedo_color = Color(0.8, 0.3, 0.2, 1)

[sub_resource type="BoxMesh" id="box"]
material = SubResource("red")

[node name="Yard" type="Node3D"]

[node name="Box" type="MeshInstance3D" parent="."]
mesh = SubResource("box")

[node name="Sun" type="DirectionalLight3D" parent="."]
transform = Transform3D(0.8, -0.35, 0.48, 0, 0.81, 0.59, -0.6, -0.47, 0.65, 0, 8, 0)

[node name="Camera" type="Camera3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 3)
```

Then `co godot shot . --output now.png`, change a file, and look again.

## What they print

One JSON object. `ok` is false, and the exit code 1, when there was any error. Each error is listed once, with its line in the project when Godot names one:

```json
{"ok": false, "printed": [], "errors": [{"error": "Invalid call. Nonexistent function 'go' in base 'Nil'.", "at": "res://runtime.gd:4"}]}
```

Godot itself ends with exit code 0 when a script is broken, so do not go by its exit code when you run it yourself.

- `check` loads every file. A mistake that only shows in play needs `run`, `shot` or `film`.
- `run` prints the last 100 lines the game printed. `--scene test.tscn` plays another scene, for example one that tests the game and prints what it found.
- `shot` and `film` start the game from its beginning each time, at 30 pictures a second. Nothing presses keys, so let a test scene or script play.
- `--seconds` and `--at` count game time. The computer may need more or less. After `--timeout` real seconds (300) Godot is stopped.

## Exporting

`export` needs a preset, which you make in Godot under Project > Export and which is saved in the project as `export_presets.cfg`. It also needs Godot's export templates: Editor > Manage Export Templates > Download and Install.

## Good to know

- These commands run the project's own code with your rights. Read a project somebody else made before you run it.
- Godot keeps an import cache in the project's `.godot` folder and adds a small `.uid` file next to each script. Keep the `.uid` files in version control, not the folder.
- On a computer with a screen, `shot` and `film` open the game's window for a moment.

Not included: Unity and Unreal Engine, pressing keys, and editing scenes in an open editor.

Sources: [command line](https://docs.godotengine.org/en/stable/tutorials/editor/command_line_tutorial.html), [movie writer](https://docs.godotengine.org/en/stable/tutorials/animation/creating_movies.html). Issue: [#4296](https://github.com/openonion/connectonion/issues/4296).
