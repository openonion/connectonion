# co museum

Find a museum object, and download its open 3D model from the Smithsonian or its open picture from The Met.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co museum search "mantis shrimp" --3d        # 3D models only, from the Smithsonian
co museum search sunflowers --from met       # pictures only, from The Met
co museum show OBJECT_ID                     # licence, link and every file
co museum download OBJECT_ID                 # the file that prints best, or the picture
co museum download OBJECT_ID --format obj -o ~/Prints
co museum download OBJECT_ID --file NAME.zip # one exact file that show listed
```

There is nothing to set up: neither museum asks for a key.

## Searching

`search` asks both museums. Each result has its `id`, `title`, `museum`, `licence`, `link` and `formats`; The Met adds the maker, date, medium and credit line. `more` says whether further objects match.

- The Smithsonian's fossils and animals carry scientific names. `triceratops` finds the skeleton and `dinosaur` does not.
- A result with `"open": false` has no picture to download. The Met lists it anyway, and `link` shows it.

## Printing a model

| Format | What it is |
|---|---|
| `stl` | made for printing by the museum, usually watertight; only some objects have one, and they come first in a search |
| `obj` | the scan itself; slicers open it and may need to repair it |
| `ply` | the scan itself, mostly bones of apes and other mammals; some slicers refuse it, and Blender or MeshLab turns it into an STL |
| `glb`, `gltf`, `usdz` | for viewing on a screen or in AR |

Without `--format`, `download` takes the first of STL, OBJ and PLY that the object has. It leaves out the full resolution scan when a lighter one exists, since a full one can pass a gigabyte. When an object has several parts, such as a skull and a jaw, it names them and you pick with `--file`.

Most models arrive zipped, and `download` unpacks those into a folder. Then slice the model with your own slicer, for example `prusa-slicer --export-gcode model.obj`, and hand the result to `co octoprint upload`. Model files do not say their unit, so check the size in the slicer first.

## Licences

`download` takes only what the museum has released as CC0, which allows any use. For the Smithsonian that is every file its 3D API lists. For The Met it is the works it marks as public domain. Naming the museum is not required and is good manners.

CC0 settles copyright. It does not settle respect: read the object's page before printing human remains or something sacred. Neither API passes such notes on.

## Limits

- The Met asks for at most 80 requests a second. A search makes one request, and one more for each object it shows.
- The Smithsonian calls its 3D API alpha, so it may change. It gives no maker or date; the link does.
- Not included: the Smithsonian's pictures and texts, which need a key from api.data.gov, and slicing.

Sources: [Smithsonian open source resources](https://3d.si.edu/open-source-resources), [3D API](https://3d-api.si.edu/api-docs/), [The Met Collection API](https://metmuseum.github.io). Issue [#4329](https://github.com/openonion/connectonion/issues/4329).
