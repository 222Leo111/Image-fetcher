import glob
import hashlib
import json
import os
import re
import urllib.parse
import urllib.request

from PIL import Image, ImageDraw

OUT = "images"
MAX_BYTES = 8_000_000
MAX_SIDE = 1600
PER_SOURCE = 6
UA = {"User-Agent": "image-fetcher/1.0 (GitHub Action)"}
EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}
KEYS = {k: os.environ.get(k, "").strip() for k in ("PEXELS_KEY", "PIXABAY_KEY", "UNSPLASH_KEY", "RAWG_KEY")}

os.makedirs(OUT, exist_ok=True)

if os.path.exists("render.txt"):
    import subprocess, sys
    subprocess.run([sys.executable, "render.py"], check=False)
    if os.path.exists("RENDER_ONLY"):
        raise SystemExit(0)


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.startswith("#")]


def get(url, headers=None):
    h = dict(UA)
    h.update(headers or {})
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30)


def getjson(url, headers=None):
    with get(url, headers) as r:
        return json.load(r)


def qs(**kw):
    return urllib.parse.urlencode(kw)


# ---------- keyless sources ----------

def commons(t):
    d = getjson("https://commons.wikimedia.org/w/api.php?" + qs(
        action="query", generator="search", gsrnamespace=6, gsrsearch=t + " filetype:bitmap",
        gsrlimit=PER_SOURCE, prop="imageinfo", iiprop="url|mime", iiurlwidth=800, format="json"))
    for p in d.get("query", {}).get("pages", {}).values():
        i = p["imageinfo"][0]
        yield i.get("thumburl") or i["url"]


def wikipedia(t):
    d = getjson("https://en.wikipedia.org/w/api.php?" + qs(
        action="query", generator="search", gsrsearch=t, gsrlimit=PER_SOURCE,
        prop="pageimages", piprop="thumbnail", pithumbsize=800, format="json"))
    for p in d.get("query", {}).get("pages", {}).values():
        if "thumbnail" in p:
            yield p["thumbnail"]["source"]


def openverse(t):
    d = getjson("https://api.openverse.org/v1/images/?" + qs(q=t, page_size=PER_SOURCE))
    for r in d.get("results", []):
        yield r.get("thumbnail") or r["url"]


def nasa(t):
    d = getjson("https://images-api.nasa.gov/search?" + qs(q=t, media_type="image"))
    for it in d["collection"]["items"][:PER_SOURCE]:
        for l in it.get("links", []):
            if l.get("render") == "image":
                yield l["href"]
                break


def loc(t):
    d = getjson("https://www.loc.gov/photos/?" + qs(q=t, fo="json", c=PER_SOURCE))
    for r in d.get("results", []):
        imgs = r.get("image_url") or []
        if imgs:
            u = imgs[-1]
            yield "https:" + u if u.startswith("//") else u


def met(t):
    base = "https://collectionapi.metmuseum.org/public/collection/v1/"
    d = getjson(base + "search?" + qs(q=t, hasImages="true"))
    for oid in (d.get("objectIDs") or [])[:PER_SOURCE * 2]:
        o = getjson(base + f"objects/{oid}")
        if o.get("isPublicDomain") and o.get("primaryImageSmall"):
            yield o["primaryImageSmall"]


def artic(t):
    d = getjson("https://api.artic.edu/api/v1/artworks/search?" + qs(
        q=t, limit=PER_SOURCE, fields="image_id,is_public_domain"))
    for a in d.get("data", []):
        if a.get("image_id") and a.get("is_public_domain"):
            yield f"https://www.artic.edu/iiif/2/{a['image_id']}/full/843,/0/default.jpg"


def cleveland(t):
    d = getjson("https://openaccess-api.clevelandart.org/api/artworks/?" + qs(
        q=t, has_image=1, limit=PER_SOURCE))
    for a in d.get("data", []):
        u = ((a.get("images") or {}).get("web") or {}).get("url")
        if u and a.get("share_license_status") == "CC0":
            yield u


# ---------- game sources (no key) ----------

def polyhaven(t):
    # CC0 textures, HDRIs and 3D models
    words = t.lower().split()
    scored = []
    for aid, a in getjson("https://api.polyhaven.com/assets").items():
        hay = " ".join([aid.replace("_", " "), a.get("name", "")]
                       + a.get("tags", []) + a.get("categories", [])).lower()
        score = sum(w in hay for w in words)
        if score:
            scored.append((score, aid, a))
    scored.sort(key=lambda x: -x[0])
    for _, aid, a in scored[:PER_SOURCE]:
        yield a.get("thumbnail_url") or f"https://cdn.polyhaven.com/asset_img/thumbs/{aid}.png?height=512"


def ambientcg(t):
    # CC0 PBR materials
    d = getjson("https://ambientcg.com/api/v2/full_json?" + qs(
        q=t, limit=PER_SOURCE, include="previewData"))
    prefs = ("1024-JPG", "512-JPG", "512-PNG", "256-JPG", "256-PNG")
    for a in d.get("foundAssets", []):
        prev = a.get("previewImage") or {}
        url = next((v for p in prefs for k, v in prev.items() if k.startswith(p)), None)
        url = url or next(iter(prev.values()), None)
        if url:
            yield url


def opengameart(t):
    # Best effort: OpenGameArt has no API, so this reads the search page.
    with get("https://opengameart.org/art-search?" + qs(keys=t)) as r:
        html = r.read().decode("utf-8", "ignore")
    seen = []
    for u in re.findall(r'src="(https://opengameart\.org/sites/default/files/[^"?]+\.(?:png|jpe?g|gif))', html):
        if "pictures" not in u and u not in seen:
            seen.append(u)
    yield from seen[:PER_SOURCE]


def sketchfab(t):
    # 3D model previews; licences vary, check sources.tsv and the model page
    d = getjson("https://api.sketchfab.com/v3/search?" + qs(type="models", q=t, count=PER_SOURCE))
    for m in d.get("results", []):
        imgs = (m.get("thumbnails") or {}).get("images") or []
        imgs = [i for i in imgs if i.get("width", 0) <= 1024] or imgs
        if imgs:
            yield max(imgs, key=lambda i: i.get("width", 0))["url"]


def steam(t):
    # Game screenshots for REFERENCE ONLY (copyrighted, never ship them)
    d = getjson("https://store.steampowered.com/api/storesearch/?" + qs(term=t, l="english", cc="us"))
    for item in d.get("items", [])[:3]:
        info = getjson("https://store.steampowered.com/api/appdetails?" + qs(appids=item["id"]))
        data = (info.get(str(item["id"])) or {}).get("data") or {}
        for s in (data.get("screenshots") or [])[:2]:
            yield s["path_full"].split("?")[0]


# ---------- optional sources (only used if the repo secret is set) ----------

def pexels(t):
    if not KEYS["PEXELS_KEY"]:
        return
    d = getjson("https://api.pexels.com/v1/search?" + qs(query=t, per_page=PER_SOURCE),
                {"Authorization": KEYS["PEXELS_KEY"]})
    for p in d.get("photos", []):
        yield p["src"]["large"]


def pixabay(t):
    if not KEYS["PIXABAY_KEY"]:
        return
    d = getjson("https://pixabay.com/api/?" + qs(
        key=KEYS["PIXABAY_KEY"], q=t, image_type="photo", per_page=PER_SOURCE))
    for h in d.get("hits", []):
        yield h["webformatURL"]


def unsplash(t):
    if not KEYS["UNSPLASH_KEY"]:
        return
    d = getjson("https://api.unsplash.com/search/photos?" + qs(query=t, per_page=PER_SOURCE),
                {"Authorization": "Client-ID " + KEYS["UNSPLASH_KEY"]})
    for r in d.get("results", []):
        yield r["urls"]["regular"]


def fandom(wiki, t, limit=10):
    # Fan wiki file search (MediaWiki API). Game/film screenshots: REFERENCE ONLY.
    d = getjson(f"https://{wiki}.fandom.com/api.php?" + qs(
        action="query", generator="search", gsrsearch=t, gsrnamespace=6, gsrlimit=limit,
        prop="imageinfo", iiprop="url|mime", iiurlwidth=1024, format="json"))
    for p in d.get("query", {}).get("pages", {}).values():
        info = (p.get("imageinfo") or [{}])[0]
        if info.get("mime", "").startswith("image/"):
            yield info.get("thumburl") or info["url"]


def fortnite(t):
    yield from fandom("fortnite", t)


def marvel(t):
    yield from fandom("marvelcinematicuniverse", t, 6)


def recroom(t):
    # Rec Room the VIDEO GAME: searches only the game's own fan wiki (rec-room.fandom.com),
    # so it can never return a college or community rec center.
    yield from fandom("rec-room", t, 15)


def fandom_page(wiki, title, limit=30):
    # Every image used on a wiki page (map pages, location pages). REFERENCE ONLY.
    d = getjson(f"https://{wiki}.fandom.com/api.php?" + qs(action="parse", page=title, prop="images", format="json"))
    skip = re.compile(r"icon|emote|spray|wrap|outfit|pickaxe|banner|logo|loading|glider|contrail|back_bling|toy|music", re.I)
    names = [n for n in d.get("parse", {}).get("images", []) if re.search(r"\.(png|jpe?g|webp)$", n, re.I) and not skip.search(n)]
    names.sort(key=lambda n: 0 if re.search("map", n, re.I) else 1)
    names = names[:limit]
    for i in range(0, len(names), 25):
        d2 = getjson(f"https://{wiki}.fandom.com/api.php?" + qs(
            action="query", titles="|".join("File:" + n for n in names[i:i + 25]),
            prop="imageinfo", iiprop="url|mime", iiurlwidth=1024, format="json"))
        for p in d2.get("query", {}).get("pages", {}).values():
            info = (p.get("imageinfo") or [{}])[0]
            if info.get("mime", "").startswith("image/"):
                yield info.get("thumburl") or info["url"]


def fnpage(t):
    yield from fandom_page("fortnite", t, 30)


def rawg(t):
    # Game screenshots for REFERENCE ONLY (needs the RAWG_KEY secret)
    if not KEYS["RAWG_KEY"]:
        return
    d = getjson("https://api.rawg.io/api/games?" + qs(key=KEYS["RAWG_KEY"], search=t, page_size=3))
    for g in d.get("results", []):
        shots = [x["image"] for x in (g.get("short_screenshots") or [])[1:3]]
        for u in [g.get("background_image")] + shots:
            if u:
                yield u


SOURCES = {f.__name__: f for f in (
    commons, wikipedia, openverse, nasa, loc, met, artic, cleveland,
    polyhaven, ambientcg, opengameart, sketchfab, steam, fortnite, marvel, recroom,
    pexels, pixabay, unsplash, rawg)}

# Copyrighted screenshots: only searched when asked for by name or via "games:"
REF_ONLY = {"steam", "rawg", "fortnite", "marvel", "recroom"}
GAMES = {"polyhaven", "ambientcg", "opengameart", "sketchfab", "steam", "rawg", "fortnite"}

# ---------- saving ----------

KEY_RE = re.compile(r"-([0-9a-f]{6})_")
rejected_keys = set()
for r in read_lines("rejected.txt"):
    m = KEY_RE.search(r)
    if m:
        rejected_keys.add(m.group(1))


def save(url, tag):
    key = hashlib.md5(url.encode()).hexdigest()[:6]
    if key in rejected_keys or any(f"-{key}_" in f for f in os.listdir(OUT)):
        return
    with get(url) as r:
        ctype = r.headers.get("Content-Type", "").split(";")[0].strip()
        if ctype not in EXT:
            print("skip (not an image):", url)
            return
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        print("skip (too big):", url)
        return
    base = os.path.basename(urllib.parse.urlparse(url).path) or "image"
    base = re.sub(r"[^A-Za-z0-9._-]", "_", urllib.parse.unquote(base))[-40:]
    if not base.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        base += EXT[ctype]
    name = f"{tag}-{key}_{base}"
    path = os.path.join(OUT, name)
    with open(path, "wb") as f:
        f.write(data)
    try:
        if ctype != "image/gif":
            im = Image.open(path)
            if max(im.size) > MAX_SIDE:
                fmt = im.format
                im.thumbnail((MAX_SIDE, MAX_SIDE))
                im.save(path, format=fmt)
    except Exception:
        pass
    with open("sources.tsv", "a", encoding="utf-8") as f:
        f.write(f"{name}\t{tag}\t{url}\n")
    print("saved", name)


def run_search(term, only=None):
    for name, fn in SOURCES.items():
        if (only and name not in only) or (not only and name in REF_ONLY):
            continue
        try:
            for u in fn(term):
                try:
                    save(u, name)
                except Exception as e:
                    print("failed:", u, e)
        except Exception as e:
            print("source failed:", name, e)


# ---------- main ----------

extra = []
for s in os.environ.get("SEARCHES", "").split(";"):
    s = s.strip()
    if s:
        # keep a source prefix like "steam: term"; plain keywords search everything
        extra.append(s if re.match(r"^\w+:", s) else "search: " + s)

for line in read_lines("urls.txt") + extra:
    m = re.match(r"^(\w+):\s*(.+)$", line)
    prefix = m.group(1).lower() if m else ""
    if m and prefix == "search":
        run_search(m.group(2))
    elif m and prefix == "games":
        run_search(m.group(2), only=GAMES)
    elif m and prefix in SOURCES:
        run_search(m.group(2), only={prefix})
    else:
        try:
            save(line, "url")
        except Exception as e:
            print("failed:", line, e)

for f in os.listdir(OUT):
    m = KEY_RE.search(f)
    if m and m.group(1) in rejected_keys:
        os.remove(os.path.join(OUT, f))
        print("deleted", f)

# Contact sheets: 12 images per sheet so many can be viewed at once
for old in glob.glob("sheet_*.jpg"):
    os.remove(old)
files = sorted(os.listdir(OUT))
cols, cell = 4, 300
for n in range(0, len(files), 12):
    chunk = files[n:n + 12]
    rows = (len(chunk) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * (cell + 20)), "white")
    draw = ImageDraw.Draw(sheet)
    for i, f in enumerate(chunk):
        x, y = (i % cols) * cell, (i // cols) * (cell + 20)
        try:
            im = Image.open(os.path.join(OUT, f)).convert("RGB")
            im.thumbnail((cell - 10, cell - 10))
            sheet.paste(im, (x + 5, y + 5))
        except Exception:
            pass
        draw.text((x + 5, y + cell), f[:42], fill="black")
    sheet.save(f"sheet_{n // 12 + 1}.jpg", quality=80)
