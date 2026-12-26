"""The Blender side of co blender (#4199).

blender.py starts the user's own Blender with this file. It runs in Blender's Python, never in co's: one request comes
in as JSON after "--", and one answer goes to the file the request names, because Blender prints lines of its own.
"""

import contextlib
import io
import json
import math
import os
import runpy
import shutil
import sys
import traceback

MOST = 50  # names listed before "and N more"

# Blender has renamed EEVEE twice, so the first name this version knows is the one to use.
ENGINES = {"eevee": ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"), "cycles": ("CYCLES",), "workbench": ("BLENDER_WORKBENCH",)}


class Refused(Exception):
    """Something the agent can act on. The text ends with what to do next."""


def few(names, most=MOST) -> list:
    names = list(names)
    return names if len(names) <= most else [*names[:most], f"... and {len(names) - most} more"]


def reason(error) -> str:
    """Blender's own sentence, on one line and ending in a full stop."""
    lines = [line.strip().removeprefix("Error: ").rstrip(".") for line in str(error).splitlines() if line.strip()]
    return " / ".join(dict.fromkeys(lines)) + "."


def rounded(values) -> list:
    return [round(value, 4) + 0.0 for value in values]  # + 0.0 turns -0.0 into 0.0


def open_file(bpy, path: str) -> None:
    """Open a file without running any script or driver expression inside it."""
    try:
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
    except RuntimeError as error:
        raise Refused(f"Blender could not open {path}: {reason(error)} Next: check the file") from None
    bpy.context.view_layer.update()


# -- inspect ------------------------------------------------------------------------

def describe_object(ob, scene, graph) -> dict:
    from mathutils import Vector

    said = {"name": ob.name, "type": ob.type, "location": rounded(ob.matrix_world.translation),
            "rotation_degrees": rounded(math.degrees(angle) for angle in ob.matrix_world.to_euler())}
    if ob.type in ("MESH", "CURVE", "CURVES", "SURFACE", "META", "FONT", "VOLUME", "POINTCLOUD"):
        # The box as it will render, with modifiers, in world units: where the thing starts and ends on each axis.
        corners = [ob.matrix_world @ Vector(corner) for corner in ob.evaluated_get(graph).bound_box]
        said["bounds"] = {"min": rounded(map(min, zip(*corners))), "max": rounded(map(max, zip(*corners)))}
        said["materials"] = [slot.material.name for slot in ob.material_slots if slot.material]
    if ob.type == "MESH":
        said.update(vertices=len(ob.data.vertices), faces=len(ob.data.polygons))
    if ob.type == "LIGHT":
        said.update(light=ob.data.type, energy=round(ob.data.energy, 4))
    if ob.type == "CAMERA":
        said.update(lens_mm=round(ob.data.lens, 2), used=ob == scene.camera)
    if ob.modifiers:
        said["modifiers"] = [modifier.type for modifier in ob.modifiers]
    if ob.parent:
        said["parent"] = ob.parent.name
    if ob.animation_data and ob.animation_data.action:
        said["animated"] = True
    if ob.hide_render:
        said["hidden_in_render"] = True
    return said


def describe_material(material) -> dict:
    said = {"name": material.name}
    nodes = material.node_tree.nodes if material.node_tree else []
    surface = next((node for node in nodes if node.type == "BSDF_PRINCIPLED"), None)
    if surface:
        for name in ("Base Color", "Metallic", "Roughness"):
            if not surface.inputs[name].is_linked:  # a linked one comes from other nodes, not from this number
                value = surface.inputs[name].default_value
                said[name.lower().replace(" ", "_")] = round(value, 4) if isinstance(value, float) else rounded(value)
    images = [node.image.name for node in nodes if node.type == "TEX_IMAGE" and node.image]
    return {**said, "images": images} if images else said


def missing_files(bpy) -> list:
    """Pictures and linked files that this file points to and that are not there."""
    images = [image for image in bpy.data.images if image.source == "FILE" and image.filepath and not image.packed_file]
    paths = {bpy.path.abspath(one.filepath, library=one.library) for one in images}
    paths |= {bpy.path.abspath(one.filepath) for one in bpy.data.libraries}
    return sorted(path for path in paths if not os.path.exists(path))


def inspect(bpy, job: dict) -> dict:
    open_file(bpy, job["file"])
    scene, render = bpy.context.scene, bpy.context.scene.render
    graph = bpy.context.evaluated_depsgraph_get()
    objects, share = list(scene.objects), render.resolution_percentage / 100
    said = {
        "file": job["file"],
        "saved_by_blender": ".".join(map(str, bpy.data.version[:2])),
        "scene": scene.name,
        "scenes": few(one.name for one in bpy.data.scenes),
        "frames": [scene.frame_start, scene.frame_end],
        "frame": scene.frame_current,
        "render": {"engine": render.engine, "camera": scene.camera.name if scene.camera else None,
                   "size": [int(render.resolution_x * share), int(render.resolution_y * share)]},
        "cameras": few(ob.name for ob in objects if ob.type == "CAMERA"),
        "object_count": len(objects),
        "objects": [describe_object(ob, scene, graph) for ob in objects[:job["limit"]]],
        "material_count": len(bpy.data.materials),
        "materials": [describe_material(material) for material in bpy.data.materials[:job["limit"]]],
    }
    if missing := missing_files(bpy):
        said["missing_files"] = few(missing)
    if bpy.app.autoexec_fail:
        said["scripts_not_run"] = bpy.app.autoexec_fail_message
    return said


# -- run ----------------------------------------------------------------------------

def run(bpy, job: dict) -> dict:
    if job["file"]:
        open_file(bpy, job["file"])
    else:
        bpy.ops.wm.read_homefile(use_factory_startup=True)
    script, printed, before = job["script"], io.StringIO(), {ob.name for ob in bpy.data.objects}
    sys.path.insert(0, os.path.dirname(script))  # so that it can import a file beside it, as with python
    sys.argv = [script]
    try:
        with contextlib.redirect_stdout(printed):
            runpy.run_path(script, run_name="__main__")
    except SystemExit as stop:
        if stop.code not in (None, 0):
            raise Refused(script_failed(job, f"stopped itself: {stop.code}", printed)) from None
    except SyntaxError as error:
        where = f" line {error.lineno}" if error.filename == script else f" ({error.filename} line {error.lineno})"
        raise Refused(script_failed(job, f"{where[1:]}: SyntaxError: {error.msg}", printed)) from None
    except Exception as error:
        lines = [frame.lineno for frame in traceback.extract_tb(error.__traceback__) if frame.filename == script]
        where = f"line {lines[-1]}: " if lines else ""
        raise Refused(script_failed(job, f"{where}{type(error).__name__}: {error}", printed)) from None
    after = {ob.name for ob in bpy.data.objects}
    said = {"added": few(sorted(after - before)), "removed": few(sorted(before - after)), "object_count": len(after),
            "printed": printed.getvalue(), "saved": None}
    if job["save"]:
        try:
            bpy.ops.wm.save_as_mainfile(filepath=job["save"])
        except RuntimeError as error:
            raise Refused(f"The script ran, but Blender could not save {job['save']}: {reason(error)} "
                          "Next: co blender run --help") from None
        said["saved"] = job["save"]
    return said


def script_failed(job: dict, why: str, printed) -> str:
    said = printed.getvalue().rstrip()
    return ((f"The script printed:\n{said}\n" if said else "")
            + f"{os.path.basename(job['script'])} {why.rstrip()}. The result was not saved. "
              "Next: correct the script and run the same command again")


# -- render -------------------------------------------------------------------------

def set_engine(render, wanted: str) -> None:
    for name in ENGINES[wanted]:
        with contextlib.suppress(TypeError):  # not in this version, or not in this build
            render.engine = name
            return
    raise Refused(f"This Blender has no {wanted}. Next: co blender render --help")


def allow_no_denoiser(scene) -> None:
    """Blender from a Linux distribution can lack Cycles' denoiser, and Cycles then refuses to render at all."""
    with contextlib.suppress(ImportError):
        import _cycles
        if not _cycles.with_openimagedenoise:
            scene.cycles.use_denoising = False


def silence_file_outputs(bpy) -> None:
    """A File Output node writes pictures of its own to paths inside the file, over whatever is there."""
    trees = [getattr(scene, "node_tree", None) for scene in bpy.data.scenes] + list(bpy.data.node_groups)
    for tree in filter(None, trees):
        for node in tree.nodes:
            if node.bl_idname == "CompositorNodeOutputFile":
                node.mute = True


def render(bpy, job: dict) -> dict:
    open_file(bpy, job["file"])
    scene = bpy.context.scene
    cameras = [ob.name for ob in scene.objects if ob.type == "CAMERA"]
    if job["camera"]:
        if job["camera"] not in cameras:
            raise Refused(f"There is no camera named {job['camera']}. Cameras in this file: "
                          f"{', '.join(few(cameras)) or 'none'}. Next: co blender inspect <file.blend>")
        scene.camera = scene.objects[job["camera"]]
    if not scene.camera:
        raise Refused(f"No camera is in use. Cameras in this file: {', '.join(few(cameras)) or 'none'}. Name one with "
                      "--camera, or add one with a script that sets bpy.context.scene.camera. "
                      "Next: co blender run <script.py> --file <file.blend> --save <new.blend>")
    if job["engine"]:
        set_engine(scene.render, job["engine"])
    allow_no_denoiser(scene)
    if job["samples"]:
        scene.cycles.samples = scene.eevee.taa_render_samples = job["samples"]
    if job["percent"]:
        scene.render.resolution_percentage = job["percent"]
    if job["frame"] is not None:
        scene.frame_set(job["frame"])
    silence_file_outputs(bpy)
    settings, extension = scene.render.image_settings, os.path.splitext(job["output"])[1].lower()
    if hasattr(settings, "media_type"):  # Blender 5: a file set up for video refuses a picture format before this
        settings.media_type = "IMAGE"
    settings.file_format = "PNG" if extension == ".png" else "JPEG"
    # Not straight to the output: Blender would read # in its name as the frame number.
    picture = os.path.join(os.path.dirname(job["answer"]), "picture" + (".png" if extension == ".png" else ".jpg"))
    scene.render.filepath = picture
    scene.render.use_stamp_filename = False  # else the picture carries the path of the file, with the user's name in it
    try:
        bpy.ops.render.render(write_still=True)
    except RuntimeError as error:
        raise Refused(f"Blender could not render: {reason(error)} Next: co blender render --help") from None
    if not os.path.exists(picture):
        raise Refused("Blender rendered but wrote no picture. Next: co blender inspect <file.blend>")
    shutil.move(picture, job["output"])
    return {"saved": job["output"], "scripts_not_run": bpy.app.autoexec_fail}


def main() -> None:
    import bpy

    job = json.loads(sys.argv[sys.argv.index("--") + 1])
    try:
        answer = {"inspect": inspect, "run": run, "render": render}[job["do"]](bpy, job)
    except Refused as refusal:
        answer = {"refused": str(refusal)}
    with open(job["answer"], "w", encoding="utf-8") as file:
        json.dump(answer, file)


if __name__ == "__main__":
    main()
