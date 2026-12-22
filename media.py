# One-off cleanup, then puts the real media.py back
import glob, os, shutil, subprocess
BAD = {"fortnite", "marvel", "recroom", "sketchfab", "media"}
keep = []
for row in open("sources.tsv", encoding="utf-8"):
    name, source = row.split("\t")[:2]
    if source in BAD:
        for path in glob.glob("images/**/" + glob.escape(name), recursive=True):
            os.remove(path)
    else:
        keep.append(row)
open("sources.tsv", "w", encoding="utf-8").writelines(keep)
shutil.rmtree("media", ignore_errors=True)
shutil.rmtree("frames", ignore_errors=True)
for sheet in glob.glob("sheet_*.jpg"):
    os.remove(sheet)
good = "0b7e8d74c1e7b58532d68aace005ee76805fb755"
subprocess.run(["git", "fetch", "--depth=1", "origin", good], check=True)
subprocess.run(["git", "checkout", good, "--", "media.py"], check=True)
