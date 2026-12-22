"""Videos and files. Lines in urls.txt: 'video: term', 'file: term', 'games: term' or a direct link.
Only titles containing every search word are saved, at most MAX_RESULTS per line."""
import hashlib, json, mimetypes, os, re, shutil, subprocess, urllib.parse, urllib.request

MAX_BYTES = 25_000_000
MAX_RESULTS = 3
UA = {"User-Agent": "image-fetcher/1.0 (GitHub Action)"}
VIDEO = (".mp4", ".webm", ".ogv", ".mov")
AUDIO = (".mp3", ".ogg", ".oga", ".wav", ".flac")
FILES = AUDIO + (".pdf", ".zip", ".glb", ".gltf", ".obj", ".fbx", ".stl", ".txt", ".json", ".csv")
WIKIS = {"fortnite": ["fortnite"], "marvel": ["marvelcinematicuniverse"], "recroom": ["rec-room"],
         "games": ["fortnite", "marvelcinematicuniverse", "rec-room"]}


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60)


def getjson(base, **kw):
    with get(base + "?" + urllib.parse.urlencode(kw, doseq=True)) as r:
        return json.load(r)


def lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.startswith("#")]


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def matches(term, title):
    joined = " ".join(words(title))
    return all(w in joined for w in words(term))


def commons(term, kind):
    d = getjson("https://commons.wikimedia.org/w/api.php", action="query", generator="search",
                gsrnamespace=6, gsrsearch=f"{term} filetype:{kind}", gsrlimit=20,
                prop="imageinfo", iiprop="url", format="json")
    for p in d.get("query", {}).get("pages", {}).values():
        if matches(term, p.get("title", "")):
            yield p["imageinfo"][0]["url"]


def archive(term, media, exts):
    # Internet Archive: title must match, and the item must state a licence
    title = " AND ".join(words(term))
    d = getjson("https://archive.org/advancedsearch.php",
                q=f"title:({title}) AND mediatype:{media} AND licenseurl:*",
                **{"fl[]": "identifier"}, rows=MAX_RESULTS, output="json")
    for doc in d["response"]["docs"]:
        i = doc["identifier"]
        for f in getjson(f"https://archive.org/metadata/{i}").get("files", []):
            if f["name"].lower().endswith(exts) and 0 < int(f.get("size", 0)) <= MAX_BYTES:
                yield f"https://archive.org/download/{i}/{urllib.parse.quote(f['name'])}"
                break


def wiki(name, term):
    # Game wiki video and audio. Copyrighted: REFERENCE ONLY. YouTube embeds are skipped.
    d = getjson(f"https://{name}.fandom.com/api.php", action="query", generator="search",
                gsrnamespace=6, gsrsearch=term, gsrlimit=50, prop="imageinfo",
                iiprop="url", format="json")
    for p in d.get("query", {}).get("pages", {}).values():
        url = (p.get("imageinfo") or [{}])[0].get("url", "")
        title = p.get("title", "")
        if url and os.path.splitext(title)[1].lower() in VIDEO + AUDIO and matches(term, title):
            yield url


def frames(path, name):
    # 9 stills in one picture, so the video can be looked at
    if not shutil.which("ffmpeg"):
        subprocess.run("sudo apt-get update && sudo apt-get install -y ffmpeg", shell=True, check=True)
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                "format=duration", "-of", "csv=p=0", path], text=True).strip())
    os.makedirs("frames", exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-vf",
                    f"fps=9/{dur},scale=320:-2,tile=3x3", "-frames:v", "1",
                    f"frames/{name}.jpg"], check=True)


def save(url):
    key = hashlib.md5(url.encode()).hexdigest()[:6]
    os.makedirs("media", exist_ok=True)
    if any(key in r for r in lines("rejected.txt")) or any(f.startswith(key) for f in os.listdir("media")):
        return
    # wiki links end in /revision/latest, so the file name is the part before it
    path = urllib.parse.urlparse(url).path.split("/revision/")[0]
    base = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(urllib.parse.unquote(path)))[-60:]
    with get(url) as r:
        if not base.lower().endswith(VIDEO + FILES):
            base += mimetypes.guess_extension(r.headers.get_content_type()) or ""
        if not base.lower().endswith(VIDEO + FILES):
            return
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        print("skip (too big):", url)
        return
    name = f"{key}_{base}"
    with open(f"media/{name}", "wb") as f:
        f.write(data)
    with open("sources.tsv", "a", encoding="utf-8") as f:
        f.write(f"{name}\tmedia\t{url}\n")
    print("saved", name)
    if name.lower().endswith(VIDEO):
        frames(f"media/{name}", name)


def urls_for(line):
    g = re.match(r"^(games|fortnite|marvel|recroom):\s*(.+)$", line, re.I)
    m = re.match(r"^(video|file):(?!//)\s*(.+)$", line, re.I)
    if g:
        term = g.group(2)
        sources = [lambda n=n: wiki(n, term) for n in WIKIS[g.group(1).lower()]]
    elif m and m.group(1).lower() == "video":
        term = m.group(2)
        sources = [lambda: commons(term, "video"), lambda: archive(term, "movies", VIDEO)]
    elif m:
        term = m.group(2)
        sources = [lambda: commons(term, "audio"), lambda: archive(term, "audio", (".mp3", ".ogg"))]
    else:
        ext = urllib.parse.urlparse(line).path.lower()
        return [line] if "://" in line and ext.endswith(VIDEO + FILES) else []
    found = []
    for s in sources:
        try:
            found += list(s())
        except Exception as e:
            print("source failed:", e)
    return found[:MAX_RESULTS]


for line in lines("urls.txt") + os.environ.get("SEARCHES", "").split(";"):
    for url in urls_for(line.strip()):
        try:
            save(url)
        except Exception as e:
            print("failed:", url, e)
