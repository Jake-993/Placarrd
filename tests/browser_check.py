"""Scripted browser test of every editor control. Needs the app on :7272 against tests/mock_servers.py."""
import asyncio, json, sys
from playwright.async_api import async_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:7272"
problems = []


def expect(ok, msg):
    print(("  ok   " if ok else "  FAIL ") + msg)
    if not ok:
        problems.append(msg)


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
        await pg.goto(BASE); await pg.wait_for_timeout(1500)
        cfg = lambda: pg.evaluate("S.cfg")
        sel_layer = lambda: pg.evaluate("selLayer() && JSON.parse(JSON.stringify(selLayer()))")

        print("designer basics")
        n0 = len((await cfg())["overlays"])
        expect(n0 >= 10, f"{n0} overlays loaded")
        expect(await pg.locator("#svg g[data-id]").count() > 0, "current overlay drawn")

        print("layers")
        await pg.click(".side-tabs button[data-side=design]")
        before = await pg.evaluate("layers().length")
        for kind in ["text", "rect", "pill", "ellipse", "ribbon", "band", "gradient"]:
            await pg.click("#addBtn"); await pg.click(f"#addMenu button[data-add={kind}]")
        after = await pg.evaluate("layers().length")
        expect(after == before + 10, f"added 7 layer kinds ({before} → {after})")
        await pg.click(".side-tabs button[data-side=design]")
        # select a fresh rectangle and edit it through the inspector
        await pg.evaluate("S.sel = layers().find(l => l.name === 'Rectangle').id; drawAll()")
        x_in = pg.locator("#inspector .num:has(span:text-is('X')) input")
        await x_in.fill("123")
        expect((await sel_layer())["x"] == 123, "X field moves the layer")
        expect(await pg.locator(f"#svg g[data-id] rect[x='123']").count() >= 1, "canvas follows the field")
        # drag on the canvas
        box = await pg.locator("#svg").bounding_box()
        l = await sel_layer()
        k = box["width"] / 1000
        cx, cy = box["x"] + (l["x"] + l["w"] / 2) * k, box["y"] + (l["y"] + l["h"] / 2) * k
        await pg.mouse.move(cx, cy); await pg.mouse.down(); await pg.mouse.move(cx + 40, cy + 30, steps=5); await pg.mouse.up()
        l2 = await sel_layer()
        expect(abs(l2["x"] - l["x"] - 40 / k) < 3 and abs(l2["y"] - l["y"] - 30 / k) < 3, f"drag moves ({l['x']},{l['y']}) → ({l2['x']},{l2['y']})")
        # resize from the bottom-right handle
        hd = pg.locator("#ui .hd[data-h='1,1']")
        hb = await hd.bounding_box()
        await pg.mouse.move(hb["x"] + 3, hb["y"] + 3); await pg.mouse.down(); await pg.mouse.move(hb["x"] + 53, hb["y"] + 23, steps=5); await pg.mouse.up()
        l3 = await sel_layer()
        expect(abs(l3["w"] - l2["w"] - 50 / k) < 3 and abs(l3["x"] - l2["x"]) < 1, f"resize grows width {l2['w']} → {l3['w']}")
        # rotate handle
        rb = await pg.locator("#ui .hd[data-h=rot]").bounding_box()
        c3 = (box["x"] + (l3["x"] + l3["w"] / 2) * k, box["y"] + (l3["y"] + l3["h"] / 2) * k)
        await pg.mouse.move(rb["x"] + 4, rb["y"] + 4); await pg.mouse.down(); await pg.mouse.move(c3[0] + 200, c3[1], steps=6); await pg.mouse.up()
        expect(abs((await sel_layer())["rotation"] - 90) < 3, f"rotate handle → {(await sel_layer())['rotation']}°")
        # undo the rotation
        await pg.keyboard.press("Control+z")
        expect(abs((await sel_layer())["rotation"] - l3.get("rotation", 0)) < 0.01, "Ctrl Z undoes rotation")
        # nudge, duplicate, delete
        xb = (await sel_layer())["x"]
        await pg.keyboard.press("ArrowRight"); await pg.keyboard.press("Shift+ArrowRight")
        expect((await sel_layer())["x"] == xb + 11, "arrow keys nudge")
        n = await pg.evaluate("layers().length")
        await pg.keyboard.press("Control+d")
        expect(await pg.evaluate("layers().length") == n + 1, "Ctrl D duplicates")
        await pg.keyboard.press("Delete")
        expect(await pg.evaluate("layers().length") == n, "Delete removes")
        # text layer: edit text, insert a value
        await pg.evaluate("S.sel = layers().find(l => l.type === 'text' && l.name === 'Text').id; drawAll()")
        await pg.fill("#inspector textarea", "Hello ")
        await pg.select_option("#inspector .insert select >> nth=0", "tracearr.viewers")
        await pg.select_option("#inspector .insert select >> nth=1", "plural:person:people")
        await pg.click("#inspector .insert button")
        expect((await sel_layer())["text"].startswith("Hello {tracearr.viewers|plural:person:people}"), "insert value into text: " + (await sel_layer())["text"])
        # colour field
        await pg.fill("#inspector .color input[type=text] >> nth=0", "#00FF00")
        expect((await sel_layer())["color"] == "#00FF00", "colour hex field")

        print("rules")
        await pg.click("#newOvBtn"); await pg.click("#newOvMenu button:has-text('Blank overlay')")
        cur = await pg.evaluate("cur().name")
        expect(cur == "New overlay", "blank overlay added and selected")
        expect(await pg.locator("#rulesPanel.on").count() == 1, "rules tab opens for a new overlay")
        await pg.fill("#rulesPanel input[type=text] >> nth=0", "Popular")
        await pg.select_option("#rulesPanel .cond select >> nth=0", "tracearr.viewers")
        await pg.select_option("#rulesPanel .cond select >> nth=1", "gte")
        await pg.fill("#rulesPanel .cond input >> nth=0", "3")
        ov = await pg.evaluate("JSON.parse(JSON.stringify(cur()))")
        expect(ov["name"] == "Popular" and ov["conditions"][0] == {"field": "tracearr.viewers", "op": "gte", "value": "3", "value2": ov["conditions"][0].get("value2", "")} or ov["conditions"][0]["value"] == "3", f"rule built: {ov['conditions']}")
        await pg.click("#rulesPanel button:has-text('Add a condition')")
        await pg.select_option("#rulesPanel .cond >> nth=1 >> select >> nth=0", "radarr.tags")
        ops = await pg.eval_on_selector_all("#rulesPanel .cond >> nth=1 >> select >> nth=1 >> option", "o => o.map(x => x.value)")
        expect("contains" in ops and "lte" not in ops, f"list fields offer list comparisons: {ops}")
        await pg.click("#rulesPanel .seg button:has-text('Any of these')")
        expect(await pg.evaluate("cur().match") == "any", "match any")
        summary = await pg.locator("#overlays li.on .eg").text_content()
        expect(" or " in summary, f"rail summary updates: {summary}")
        # remove a condition
        await pg.click("#rulesPanel .cond >> nth=1 >> button.x")
        expect(await pg.evaluate("cur().conditions.length") == 1, "remove condition")

        print("overlay list")
        if await pg.evaluate("S.cfg.overlays.indexOf(cur())") == 0:
            await pg.click(".rail-tools button[data-ov=down]")  # so there's room to move it up
        i0 = await pg.evaluate("S.cfg.overlays.indexOf(cur())")
        await pg.click(".rail-tools button[data-ov=up]")
        expect(await pg.evaluate("S.cfg.overlays.indexOf(cur())") == i0 - 1, "move up")
        await pg.click(".rail-tools button[data-ov=dup]")
        expect(await pg.evaluate("cur().name") == "Popular copy", "duplicate overlay")
        await pg.click(".rail-tools button[data-ov=del]")
        expect(await pg.evaluate("S.cfg.overlays.some(o => o.name === 'Popular copy')") is False, "delete overlay")
        ls0 = await pg.evaluate("S.cfg.overlays.filter(o=>o.name==='Leaving soon').length")
        await pg.click("#newOvBtn"); await pg.click("#newOvMenu button:has-text('Leaving soon')")
        expect(await pg.evaluate("cur().name") == "Leaving soon" and await pg.evaluate("S.cfg.overlays.filter(o=>o.name==='Leaving soon').length") == ls0 + 1, "add from starter")
        await pg.click(".side-tabs button[data-side=design]")
        await pg.click("#copyBtn"); await pg.click("#copyMenu button:has-text('New episode')")
        expect(await pg.evaluate("cur().layers.some(l => l.name === 'Pill')"), "copy design from another overlay")
        # switch toggle
        await pg.click("#overlays li.on .switch")
        expect(await pg.evaluate("cur().enabled") is False, "toggle overlay off")

        print("share")
        n_before = len((await cfg())["overlays"])
        await pg.click("#shareBtn"); await pg.click("#shareMenu button[data-share=share]")
        await pg.wait_for_selector(".share-row")
        expect(await pg.locator(".share-row input:checked").count() == 1, "share dialog starts with this overlay ticked")
        await pg.click(".share-modal button:has-text('Copy share code')"); await pg.wait_for_timeout(500)
        code = await pg.input_value(".share-out textarea")
        expect(code.startswith("placarrd1:"), f"share code ({len(code)} characters)")
        async with pg.expect_download() as dl:
            await pg.click(".share-modal button:has-text('Download file')")
        path = await (await dl.value).path()
        exported = json.load(open(path))
        expect(len(exported["overlays"]) == 1, f"export one overlay ({(await dl.value).suggested_filename})")
        await pg.click(".share-modal button:has-text('Close')")
        await pg.click("#shareBtn"); await pg.click("#shareMenu button[data-share=import]")
        async with pg.expect_file_chooser() as fc:
            await pg.click(".share-modal button:has-text('choose a file')")
        await (await fc.value).set_files(path)
        await pg.wait_for_timeout(800)
        expect(await pg.locator(".share-card").count() == 1, "import previews the file")
        await pg.click(".share-modal .modal-actions .btn >> nth=0"); await pg.wait_for_timeout(800)
        expect(len((await cfg())["overlays"]) == n_before + 1, "import adds the overlay back")

        print("save and reload")
        expect(await pg.locator("#dirty.on").count() == 1, "unsaved marker shows")
        await pg.keyboard.press("Control+s"); await pg.wait_for_timeout(600)
        expect(await pg.locator("#dirty.on").count() == 0, "Ctrl S saves")
        await pg.reload(); await pg.wait_for_timeout(1500)
        names = [o["name"] for o in (await cfg())["overlays"]]
        expect("Popular" in names and names.count("Leaving soon") >= 2, "changes survive reload")

        print("preview against a library title")
        lib = await (await pg.request.get(BASE + "/api/library")).json()
        title = next(r["title"] for r in lib["rows"] if r["content_id"] == "c00010")
        await pg.click("#pickerBtn"); await pg.fill("#pickerQ", title[:6])
        expect(await pg.locator(".picker-item").count() >= 1, "poster search finds the title")
        await pg.click(f".picker-item:has(.t:text-is('{title}'))"); await pg.wait_for_timeout(800)
        expect(await pg.input_value("#source") == "c00010", "picking a search result switches the poster")
        note = await pg.locator("#matchNote").text_content()
        expect(note.strip() != "", f"match note: {note}")
        await pg.click("#overlays li:has(.nm:text-is('People watched'))")
        await pg.wait_for_timeout(300)
        inp = pg.locator("#previewData input >> nth=0")
        await inp.fill("7")
        txt = await pg.locator("#svg text").all_text_contents()
        expect(any("7 PEOPLE" in t for t in txt), f"preview value drives text: {txt}")
        await pg.click("#modeSeg button[data-mode=exact]"); await pg.wait_for_timeout(1500)
        src = await pg.get_attribute("#exactImg", "src")
        expect(bool(src) and src.startswith("blob:"), "final render loads")
        await pg.click("#modeSeg button[data-mode=edit]")

        print("tv preview")
        expect(not await pg.is_visible("#tvStrip"), "TV preview starts off")
        await pg.check("#tvChk"); await pg.wait_for_timeout(500)
        expect(await pg.locator("#tvRow .tv-card").count() == 5 and await pg.locator("#tvFocus svg text").count() > 0,
               "TV row shows the overlay among other posters")
        note = await pg.inner_text("#tvNote")
        expect("Readable" in note, f"default overlay text is readable on a TV: {note[:120]}")
        was = await pg.evaluate("() => { const t = cur().layers.find(l => l.type === 'text'); const was = [t.font_size, t.fit]; t.font_size = 30; t.fit = false; drawAll(); return was; }")
        expect("Too small" in await pg.inner_text("#tvNote") and await pg.locator("#tvDot.on").count() == 1, "small text is flagged")
        await pg.click("#tvNote .linkish"); await pg.wait_for_timeout(200)
        expect((await sel_layer() or {}).get("font_size") == 30, "clicking the warning selects that layer")
        await pg.evaluate("([size, fit]) => { const t = cur().layers.find(l => l.type === 'text'); t.font_size = size; t.fit = fit; drawAll(); }", was)
        await pg.uncheck("#tvChk")
        expect(not await pg.is_visible("#tvStrip"), "TV preview turns off")

        print("library")
        await pg.click(".tabs button[data-view=library]"); await pg.wait_for_timeout(1500)
        rows = await pg.locator("#libTable tbody tr").count()
        expect(rows > 5, f"{rows} library rows")
        await pg.fill("#libSearch", "salt")
        expect(await pg.locator("#libTable tbody tr").count() == 1, "search filters")
        await pg.fill("#libSearch", "")
        await pg.select_option("#libFilter", "movie")
        films = await pg.locator("#libTable tbody tr").count()
        await pg.select_option("#libFilter", "all")
        expect(await pg.locator("#libTable tbody tr").count() > films, "type filter")
        await pg.click("#libTable tbody tr >> nth=0"); await pg.wait_for_timeout(1200)
        expect(await pg.locator("#libPreview img").count() == 1, "row preview")
        await pg.click("#libPreview button:has-text('Open in designer')"); await pg.wait_for_timeout(800)
        expect(await pg.locator("#view-designer.on").count() == 1, "open in designer")

        print("service status")
        expect(await pg.locator(".conn .conn-sum").count() == 1, "services collapse into one status item")
        expect(await pg.locator(".conn .conn-bad:not(.conn-badn)").count() == await pg.evaluate("Object.values(S.conn).filter(v => !v.ok).length"),
               "each failing service is named beside it")
        await pg.hover(".conn-sum"); await pg.wait_for_timeout(300)
        expect(await pg.locator(".conn-pop.open .conn-row").count() == await pg.evaluate("Object.keys(S.conn).length"), "hovering lists every service")
        await pg.mouse.move(600, 700); await pg.wait_for_timeout(400)
        expect(await pg.locator(".conn-pop.open").count() == 0, "the list closes when the pointer leaves")

        print("settings")
        await pg.click(".tabs button[data-view=settings]"); await pg.wait_for_timeout(500)
        await pg.click(".set-link[data-page=tmdb]"); await pg.wait_for_timeout(400)
        sec = pg.locator(".set-sec:has(h2:has-text('TMDB'))")
        await sec.locator(".switch").click()
        expect(await pg.locator(".set-sec.disabled:has(h2:has-text('TMDB'))").count() == 1, "source switch greys out its settings")
        await pg.locator(".set-sec:has(h2:has-text('TMDB')) .switch").click()
        expect(await pg.locator(".set-link[data-page=tmdb] .dot.off").count() == 0, "sidebar shows the service as on")
        await pg.click(".set-link[data-page=sonarr]"); await pg.wait_for_timeout(400)
        await pg.locator(".set-sec:has(h2:has-text('Sonarr')) button:has-text('Save and test')").click(); await pg.wait_for_timeout(1500)
        res = await pg.locator(".set-sec:has(h2:has-text('Sonarr')) .res").text_content()
        expect("Connected" in res, f"test connection: {res}")
        await pg.click(".set-link[data-page=updates]"); await pg.wait_for_timeout(400)
        expect(await pg.locator(".upd-ver b").text_content() == await pg.evaluate("S.version.version"), "Updates page shows the version")

        print("runs")
        await pg.click(".tabs button[data-view=library]"); await pg.wait_for_timeout(800)
        await pg.click("#dryBtn"); await pg.wait_for_timeout(4000)
        log = await pg.locator("#log").text_content()
        expect("Finished" in log, "dry run finishes and logs")

        expect(not errors, f"no console errors {errors[:3]}")
        await b.close()
    print(f"\n{len(problems)} problem(s)")
    sys.exit(1 if problems else 0)

asyncio.run(main())
