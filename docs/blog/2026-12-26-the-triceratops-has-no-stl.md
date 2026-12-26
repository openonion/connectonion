# The Triceratops has no STL

*2026-12-26*

The plan for `co museum` had one example: find a Triceratops at the Smithsonian and download it with `--format stl`, ready for a 3D printer.

The Smithsonian's 3D API needs no key and finds the skeleton at once. It lists 17 files for it. None is an STL.

So we asked how many STL files there are in the whole collection. Filtering by `file_type` gave 8. That looked bad until we filtered by `model_type` and got 127. Most STLs sit inside a zip, and the API then calls the file type "zip". Two fields have nearly the same name, and one of them hides 120 printable files: corals, a mantis shrimp, a woolly mammoth, the crew hatch of Apollo 11.

The Triceratops comes as an OBJ scan, which slicers open too. We nearly stopped there. Then we looked up an orangutan and got no OBJ either: its bones are PLY files. The collection has 2,122 of those. `co museum` now asks for all three kinds and puts the objects with an STL first. PrusaSlicer 2.7.2 refused a PLY when we tried one, so the answer says it may need converting.

The Triceratops scan exists twice, at 901 megabytes and at 16. The command takes the small one.

The Met had its own surprise. We searched for sunflowers with `hasImages=true`. Of the first four results, only van Gogh's came with an image. Kauffer's, Nolde's and Monet's have an empty image field, and the API marks all three as not public domain. Each result now says whether it is open, and a download of a closed one is refused with the link to its page.

```bash
co museum search triceratops --3d
co museum download d8c623be-4ebc-11ea-b77f-2e728ce88125
```

`co museum` is experimental. If a model does not open in your slicer, write to aaron@openonion.ai with its ID.
