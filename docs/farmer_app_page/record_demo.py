"""
Records a ~25 s silent demo of the farmer app -> farmer_app_demo.mp4.
Needs the app on :8010 and ffmpeg on PATH.  Run: py docs/farmer_app_page/record_demo.py
"""
import base64
import shutil
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://localhost:8010"
HERE = Path(__file__).parent
TMP = HERE / "_video"
W, H = 1400, 860

# a visible cursor: headless recordings have none
CURSOR = """
window.addEventListener('DOMContentLoaded', () => {
  const c = document.createElement('div');
  c.style.cssText = 'position:fixed;left:0;top:0;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;' +
    'background:rgba(31,58,95,.35);border:2px solid #1f3a5f;z-index:2147483647;pointer-events:none;' +
    'transition:transform .12s;';
  document.body.appendChild(c);
  document.addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
  document.addEventListener('mousedown', () => { c.style.transform = 'scale(.7)'; }, true);
  document.addEventListener('mouseup', () => { c.style.transform = 'scale(1)'; }, true);
});
"""


def go_click(page, selector, pause=500):
    box = page.locator(selector).first.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=18)
    page.wait_for_timeout(250)
    page.mouse.down(); page.mouse.up()
    page.wait_for_timeout(pause)


if TMP.exists():
    shutil.rmtree(TMP)
TMP.mkdir()
frames = []          # (jpeg bytes, timestamp in s), from Chrome's screencast

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome")
    ctx = browser.new_context(viewport={"width": W, "height": H})
    ctx.add_init_script(CURSOR)
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)

    def on_frame(p):
        frames.append((base64.b64decode(p["data"]), p["metadata"]["timestamp"]))
        cdp.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})

    cdp.on("Page.screencastFrame", on_frame)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 90, "maxWidth": W, "maxHeight": H})
    page.goto(URL)
    page.wait_for_load_state("networkidle")
    page.mouse.move(700, 450)
    page.wait_for_timeout(1500)                       # the India map

    go_click(page, "#search", 200)                    # pick a district
    page.keyboard.type("Cuttack, Odisha", delay=70)
    page.keyboard.press("Enter")
    page.wait_for_selector(".v-card")
    page.wait_for_timeout(2600)                       # map flies in, ranked list appears

    go_click(page, '#qbox [data-act="skip"]', 700)    # Q1 harvest window: skip
    go_click(page, '#qbox .q-opt[data-v="rainfed"]', 1400)
    go_click(page, '#qbox .q-opt[data-v="lowland"]', 2000)   # warnings appear in the list
    go_click(page, '#qbox .q-opt[data-v="transplanted"]', 900)
    go_click(page, '#qbox .q-opt[data-v="on_time"]', 1600)   # "Your field" summary

    go_click(page, ".v-card", 1800)                   # variety detail
    page.mouse.move(1650 * W / 2000, 600, steps=10)
    page.mouse.wheel(0, 380)
    page.wait_for_timeout(2000)
    go_click(page, "#d-close", 800)

    go_click(page, "#lang-btn", 2600)                 # Hindi
    go_click(page, "#lang-btn", 1200)                 # back to English
    cdp.send("Page.stopScreencast")
    ctx.close()
    browser.close()

# Chrome sends a frame only when the page changes, so each frame is held until the next one.
frames = [f for f in frames if len(f[0]) > 20000] or frames      # skip the blank start-up frames
lines = []
for i, (jpg, ts) in enumerate(frames):
    (TMP / f"f{i:05d}.jpg").write_bytes(jpg)
    dur = (frames[i + 1][1] - ts) if i + 1 < len(frames) else 1.0
    lines += [f"file 'f{i:05d}.jpg'", f"duration {max(dur, 0.001):.4f}"]
lines.append(f"file 'f{len(frames) - 1:05d}.jpg'")
(TMP / "list.txt").write_text("\n".join(lines), encoding="utf8")

out = HERE / "farmer_app_demo.mp4"
# constant 30 fps H.264, no audio track, plays everywhere
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(TMP / "list.txt"),
                "-an", "-vf", "fps=30,scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "slow",
                "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)], check=True)
shutil.rmtree(TMP)
print("wrote", out, "from", len(frames), "frames")
