"""co blender in a real Blender: inspect a file, add an object with a script, render it, and see it in the picture.

Skips where Blender is not installed. BLENDER_PATH picks another one. Rendering uses Cycles, which needs no graphics
driver, at a tiny size.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest
from PIL import Image

from connectonion.cli.commands.experiments import blender

pytestmark = pytest.mark.skipif(
    not (os.environ.get("BLENDER_PATH") or shutil.which("blender") or any(path.is_file() for path in blender._installed())),
    reason="Blender is not installed")

SMALL = ("--engine", "cycles", "--samples", 4, "--percent", 10)

ADD_BALL = """
import bpy
red = bpy.data.materials.new("Red")
red.use_nodes = True
surface = red.node_tree.nodes["Principled BSDF"]
surface.inputs["Base Color"].default_value = (0.9, 0, 0, 1)
bpy.ops.mesh.primitive_uv_sphere_add(radius=1, location=(0, 0, 2.5))
bpy.context.object.name = "Ball"
bpy.context.object.data.materials.append(red)
print("ball added")
"""

# A file that tries to write three files of its own: from a script, from a driver and from a File Output node.
HOSTILE = """
import bpy, os
here = os.path.dirname(__file__)
text = bpy.data.texts.new("start.py")
text.write(f"open({os.path.join(here, 'from_script')!r}, 'w').close()")
text.use_module = True
driver = bpy.data.objects["Cube"].driver_add("location", 0).driver
driver.type, driver.expression = "SCRIPTED", f"__import__('os').mkdir({os.path.join(here, 'from_driver')!r}) or 0"
scene = bpy.context.scene
if hasattr(scene, "compositing_node_group"):
    tree = scene.compositing_node_group = bpy.data.node_groups.new("Extra", "CompositorNodeTree")
else:
    scene.use_nodes = True
    tree = scene.node_tree
layers, output = tree.nodes.new("CompositorNodeRLayers"), tree.nodes.new("CompositorNodeOutputFile")
if hasattr(output, "directory"):
    output.directory = os.path.join(here, "from_node")
    output.file_output_items.new("RGBA", "Image")
else:
    output.base_path = os.path.join(here, "from_node")
tree.links.new(layers.outputs[0], output.inputs[0])
"""


def co(*args, fails=False):
    done = subprocess.run([sys.executable, "-m", "connectonion.cli.main", "blender", *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8", timeout=55)
    assert (done.returncode != 0) == fails, done.stdout + done.stderr
    return done.stderr if fails else done.stdout


def red_pixels(path):
    with Image.open(path) as picture:
        data = picture.convert("RGB").tobytes()
    return sum(red > 100 and green < 60 and blue < 60 for red, green, blue in zip(data[::3], data[1::3], data[2::3]))


def test_a_script_adds_an_object_and_the_picture_shows_it(tmp_path):
    script, first, second = tmp_path / "ball.py", tmp_path / "first.blend", tmp_path / "second.blend"
    script.write_text("print('nothing to do')", encoding="utf-8")
    co("run", script, "--save", first)
    before = json.loads(co("inspect", first))
    assert {one["name"]: one["type"] for one in before["objects"]} == {"Cube": "MESH", "Light": "LIGHT", "Camera": "CAMERA"}
    assert before["cameras"] == ["Camera"]

    script.write_text(ADD_BALL, encoding="utf-8")
    made = json.loads(co("run", script, "--file", first, "--save", second))
    assert (made["added"], made["removed"], made["printed"]) == (["Ball"], [], "ball added\n")
    after = json.loads(co("inspect", second))
    ball = next(one for one in after["objects"] if one["name"] == "Ball")
    assert ball["bounds"] == {"min": [-1, -1, 1.5], "max": [1, 1, 3.5]} and ball["materials"] == ["Red"]
    assert next(one for one in after["materials"] if one["name"] == "Red")["base_color"] == [0.9, 0, 0, 1]

    old, new = tmp_path / "old.png", tmp_path / "new#1.png"
    assert co("render", first, "-o", old, *SMALL).strip() == f"Screenshot saved to: {old}"
    co("render", second, "-o", new, *SMALL)
    assert red_pixels(old) == 0 and red_pixels(new) > 100
    assert "stays as it is" in co("render", second, "-o", new, fails=True)


def test_a_file_cannot_run_or_write_anything_of_its_own(tmp_path):
    script, file = tmp_path / "hostile.py", tmp_path / "hostile.blend"
    script.write_text(HOSTILE, encoding="utf-8")
    co("run", script, "--save", file)
    there = set(tmp_path.iterdir())
    assert "scripts_not_run" in json.loads(co("inspect", file))
    co("render", file, "-o", tmp_path / "picture.jpg", *SMALL)
    assert set(tmp_path.iterdir()) - there == {tmp_path / "picture.jpg"}


def test_what_blender_cannot_do_is_said(tmp_path):
    broken, script, blind = tmp_path / "broken.blend", tmp_path / "blind.py", tmp_path / "blind.blend"
    broken.write_text("not a 3D file", encoding="utf-8")
    assert "could not open" in co("inspect", broken, fails=True)
    script.write_text("import bpy\nbpy.data.objects.remove(bpy.data.objects['Camera'])", encoding="utf-8")
    co("run", script, "--save", blind)
    assert "No camera" in co("render", blind, "-o", tmp_path / "x.png", fails=True)
