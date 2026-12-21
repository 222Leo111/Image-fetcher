import glob, os, subprocess, sys, traceback

os.makedirs("renders", exist_ok=True)
for f in glob.glob("renders/*"):
    os.remove(f)
log = []

JS = """({ex,ez,tx,tz,eh,th})=>{
 px=ex;pz=ez;const G=typeof gh==='function'?gh:()=>0;py=G(ex,ez)+eh-1.7;
 const dx=tx-ex,dz=tz-ez;
 yaw=Math.atan2(-dx,-dz);
 pit=Math.atan2(G(tx,tz)+th-(py+1.7),Math.hypot(dx,dz));
 ov.style.display='none';}"""


def run():
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "playwright"], check=True)
    subprocess.run([sys.executable, "-m", "playwright", "install", "--with-deps", "chromium"], check=True)
    from playwright.sync_api import sync_playwright

    views = []
    for line in open("render.txt"):
        p = line.split()
        if not p or p[0].startswith("#"):
            continue
        n = [float(x) for x in p[1:]]
        views.append((p[0], n[0], n[1], n[2], n[3], n[4] if len(n) > 4 else 1.7, n[5] if len(n) > 5 else 4.0))

    with sync_playwright() as pw:
        b = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                                     "--ignore-gpu-blocklist", "--enable-webgl"])
        for html in sorted(glob.glob("render/*.html")):
            tag = os.path.splitext(os.path.basename(html))[0]
            pg = b.new_page(viewport={"width": 1280, "height": 720})
            pg.on("console", lambda m, t=tag: log.append(f"[{t}] {m.type}: {m.text}"))
            pg.on("pageerror", lambda e, t=tag: log.append(f"[{t}] PAGEERROR: {e}"))
            pg.goto("file://" + os.path.abspath(html), wait_until="load")
            pg.wait_for_function("typeof step === 'function' || typeof gh === 'function'", timeout=90000)
            pg.evaluate("()=>{for(const i of ['zone','mb','map','touch']){const e=document.getElementById(i);if(e)e.style.display='none'}}")
            for name, ex, ez, tx, tz, eh, th in views:
                if name == 'map':
                    pg.evaluate("()=>{ov.style.display='none';openMap()}")
                    pg.wait_for_timeout(1500)
                    pg.screenshot(path=f"renders/{tag}_map.jpg", type="jpeg", quality=78)
                    pg.evaluate("()=>closeMap()")
                    continue
                pg.evaluate(JS, dict(ex=ex, ez=ez, tx=tx, tz=tz, eh=eh, th=th))
                pg.wait_for_timeout(2500)
                pg.screenshot(path=f"renders/{tag}_{name}.jpg", type="jpeg", quality=78)
                log.append(f"[{tag}] rendered {name}")
            pg.close()
        b.close()


try:
    run()
except Exception:
    log.append(traceback.format_exc())
with open("renders/console.txt", "w") as f:
    f.write("\n".join(log))
