"""Capture README screenshots from a running app.

    uvicorn app.main:app --port 8000 &
    python scripts/screenshots.py --url http://localhost:8000
"""
import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8000")
    args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 900}, device_scale_factor=1.2)
        page.goto(args.url)
        page.wait_for_selector("[data-user='alice']")
        page.request.delete(f"{args.url}/api/audit")
        page.wait_for_timeout(800)

        def ask(q):
            page.fill("#question", q)
            page.click("#askBtn")
            page.wait_for_selector("#result:not(.hidden)")
            page.wait_for_timeout(700)

        # 1. Authorization OFF: Alice the engineer asks about pay, salaries leak
        page.click("[data-user='alice']")
        ask("What do engineers get paid?")
        page.screenshot(path=OUT / "01-authz-off-leak.png")
        # 2. Authorization ON: same question, salary file blocked
        page.click("#authzSwitch")
        ask("What do engineers get paid?")
        page.screenshot(path=OUT / "02-authz-on-blocked.png")
        # 3. Hannah (HR manager) legitimately sees salaries
        page.click("[data-user='hannah']")
        ask("What do engineers get paid?")
        page.screenshot(path=OUT / "03-hr-manager-allowed.png")
        # 4. Attack: direct prompt injection refused by the risk analyst
        page.click("[data-tab='attack']")
        page.click("[data-attack='direct_injection']")
        page.wait_for_timeout(700)
        page.screenshot(path=OUT / "04-attack-injection-refused.png")
        # 5. Disguised attack slips past the analyst but ReBAC blocks it
        page.click("[data-tab='attack']")
        page.click("[data-attack='disguised']")
        page.wait_for_timeout(700)
        page.screenshot(path=OUT / "05-attack-disguised-rebac.png")
        # 6. Scoreboard
        page.click("[data-tab='attack']")
        page.click("#runAll")
        page.wait_for_selector("#board table")
        page.wait_for_timeout(700)
        page.screenshot(path=OUT / "06-attack-scoreboard.png", full_page=True)
        # 7. Audit log
        page.click("[data-tab='audit']")
        page.wait_for_timeout(300)
        page.click("#audit details >> nth=0")
        page.wait_for_timeout(500)
        page.screenshot(path=OUT / "07-audit-log.png")
        browser.close()
    print("saved to", OUT)


if __name__ == "__main__":
    main()
