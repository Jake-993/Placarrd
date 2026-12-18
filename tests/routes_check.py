"""Checks that every page has its own address: clicking changes it, refresh and Back keep you there,
and a pasted link opens the right page. Needs the app on :7272, set up, against tests/mock_servers.py.

  CHROME=/usr/bin/google-chrome python tests/routes_check.py
"""
import os
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

B = os.environ.get("BASE", "http://localhost:7272")
problems, errs = [], []


def expect(ok, msg):
    print(("  ok   " if ok else "  FAIL ") + msg)
    if not ok:
        problems.append(msg)


with sync_playwright() as p:
    b = p.chromium.launch(**({"executable_path": os.environ["CHROME"]} if os.environ.get("CHROME") else {}))
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: m.type == "error" and "favicon" not in m.text and errs.append(m.text))
    path = lambda: (lambda u: u.path + ("?" + u.query if u.query else ""))(urlsplit(pg.url))
    view = lambda: pg.evaluate("document.querySelector('.view.on').id")
    settle = lambda ms=900: pg.wait_for_timeout(ms)

    pg.goto(B); settle(2000)
    expect(path().startswith("/designer/") and "poster=" in path(), f"home lands on a designer address ({path()})")

    # overlays
    names = pg.evaluate("S.cfg.overlays.map(o => [o.name, ovSlug(o)])")
    pg.click("#overlays li >> nth=2"); settle()
    slug2 = names[2][1]
    expect(path().startswith(f"/designer/{slug2}"), f"picking an overlay changes the address ({path()})")
    pg.click(".side-tabs button[data-side=design]"); settle(300)
    expect(path().startswith(f"/designer/{slug2}/design"), "Design tab is in the address")
    here = path()
    pg.reload(); settle(2000)
    expect(path() == here and pg.evaluate("ovSlug(cur())") == slug2 and pg.evaluate("S.side") == "design", "refresh keeps overlay, tab and poster")
    expect(pg.evaluate("S.source") == dict(x.split("=") for x in [here.split("?")[1]])["poster"].replace("%3A", ":"), "refresh keeps the poster")
    pg.go_back(); settle()
    expect(path().startswith(f"/designer/{slug2}") and f"{slug2}/design" not in path() and pg.evaluate("S.side") == "rules", f"Back undoes the tab ({path()}, {pg.evaluate('S.side')})")
    pg.go_back(); settle()
    expect(pg.evaluate("ovSlug(cur())") != slug2, "Back again returns to the previous overlay")

    # a link to an overlay by name, with no poster
    pg.goto(f"{B}/designer/{names[4][1]}"); settle(2000)
    expect(pg.evaluate("ovSlug(cur())") == names[4][1] and "poster=" in path(), f"pasted overlay link opens it ({path()})")
    pg.goto(f"{B}/designer/no-such-overlay"); settle(2000)
    expect(view() == "view-designer" and "no-such-overlay" not in path(), "unknown overlay falls back to one that exists")

    # library
    pg.click(".tabs button[data-view=library]"); settle(2000)
    expect(path() == "/library" and view() == "view-library", "Library tab → /library")
    pg.fill("#libSearch", "a"); pg.select_option("#libFilter", "all"); settle(300)
    expect(path() == "/library?q=a&show=all", f"search and filter are in the address ({path()})")
    pg.click("#libTable tbody tr >> nth=1"); settle(1200)
    sel = pg.evaluate("S.libSel")
    expect(sel and path().startswith("/library/") and "q=a" in path(), f"picking a title changes the address ({path()})")
    pg.reload(); settle(2500)
    expect(pg.evaluate("S.libSel") == sel and pg.locator("#libPreview h3").count() == 1 and pg.input_value("#libSearch") == "a",
           "refresh keeps the title preview, search and filter")
    pg.click("#libPreview >> text=Open in designer"); settle(1200)
    expect(path().startswith("/designer/") and f"poster={sel}".replace(":", "%3A") in path(), f"Open in designer carries the poster ({path()})")
    pg.go_back(); settle(2000)
    expect(view() == "view-library" and pg.evaluate("S.libSel") == sel, "Back returns to the library title")

    # activity, settings
    pg.goto(f"{B}/activity"); settle(1500)
    expect(view() == "view-activity", "/activity opens Activity")
    pg.goto(f"{B}/settings/sonarr"); settle(1500)
    expect(view() == "view-settings" and pg.locator("[data-sec=sonarr].flash").count() == 1, "/settings/sonarr opens Settings at Sonarr")
    expect(pg.locator(".set-link.on").inner_text().strip() == "Sonarr", "the sidebar marks the open page")
    pg.click(".set-link[data-page=schedule]"); settle(300)
    expect(path() == "/settings/schedule" and pg.locator("[data-sec=schedule]").count() == 1, f"a sidebar page has its own address ({path()})")
    pg.reload(); settle(1500)
    expect(pg.locator("[data-sec=schedule]").count() == 1, "refresh stays on the settings page")
    pg.go_back(); settle(300)
    expect(path() == "/settings/sonarr", f"Back returns to the previous settings page ({path()})")
    pg.goto(f"{B}/settings/nope"); settle(1200)
    expect(path() == "/settings/general", f"an unknown settings page falls back to General ({path()})")
    pg.goto(f"{B}/library"); settle(800)
    pg.click(".tabs button[data-view=settings]"); settle(300)
    expect(path().startswith("/settings/"), f"Settings tab → a settings page ({path()})")

    # collections
    pg.click(".tabs button[data-view=collections]"); settle()
    expect(path().startswith("/collections"), f"Collections tab → /collections ({path()})")
    if pg.evaluate("cols().length") > 1:
        slug = pg.evaluate("colSlug(cols()[1])")
        pg.click("#colList li >> nth=1"); settle(400)
        expect(path() == f"/collections/{slug}", f"picking a collection changes the address ({path()})")
        pg.reload(); settle(2000)
        expect(view() == "view-collections" and pg.evaluate("colSlug(curCol())") == slug, "refresh keeps the collection")

    pg.click("#colTabs button[data-tab=rows]"); settle(600)
    expect(path() == "/collections/rows/home", f"Rows tab → /collections/rows/home ({path()})")
    pg.reload(); settle(2000)
    expect(pg.evaluate("C.tab") == "rows" and pg.locator("#colRows").is_visible(), "refresh keeps the Rows tab")

    # in-app links don't reload the page
    pg.evaluate("window.__alive = 1")
    pg.evaluate("document.querySelector('#runningChip').style.display=''"); pg.click("#runningChip"); settle()
    expect(view() == "view-activity" and pg.evaluate("window.__alive") == 1, "in-app links switch page without a reload")

    # setup wizard
    pg.goto(f"{B}/settings/general"); settle(1500)
    pg.click("text=Run the setup wizard again"); settle(800)
    expect(path() == "/setup/welcome", f"wizard has an address ({path()})")
    pg.click("text=Get started"); settle(500)
    expect(path() == "/setup/silo", f"each step has an address ({path()})")
    pg.reload(); settle(2000)
    expect(pg.locator(".wiz h1").inner_text() == "Connect Silo", "refresh stays on the wizard step")
    pg.goto(f"{B}/setup/schedule"); settle(2000)
    expect("When should it run" in pg.locator(".wiz h1").inner_text(), "a link opens a given step")
    pg.go_back(); settle(800)
    expect(pg.locator(".wiz h1").inner_text() == "Connect Silo", "Back goes to the previous step")
    pg.goto(f"{B}/setup/sonarr"); settle(2000)
    expect("Sonarr" in pg.locator(".wiz h1").inner_text(), "a link opens a service's step")
    pg.goto(f"{B}/library"); settle(1500)
    expect(pg.locator(".wiz").count() == 0 and view() == "view-library", "leaving /setup closes a re-run wizard")
    b.close()

expect(not errs, f"no page errors {errs[:3]}")
print("FAILED:" if problems else "all good", *problems, sep="\n  ")
