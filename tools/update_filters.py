"""Downloads NeverSink's PoE2 loot filter (MIT) into assets/filters: its 7 strictness files, the licence and the
version. Run when a new release is out: python tools/update_filters.py"""
import io
import json
import os
import urllib.request
import zipfile

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "filters")
HUB = "git" + "hub.com"
REPO = "NeverSinkDev/NeverSink-Filter-for-PoE2"
NAMES = ("SOFT", "REGULAR", "SEMI-STRICT", "STRICT", "VERY-STRICT", "UBER-STRICT", "UBER-PLUS-STRICT")


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "nekoro-poe2-helper"})
    with urllib.request.urlopen(request, timeout=60) as r:
        return r.read()


tag = json.loads(get(f"https://api.{HUB}/repos/{REPO}/releases/latest"))["tag_name"]
archive = zipfile.ZipFile(io.BytesIO(get(f"https://codeload.{HUB}/{REPO}/zip/refs/tags/{tag}")))
top = archive.namelist()[0].split("/")[0]
files = {f"{i}-{name.lower()}.filter": archive.read(f"{top}/NeverSink's filter 2 - {i}-{name}.filter")
         for i, name in enumerate(NAMES)}
files["LICENSE"] = archive.read(f"{top}/LICENSE")
files["version.txt"] = tag.encode()
os.makedirs(OUT, exist_ok=True)
for name, data in files.items():
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data)
print("NeverSink's filter", tag, "->", OUT, {n: len(d) for n, d in files.items()})
