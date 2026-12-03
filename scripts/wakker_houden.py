"""Houd de live app wakker: open hem in een echte browser en maak hem wakker als hij slaapt.

Streamlit Community Cloud zet een app in slaap als er een tijd geen bezoekers zijn. Een
gewone ping (curl) telt niet als bezoek; een browser die de app opent wel. Dit script draait
elke paar uur via GitHub Actions (.github/workflows/wakker-houden.yml), tot en met de
einddatum hieronder.

Lokaal testen:
    pip install playwright && python -m playwright install chromium
    python scripts/wakker_houden.py
"""

import sys
from datetime import date

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

URL = "https://vacature-esco.streamlit.app/"
EINDDATUM = date(2026, 12, 12)  # na deze dag doet het script niets meer
TITEL = "Vacature → ESCO-skillsprofiel"


def main() -> int:
    if date.today() > EINDDATUM:
        print(f"Na {EINDDATUM}: niets te doen.")
        return 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        pagina = browser.new_page()
        pagina.goto(URL, wait_until="domcontentloaded", timeout=120_000)
        pagina.wait_for_timeout(8_000)

        knop = pagina.get_by_role("button", name="Yes, get this app back up!")
        if knop.count() and knop.first.is_visible():
            print("App sliep; wakker maken...")
            knop.first.click()
        else:
            print("App was wakker.")

        # De app zelf staat in een iframe; wacht tot de titel daar verschijnt
        try:
            frame = pagina.frame_locator("iframe").first
            frame.get_by_text(TITEL).first.wait_for(timeout=300_000)
        except PlaywrightTimeout:
            pagina.screenshot(path="wakker_houden_fout.png", full_page=True)
            print("FOUT: de app laadde niet binnen 5 minuten.")
            browser.close()
            return 1

        pagina.wait_for_timeout(15_000)  # even blijven, zodat het als bezoek telt
        print("App draait.")
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
