"""
Screenshots of the farmer app for farmer_app_overview.html.
Needs the app running on :8010 (farmer_app/README.md). Uses the installed Chrome via Playwright.
Run: py docs/farmer_app_page/take_shots.py
"""
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://localhost:8010"
OUT = Path(__file__).parent / "shots"
OUT.mkdir(exist_ok=True)


def settle(page, ms=1800):
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def answer(page, value):
    page.click(f'#qbox .q-opt[data-v="{value}"]')
    settle(page)


def skip(page):
    page.click('#qbox [data-act="skip"]')
    settle(page, 600)


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome")

    # ── desktop ──
    page = browser.new_page(viewport={"width": 1400, "height": 860}, device_scale_factor=1.5)
    page.goto(URL)
    settle(page, 2500)
    page.screenshot(path=OUT / "01_start.png")

    page.fill("#search", "Cuttack, Odisha")
    page.press("#search", "Enter")
    page.wait_for_selector(".v-card")
    settle(page, 2500)
    page.screenshot(path=OUT / "02_district.png")

    skip(page)                      # harvest window: keep all durations
    answer(page, "rainfed")
    answer(page, "lowland")
    page.screenshot(path=OUT / "03_answers.png")

    answer(page, "transplanted")
    answer(page, "on_time")
    page.screenshot(path=OUT / "04_summary.png")

    page.click(".v-card")
    page.wait_for_selector("#drawer")
    settle(page)
    page.screenshot(path=OUT / "05_detail.png")

    page.click("#d-close")
    page.click("#lang-btn")
    settle(page)
    page.screenshot(path=OUT / "06_hindi.png")

    # ── phone ──
    phone = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                             is_mobile=True, has_touch=True)
    phone.goto(URL)
    settle(phone, 2500)
    phone.fill("#search", "Cuttack, Odisha")
    phone.press("#search", "Enter")
    phone.wait_for_selector(".v-card")
    settle(phone, 2500)
    phone.screenshot(path=OUT / "07_phone.png")

    browser.close()
print("saved:", sorted(p.name for p in OUT.glob("*.png")))
