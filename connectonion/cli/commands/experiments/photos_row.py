"""Runs inside osxphotos, not in co: one photo as one line of JSON, for co photos (#4215).

osxphotos has a --json of its own. On macOS 27 libraries, 0.78.3 then opens Apple's MediaAnalysis database for
writing and SQLite tidies it up, which changes the library. Asking only for these fields does not.
"""

import json


def row(photo, options=None, args=None, **kwargs) -> str:
    return json.dumps({
        "id": photo.uuid,
        "date": photo.date.isoformat(),
        "name": photo.original_filename,
        "kind": "movie" if photo.ismovie else "photo",
        "favorite": photo.favorite,
        "quality": photo.score.overall if photo.score else None,
        "title": photo.title,
        "description": photo.description,
        "place": photo.place.name if photo.place else None,
        "people": photo.persons,
        "albums": photo.albums,
        "labels": photo.labels,
        "width": photo.width,
        "height": photo.height,
        "path": photo.path,
        "path_edited": photo.path_edited,
    })
