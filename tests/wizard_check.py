"""Walks the setup wizard in Chrome against tests/mock_servers.py on :9100.

  python tests/wizard_check.py scratch   # empty data folder: full setup, then design an overlay from scratch
  python tests/wizard_check.py resume    # services already set up: picks up at the overlay step, uses templates
"""
import os
import sys
from playwright.sync_api import sync_playwright
B = os.environ.get("BASE", "http://localhost:7272"); M = os.environ.get("MOCK", "http://127.0.0.1:9100")
mode = sys.argv[1] if len(sys.argv) > 1 else "scratch"
os.makedirs("/tmp/shots", exist_ok=True)
errs=[]
with sync_playwright() as p:
    b=p.chromium.launch(**({"executable_path": os.environ["CHROME"]} if os.environ.get("CHROME") else {}))
    pg=b.new_page(viewport={"width":1280,"height":860})
    pg.on("console", lambda m: m.type=="error" and "502" not in m.text and errs.append(m.text))
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B); pg.wait_for_selector(".wiz")
    if mode=="resume":
        pg.wait_for_timeout(800); pg.screenshot(path="/tmp/shots/r-start.png")
        print("resume h1:", pg.inner_text(".wiz-body h1"))
        pg.click(".wiz-card:has-text('Start with templates')"); pg.click(".wiz-foot >> text=Next")
        pg.wait_for_selector(".wiz-tcard"); pg.wait_for_timeout(1500); pg.screenshot(path="/tmp/shots/r-tpl.png")
        print("picked:", pg.locator(".wiz-tcard.on").count(), "disabled:", pg.locator(".wiz-tcard.off").count())
        pg.click("text=Use these"); pg.wait_for_selector("text=You're set up"); pg.wait_for_timeout(800); pg.screenshot(path="/tmp/shots/r-done.png")
        pg.click(".wiz-foot .btn"); pg.wait_for_selector(".wiz", state="detached")
    else:
        pg.click("text=Get started")
        pg.fill(".wiz-field:has-text('Address') input", M); pg.fill(".wiz-field:has-text('API key') input", "x")
        pg.click("text=Test and continue"); pg.wait_for_selector("text=Which services")
        pg.click(".wiz-card:has-text('Maintainerr')"); pg.click("text=Next: set up 1")
        pg.fill(".wiz-field:has-text('Address') input", M+"/maintainerr"); pg.click("text=Test and continue")
        pg.wait_for_selector("text=When should it run"); pg.click(".wiz-foot >> text=Next")
        pg.wait_for_selector("text=Your first overlay"); pg.screenshot(path="/tmp/shots/s-start.png")
        pg.click(".wiz-card:has-text('Design from scratch')"); pg.click(".wiz-foot >> text=Next")
        pg.wait_for_selector("text=What should it react to"); pg.click(".wiz-opt:has-text('Days until Maintainerr deletes it')")
        pg.screenshot(path="/tmp/shots/s-trigger.png"); pg.click(".wiz-foot >> text=Next")
        pg.wait_for_selector("text=When should it show"); pg.fill(".wiz-sentence input", "10"); pg.screenshot(path="/tmp/shots/s-when.png"); pg.click(".wiz-foot >> text=Next")
        pg.wait_for_selector("text=How should it look"); pg.wait_for_timeout(1200); pg.screenshot(path="/tmp/shots/s-style.png")
        pg.click(".wiz-tcard:has-text('Corner ribbon')"); pg.click(".wiz-foot >> text=Next")
        pg.wait_for_selector("text=What should it say"); pg.click(".wiz-sw >> nth=1"); pg.wait_for_timeout(1000); pg.screenshot(path="/tmp/shots/s-text.png")
        pg.click("text=Create overlay"); pg.wait_for_selector("text=You're set up"); pg.wait_for_timeout(800); pg.screenshot(path="/tmp/shots/s-done.png")
        pg.click("text=Open it in the Designer"); pg.wait_for_selector(".wiz", state="detached"); pg.wait_for_timeout(2000)
        pg.screenshot(path="/tmp/shots/s-designer.png")
    pg.reload(); pg.wait_for_timeout(2000); print("wizard after reload:", pg.locator(".wiz").count())
    b.close()
print("errors:", errs)
