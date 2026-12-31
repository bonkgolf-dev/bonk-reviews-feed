"""Mirror the BONK lifestyle photo folder on Google Drive into img/ for the web.

Lists the link-shared Drive folder, downloads photos that are new, resizes them
for the web, removes ones that were taken out of the folder, and writes
photos.json plus a contact sheet (contact.jpg) so the set is easy to review.
Images are served through jsDelivr's CDN from this repo.
"""
import io
import json
import os
import re
import sys
import time
import urllib.request
from html import unescape

from PIL import Image, ImageDraw, ImageOps

FOLDER = "1vPl7JmRpoBE2lrkF9G1OgoqWzSnZdHpn"
CDN = "https://cdn.jsdelivr.net/gh/bonkgolf-dev/bonk-reviews-feed@main/img/"
MAX_NEW_PER_RUN = 80
LONG_SIDE = 1600
UA = {"User-Agent": "Mozilla/5.0 (bonk-reviews-feed)"}


def get(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), r.headers.get("Content-Type", "")


def list_folder():
    """Returns [(file_id, name)] for images in the folder."""
    key = os.environ.get("DRIVE_API_KEY")
    if key:                                   # official API, if a key is set up
        out, token = [], ""
        while True:
            url = ("https://www.googleapis.com/drive/v3/files?pageSize=1000&fields=nextPageToken,"
                   "files(id,name,mimeType)&q=%27" + FOLDER + "%27+in+parents+and+trashed%3Dfalse"
                   + "&key=" + key + ("&pageToken=" + token if token else ""))
            data = json.loads(get(url)[0])
            out += [(f["id"], f["name"]) for f in data.get("files", [])
                    if f.get("mimeType", "").startswith("image/")]
            token = data.get("nextPageToken")
            if not token:
                return out
    html = get("https://drive.google.com/embeddedfolderview?id=" + FOLDER)[0].decode("utf-8", "replace")
    ids = re.findall(r'id="entry-([A-Za-z0-9_-]{20,})"', html)
    names = [unescape(n) for n in re.findall(r'class="flip-entry-title">([^<]*)<', html)]
    pairs = list(zip(ids, names)) if len(ids) == len(names) else [(i, i) for i in ids]
    return [(i, n) for i, n in pairs if re.search(r"\.(jpe?g|png|webp|heic)$", n, re.I) or n == i]


def download(file_id):
    for url in (f"https://drive.google.com/thumbnail?id={file_id}&sz=w{LONG_SIDE}",
                f"https://lh3.googleusercontent.com/d/{file_id}=w{LONG_SIDE}",
                f"https://drive.google.com/uc?export=download&id={file_id}"):
        try:
            data, ctype = get(url)
            if ctype.startswith("image/"):
                return data
        except Exception as e:                # try the next way in
            print("  ", url.split("?")[0], e)
    return None


def main():
    os.makedirs("img", exist_ok=True)
    try:
        entries = list_folder()
    except Exception as e:
        sys.exit(f"Couldn't list the Drive folder ({e}); keeping the current photos.")
    if not entries:
        sys.exit("The Drive folder listing came back empty; keeping the current photos.")
    print(f"{len(entries)} photos in the Drive folder")

    meta = {}
    if os.path.exists("photos.json"):
        meta = {p["id"]: p for p in json.load(open("photos.json"))["photos"]}

    keep, new = set(), 0
    for file_id, name in entries:
        keep.add(file_id)
        path = f"img/{file_id}.jpg"
        if os.path.exists(path) and file_id in meta:
            meta[file_id]["name"] = name
            continue
        if new >= MAX_NEW_PER_RUN:
            continue                          # the next run picks up the rest
        data = download(file_id)
        if not data:
            print("  skipped (couldn't download)", name)
            continue
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        im.thumbnail((LONG_SIDE, LONG_SIDE), Image.LANCZOS)
        im.save(path, "JPEG", quality=82, optimize=True, progressive=True)
        meta[file_id] = {"id": file_id, "name": name, "w": im.width, "h": im.height,
                         "url": CDN + file_id + ".jpg"}
        new += 1
        time.sleep(0.3)

    # Photos taken out of the Drive folder come off the site too.
    for file_id in list(meta):
        if file_id not in keep:
            meta.pop(file_id)
            if os.path.exists(f"img/{file_id}.jpg"):
                os.remove(f"img/{file_id}.jpg")

    photos = sorted(meta.values(), key=lambda p: p["name"])
    json.dump({"photos": photos}, open("photos.json", "w"), indent=1)
    print(f"{new} new, {len(photos)} total")
    contact_sheet(photos)


def contact_sheet(photos, cell=220, cols=10):
    rows = (len(photos) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * (cell + 18)), (20, 24, 30))
    d = ImageDraw.Draw(sheet)
    for i, p in enumerate(photos):
        im = Image.open(f"img/{p['id']}.jpg")
        im = ImageOps.fit(im, (cell - 6, cell - 6))
        x, y = (i % cols) * cell, (i // cols) * (cell + 18)
        sheet.paste(im, (x + 3, y + 3))
        d.text((x + 4, y + cell), p["name"][:30], fill=(200, 200, 200))
    sheet.save("contact.jpg", "JPEG", quality=70)


if __name__ == "__main__":
    main()
