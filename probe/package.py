import json, pathlib, sys, tarfile, zstandard
out, entry, chrome, probe = map(pathlib.Path, sys.argv[1:5])
out.mkdir(parents=True, exist_ok=True); REV = "154.0.8037.100"; TAG = "windows-x86_64"
rel = out / "release.json"; rel.write_text(json.dumps({"runtime_version": "browser-owned-v1", "platform": TAG, "artifact_id": f"chrome/{REV}/{TAG}.tar.zst", "revision": REV}))
def plain(i): i.uid = i.gid = 0; i.mode = 0o755; return i
with (out / "package.tar.zst").open("wb") as f, zstandard.ZstdCompressor(level=1, threads=-1).stream_writer(f) as z, tarfile.open(fileobj=z, mode="w|") as t:
    t.add(entry, "chrome.exe", filter=plain); t.add(probe / "helper.py", "helper.py", filter=plain); t.add(rel, "runtime/release.json", filter=plain); t.add(chrome, "core", filter=plain)
