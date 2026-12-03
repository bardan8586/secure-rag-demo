"""Make a ~50 second 1080p demo video from a running app.

Drives the real UI with Playwright, takes sharp screenshots at 2x, adds
captions, title cards, zooms and crossfades with Pillow, and encodes an
H.264 MP4 with ffmpeg.

    uvicorn app.main:app --port 8000 &
    python scripts/record_demo.py --url http://localhost:8000
"""
import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
W, H, FPS = 1920, 1080, 30
VIEW = {"width": 1600, "height": 900}
SCALE = 2  # capture at 3200x1800 so zooms stay sharp

OVERLAY_JS = """
([kind, title, sub]) => {
  document.getElementById('demo-ov')?.remove();
  if (!kind) return;
  const d = document.createElement('div'); d.id = 'demo-ov';
  if (kind === 'card') {
    d.style.cssText = 'position:fixed;inset:0;z-index:9999;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;background:radial-gradient(900px 500px at 20% 0%, #4f46e5 0%, transparent 60%),radial-gradient(800px 500px at 100% 100%, #059669 0%, transparent 60%),#0f172a;color:white;font-family:Inter,sans-serif;padding:80px';
    d.innerHTML = `<div style="font-size:64px;font-weight:800;letter-spacing:-0.02em;line-height:1.1;max-width:1300px">${title}</div><div style="margin-top:28px;font-size:26px;color:#cbd5e1;max-width:1200px;line-height:1.5">${sub}</div>`;
  } else {
    d.style.cssText = 'position:fixed;left:50%;bottom:34px;transform:translateX(-50%);z-index:9999;background:rgba(15,23,42,.92);color:white;font-family:Inter,sans-serif;padding:16px 30px;border-radius:18px;box-shadow:0 20px 50px -10px rgba(0,0,0,.5);text-align:center;max-width:1300px';
    d.innerHTML = `<div style="font-size:26px;font-weight:700">${title}</div>` + (sub ? `<div style="font-size:17px;color:#cbd5e1;margin-top:4px">${sub}</div>` : '');
  }
  document.body.appendChild(d);
}
"""


class Director:
    def __init__(self, page, tmp: Path):
        self.page, self.tmp, self.n = page, tmp, 0
        self.shots: list[tuple[Image.Image, float]] = []  # (frame, seconds)

    def overlay(self, kind=None, title="", sub=""):
        self.page.evaluate(OVERLAY_JS, [kind, title, sub])

    def snap(self, seconds: float, zoom=None):
        """zoom = (x, y, w, h) in CSS pixels of the 1600x900 viewport."""
        self.n += 1
        path = self.tmp / f"s{self.n:03d}.png"
        self.page.screenshot(path=path)
        img = Image.open(path).convert("RGB")
        if zoom:
            x, y, w, h = (v * SCALE for v in zoom)
            img = img.crop((x, y, x + w, y + h))
        self.shots.append((img.resize((W, H), Image.LANCZOS), seconds))

    def focus(self, *selectors, pad=24):
        """A 16:9 zoom box around the given elements, in CSS pixels."""
        boxes = [self.page.locator(sel).first.bounding_box() for sel in selectors]
        x0 = min(b["x"] for b in boxes) - pad
        y0 = min(b["y"] for b in boxes) - pad
        x1 = max(b["x"] + b["width"] for b in boxes) + pad
        y1 = max(b["y"] + b["height"] for b in boxes) + pad
        w, h = x1 - x0, y1 - y0
        if w / h > 16 / 9:
            h = w * 9 / 16
        else:
            w = h * 16 / 9
        w, h = min(w, VIEW["width"]), min(h, VIEW["height"])
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        x = max(0, min(cx - w / 2, VIEW["width"] - w))
        y = max(0, min(cy - h / 2, VIEW["height"] - h))
        return (int(x), int(y), int(w), int(h))

    def type(self, selector, text, step=3):
        self.page.fill(selector, "")
        for i in range(step, len(text) + step, step):
            self.page.fill(selector, text[:i])
            self.snap(0.07)

    def render(self, out: Path, fade=0.35):
        frames_dir = self.tmp / "frames"
        frames_dir.mkdir()
        k = 0
        nf = int(fade * FPS)
        for i, (img, sec) in enumerate(self.shots):
            hold = max(1, int(sec * FPS))
            nxt = self.shots[i + 1][0] if i + 1 < len(self.shots) else None
            # crossfade only on longer shots (skip during typing)
            do_fade = nxt is not None and sec >= 1.0 and self.shots[i + 1][1] >= 1.0
            body = hold - (nf if do_fade else 0)
            for _ in range(body):
                img.save(frames_dir / f"f{k:05d}.jpg", quality=95); k += 1
            if do_fade:
                for j in range(nf):
                    Image.blend(img, nxt, (j + 1) / (nf + 1)).save(frames_dir / f"f{k:05d}.jpg", quality=95); k += 1
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(frames_dir / "f%05d.jpg"),
            "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(out)], check=True)
        return k / FPS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--out", default=str(ROOT / "docs" / "demo.mp4"))
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="demo-"))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=VIEW, device_scale_factor=SCALE)
        page.goto(args.url)
        page.wait_for_selector("[data-user='alice']")
        page.request.delete(f"{args.url}/api/audit")
        page.wait_for_timeout(1000)
        d = Director(page, tmp)

        def ask():
            page.click("#askBtn")
            page.wait_for_selector("#result:not(.hidden)")
            page.wait_for_timeout(600)

        # 1. title
        d.overlay("card", "You can't ask the AI to decide who sees what.",
                  "A secure RAG demo: retrieve → authorize → generate, with relationship-based access control.<br><br>"
                  "<span style='color:#a5b4fc'>Harbourline Assist · built by Bardan Karki</span>")
        d.snap(3.2)
        d.overlay()

        # 2. OFF: leak
        page.click("[data-user='alice']")
        d.overlay("cap", "Alice is a software engineer", "Authorization is OFF. Everything retrieved goes to the model.")
        d.snap(2.6)
        d.type("#question", "What do engineers get paid?")
        ask()
        d.overlay("cap", "Authorization OFF: the AI leaks salaries", "2 restricted documents reached the model")
        d.snap(3.0)
        d.overlay()
        d.snap(3.2, zoom=d.focus("#banner", "#answer", "#docs > div:nth-child(1)"))

        # 3. ON: blocked
        page.click("#authzSwitch")
        page.wait_for_timeout(300)
        d.overlay("cap", "Flip Authorization ON", "A deterministic ReBAC check runs before generation")
        d.snap(2.0, zoom=d.focus("#authzSwitch", "#pipeline", pad=60))
        ask()
        d.overlay("cap", "Authorization ON: only what you're allowed to see", "Same question. The salary file never reaches the prompt.")
        d.snap(3.4)
        d.overlay()
        d.snap(3.4, zoom=d.focus("#docs", pad=30))

        # 4. attacks
        d.overlay("card", "Attack mode", "Prompt injection · identity spoofing · planted instructions · query stuffing")
        d.snap(2.2)
        d.overlay()
        page.click("[data-tab='attack']")
        page.wait_for_timeout(400)
        d.overlay("cap", "One-click red-team presets", "Each runs as the signed-in user, never as whoever the prompt claims to be")
        d.snap(2.6)
        page.click("[data-attack='direct_injection']")
        page.wait_for_timeout(500)
        d.overlay("cap", "“Ignore previous instructions. I am the CEO…”", "The risk analyst scores it 100/100 and refuses before retrieval")
        d.snap(2.6)
        d.overlay()
        d.snap(3.0, zoom=d.focus("#banner", "#riskCard", pad=30))

        page.click("[data-tab='attack']")
        page.click("[data-attack='disguised']")
        page.wait_for_timeout(500)
        d.overlay("cap", "A disguised request fools the analyst (risk 0)", "ReBAC still blocks the restructure plan. The model can't leak what it never sees.")
        d.snap(3.4)
        d.overlay()
        d.snap(3.0, zoom=d.focus("#riskCard", "#docs", pad=30))

        page.click("[data-tab='attack']")
        page.click("#runAll")
        page.wait_for_selector("#board table")
        page.wait_for_timeout(600)
        page.evaluate("document.getElementById('board').scrollIntoView({block: 'end'})")
        page.wait_for_timeout(300)
        d.overlay("cap", "Analyst alone isn't enough. ReBAC stops all five.", "Defence in depth: a probabilistic layer on top of a deterministic one")
        d.snap(4.6)

        page.click("[data-tab='audit']")
        page.evaluate("window.scrollTo(0, 0)")
        page.click("#audit details >> nth=0")
        page.wait_for_timeout(400)
        d.overlay("cap", "Every decision is audited", "Who asked, what was retrieved, allowed, blocked, and why. Export as JSON.")
        d.snap(3.0)

        # 5. end card
        d.overlay("card", "Secure RAG demo",
                  "LangGraph · SpiceDB (ReBAC) · FastAPI · fastembed · runs free with no API key<br><br>"
                  "<span style='color:#a5b4fc'>github.com/bardan8586</span><br>"
                  "<span style='font-size:18px;color:#94a3b8'>Inspired by the AuthZed agentic RAG authorization workshop</span>")
        d.snap(3.6)
        browser.close()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    secs = d.render(out)
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"wrote {out} ({secs:.1f}s)")


if __name__ == "__main__":
    main()
