"""Walks the first-run setup wizard in Chrome. Needs a fresh data folder, the app on :7272 and tests/mock_servers.py on :9100."""
import os
import sys
from playwright.sync_api import sync_playwright
B = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:7272"
M = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:9100"
CHROME = os.environ.get("CHROME")  # optional: a system Chrome instead of Playwright's
os.makedirs("/tmp/shots", exist_ok=True)
errs=[]
with sync_playwright() as p:
    b=p.chromium.launch(**({"executable_path": CHROME} if CHROME else {}))
    pg=b.new_page(viewport={"width":1280,"height":800})
    pg.on("console", lambda m: m.type=="error" and errs.append(m.text))
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B); pg.wait_for_selector(".wiz")
    pg.screenshot(path="/tmp/shots/1-welcome.png")
    pg.click("text=Get started")
    pg.fill(".wiz-field:has-text('Address') input", "http://127.0.0.1:1")
    pg.fill(".wiz-field:has-text('API key') input", "x")
    pg.click("text=Test and continue"); pg.wait_for_selector(".wiz-status.bad")
    pg.screenshot(path="/tmp/shots/2-silo-fail.png")
    pg.fill(".wiz-field:has-text('Address') input", M)
    pg.click("text=Test and continue"); pg.wait_for_selector("text=Which services")
    pg.click(".wiz-card:has-text('Sonarr')"); pg.click(".wiz-card:has-text('TMDB')"); pg.click(".wiz-card:has-text('Tracearr')")
    pg.screenshot(path="/tmp/shots/3-pick.png")
    pg.click("text=Next: set up 3")
    pg.wait_for_selector("h1:has-text('Sonarr')")
    pg.fill(".wiz-field:has-text('Address') input", M+"/sonarr"); pg.fill(".wiz-field:has-text('API key') input", "k")
    pg.screenshot(path="/tmp/shots/4-sonarr.png")
    pg.click("text=Test and continue"); pg.wait_for_selector("h1:has-text('Tracearr')")
    pg.click("text=Skip this one"); pg.wait_for_selector("h1:has-text('TMDB')")
    pg.fill(".wiz-field:has-text('API key') input", "k"); pg.fill(".wiz-field:has-text('API address') input", M+"/tmdb")
    pg.click("text=Test and continue"); pg.wait_for_selector("text=When should it run")
    pg.screenshot(path="/tmp/shots/5-schedule.png")
    pg.click(".wiz-foot >> text=Next"); pg.wait_for_selector("text=You're set up")
    pg.screenshot(path="/tmp/shots/6-done.png")
    pg.click("text=Start designing"); pg.wait_for_selector(".wiz", state="detached")
    pg.wait_for_timeout(2500)
    pg.screenshot(path="/tmp/shots/7-after.png")
    pg.reload(); pg.wait_for_timeout(2000)
    print("wizard after reload:", pg.locator(".wiz").count())
    pg.click("text=Settings"); pg.click("text=Run the setup wizard again"); pg.wait_for_selector(".wiz")
    pg.click("text=Get started"); pg.click("text=Test and continue"); pg.wait_for_selector("text=Which services")
    print("prechecked:", pg.locator(".wiz-card.on").all_inner_texts())
    pg.set_viewport_size({"width":390,"height":760}); pg.screenshot(path="/tmp/shots/8-mobile.png")
    b.close()
print("errors:", errs)
