"""Provkör knappen Önskemål (Edvin 7 dec 2026) i Chrome (huvudlöst) mot dev/server.py.

  python windows/tests/e2e_onskemal.py --dictionary <lasa-ordbok.sqlite> --books <testböcker> --out <mapp>
      [--port 8972] [--windows <windows-mappen vars kod provas>]

dev/server.py sparar önskemålen som Rust-delen (en <id>.json i datamappen under "Sensus önskemål") men startar
inget program: finns koppling.json skrivs id:t i startade.txt. Testet spelar själv Claudes del
(tools/onskemal/kor.py) genom att skriva läget i önskemålets fil.

* Utan koppling: Ö öppnar rutan, Skicka är avstängd tills något står i rutan, Ctrl och Enter sparar,
  rutan stängs och säger att Sensus inte är kopplat. Inget startas.
* Med koppling: Skicka startar Claude (startade.txt), läget visas i listan.
* Claude frågar: pricken på knappen, svarsfältet, Svara sparar ett svar med svar_pa och frågan blir besvarad.
* Claude är klar: svaret syns i listan (rutan läser om var fjärde sekund), pricken försvinner när rutan stängs.
* Gick inte: Försök igen sätter skickad och startar igen.
* I läsaren: knappen finns, Ö öppnar rutan, men ö i sökfältet skriver bara ett ö.
"""

import argparse
import json
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_rullning import KNOWN, Server, check, open_book, wait_for, FAILURES, CONSOLE  # noqa: E402

FOLDER = "Sensus önskemål"


def run(args):
    data = os.path.join(args.out, "data-onskemal")
    os.makedirs(data, exist_ok=False)
    inbox = os.path.join(data, FOLDER)
    script = os.path.join(os.path.abspath(args.windows), "dev", "server.py")
    server = Server(script, args.dictionary, data, args.port, os.path.join(args.out, "server.log"))

    def wishes():
        if not os.path.isdir(inbox):
            return {}
        result = {}
        for name in os.listdir(inbox):
            if re.fullmatch(r"\d+\.json", name):
                with open(os.path.join(inbox, name), encoding="utf-8") as file:
                    wish = json.load(file)
                result[wish["id"]] = wish
        return result

    def started():
        path = os.path.join(inbox, "startade.txt")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as file:
            return file.read().split()

    def claude_sets(wid, **fields):
        """Som kor.py: läget skrivs i önskemålets fil."""
        path = os.path.join(inbox, f"{wid}.json")
        with open(path, encoding="utf-8") as file:
            wish = json.load(file)
        wish.update(fields, uppdaterad=int(time.time() * 1000))
        with open(path, "w", encoding="utf-8") as file:
            json.dump(wish, file, ensure_ascii=False, indent=2)

    def dialog_text(page):
        return page.locator('[data-testid="wish-dialog"]').inner_text()

    def no_junk(page, where):
        text = dialog_text(page)
        check(not re.search(r"undefined|\bnull\b|\[object|NaN", text), f'{where}: ingen undefined, null eller [object i rutan')

    def toasts(page):
        return " | ".join(page.locator('.toast').all_inner_texts())

    def press_o(page, upper=False):
        """Ö på ett svenskt tangentbord (tangenten Semicolon). Playwright känner inte till tangenten, så
        händelserna skickas via Chromes egen inmatning (betrodda händelser, med texten)."""
        cdp = page.context.new_cdp_session(page)
        key = 'Ö' if upper else 'ö'
        common = {"key": key, "code": "Semicolon", "windowsVirtualKeyCode": 192, "modifiers": 8 if upper else 0}
        cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "text": key, **common})
        cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", **common})
        cdp.detach()

    def has_dot(page):
        return page.locator('[data-testid="wish-button"].has-news').count() > 0

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            # Edvins fönster: 1920 x 1080 i 150 procent (regel 152).
            context = browser.new_context(viewport={"width": 1278, "height": 546}, device_scale_factor=1.5)
            page = context.new_page()
            page.on("console", lambda m: CONSOLE.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda e: CONSOLE.append(f"pageerror: {e}"))
            page.goto(server.url)
            page.wait_for_selector('[data-testid="tab-library"]')

            # --- Utan koppling ---
            check(page.locator('[data-testid="wish-button"]').count() == 1, 'knappen Önskemål finns i biblioteket')
            page.locator('body').click(position={"x": 5, "y": 300})
            press_o(page)
            dialog = wait_for(page, lambda: page.locator('[data-testid="wish-dialog"]').is_visible(), 5)
            check(bool(dialog), 'Ö öppnar rutan')
            check(page.evaluate("document.activeElement.dataset.testid") == 'wish-input', 'markören står i textrutan')
            check(page.locator('[data-testid="wish-send"]').is_disabled(), 'Skicka är avstängd när rutan är tom')
            wait_for(page, lambda: 'inte kopplat' in page.locator('[data-testid="wish-note"]').inner_text(), 5)
            check('inte kopplat' in page.locator('[data-testid="wish-note"]').inner_text(),
                  'rutan säger att Sensus inte är kopplat till Claude')
            check('Inga önskemål än.' in page.locator('[data-testid="wish-list"]').inner_text(), 'tom lista: Inga önskemål än.')
            page.locator('[data-testid="wish-input"]').fill('Gör sidnumret större, och lägg ö-knappen här')
            check(not page.locator('[data-testid="wish-send"]').is_disabled(), 'Skicka går att trycka på med text')
            page.screenshot(path=os.path.join(args.out, "o1-tom-ruta.png"))
            page.keyboard.press('Control+Enter')
            check(bool(wait_for(page, lambda: page.locator('[data-testid="wish-dialog"]').count() == 0, 5)),
                  'Ctrl och Enter skickar och stänger rutan')
            check(bool(wait_for(page, lambda: 'inte kopplat' in toasts(page), 5)), f'beskedet: sparat men inte kopplat ({toasts(page)})')
            saved = list(wishes().values())
            check(len(saved) == 1 and saved[0]["status"] == "skickad"
                  and saved[0]["text"] == 'Gör sidnumret större, och lägg ö-knappen här' and saved[0]["svar_pa"] is None,
                  f'önskemålet sparades som fil: {saved}')
            check(started() == [], 'utan koppling startas inget')
            first = saved[0]["id"]

            # --- Med koppling ---
            with open(os.path.join(inbox, "koppling.json"), "w", encoding="utf-8") as file:
                json.dump({"python": "python", "skript": "kor.py"}, file)
            page.locator('[data-testid="wish-button"]').click()
            page.wait_for_selector('[data-testid="wish-dialog"]')
            wait_for(page, lambda: 'börjar direkt' in page.locator('[data-testid="wish-note"]').inner_text(), 5)
            check('börjar direkt' in page.locator('[data-testid="wish-note"]').inner_text(), 'med koppling: Claude börjar direkt')
            check(page.locator('[data-testid="wish"][data-status="skickad"]').count() == 1, 'det första önskemålet står som Skickat')
            page.locator('[data-testid="wish-input"]').fill('Mörkare text i Sepia')
            page.locator('[data-testid="wish-send"]').click()
            check(bool(wait_for(page, lambda: 'Skickat till Claude' in toasts(page), 5)), f'beskedet: skickat till Claude ({toasts(page)})')
            second = next(wid for wid, wish in wishes().items() if wish["text"] == 'Mörkare text i Sepia')
            check(started() == [second], f'Claude startades för det nya önskemålet: {started()}')

            # --- Claude frågar om det första och är igång med det andra ---
            claude_sets(first, status="fråga", svar="Vilket sidnummer menar du, det nere till höger?", gren=f"onskemal-{first}")
            claude_sets(second, status="pågår")
            page.reload()
            page.wait_for_selector('[data-testid="tab-library"]')
            check(bool(wait_for(page, lambda: has_dot(page), 5)), 'pricken visas när Claude frågar något')
            page.locator('[data-testid="wish-button"]').click()
            page.wait_for_selector('[data-testid="wish-reply-input"]')
            check(page.locator('[data-testid="wish"][data-status="pågår"]').count() == 1, 'det andra står som Claude arbetar')
            question = page.locator('[data-testid="wish"][data-status="fråga"]')
            check('Vilket sidnummer menar du' in question.inner_text() and 'Claude frågar' in question.inner_text(),
                  'frågan syns med rubriken Claude frågar')
            check('is-new' in (question.get_attribute('class') or ''), 'frågan är markerad som ny')
            no_junk(page, 'fråga')
            page.screenshot(path=os.path.join(args.out, "o2-fraga.png"))
            page.locator('[data-testid="wish-reply-input"]').fill('Ja, nere till höger')
            # Rutan läser om listan var fjärde sekund, men ett svar som skrivs får stå kvar.
            page.wait_for_timeout(4500)
            check(page.locator('[data-testid="wish-reply-input"]').input_value() == 'Ja, nere till höger',
                  'svaret som skrivs ritas inte bort när listan läses om')
            page.locator('[data-testid="wish-reply"]').click()
            check(bool(wait_for(page, lambda: 'Svaret är skickat' in toasts(page), 5)), 'beskedet: svaret är skickat')
            reply = next((wish for wish in wishes().values() if wish.get("svar_pa") == first), None)
            check(bool(reply) and reply["text"] == 'Ja, nere till höger' and reply["status"] == "skickad",
                  f'svaret sparades med svar_pa: {reply}')
            check(wishes()[first]["status"] == "besvarad", 'frågan står som besvarad')
            check(reply and started()[-1] == reply["id"], f'Claude startades för svaret: {started()}')
            check(bool(wait_for(page, lambda: page.locator('[data-testid="wish-reply-input"]').count() == 0, 5)),
                  'svarsfältet försvinner')
            check('svar på önskemålet' in page.locator('[data-testid="wish-list"]').inner_text(), 'svaret visas som svar på önskemålet')

            # --- Claude blir klar medan rutan är öppen ---
            claude_sets(second, status="klar", svar="Texten i Sepia är mörkare nu. Installera Sensus-windows-onskemal-1-setup.exe.")
            done = page.locator('[data-testid="wish"][data-status="klar"]')
            check(bool(wait_for(page, lambda: done.count() == 1, 7)), 'rutan visar att det är klart utan att öppnas igen')
            check('Texten i Sepia är mörkare nu' in done.inner_text(), 'Claudes svar syns')
            no_junk(page, 'klar')
            page.screenshot(path=os.path.join(args.out, "o3-klar.png"))
            page.keyboard.press('Escape')
            check(bool(wait_for(page, lambda: page.locator('[data-testid="wish-dialog"]').count() == 0, 3)), 'Esc stänger rutan')
            check(bool(wait_for(page, lambda: not has_dot(page), 5)), 'pricken försvinner när svaren är sedda')
            page.reload()
            page.wait_for_selector('[data-testid="tab-library"]')
            page.wait_for_timeout(800)
            check(not has_dot(page), 'pricken kommer inte tillbaka efter omstart (wishesSeen sparas)')

            # --- Gick inte: Försök igen ---
            claude_sets(reply["id"], status="fel", svar="Bygget gick sönder tre gånger.")
            page.reload()
            page.wait_for_selector('[data-testid="tab-library"]')
            check(bool(wait_for(page, lambda: has_dot(page), 5)), 'pricken visas när något gick fel')
            page.locator('[data-testid="wish-button"]').click()
            page.wait_for_selector('[data-testid="wish-retry"]')
            check('Gick inte' in page.locator('[data-testid="wish"][data-status="fel"]').inner_text(), 'läget Gick inte syns')
            page.screenshot(path=os.path.join(args.out, "o4-gick-inte.png"))
            page.locator('[data-testid="wish-retry"]').click()
            check(bool(wait_for(page, lambda: wishes()[reply["id"]]["status"] == "skickad", 5)), 'Försök igen sätter skickad')
            check("svar" not in wishes()[reply["id"]], 'det gamla felet tas bort')
            check(started()[-1] == reply["id"], 'Claude startas igen')
            page.keyboard.press('Escape')

            # --- Fel som backend ska stoppa (Chrome skriver varje svar 400 i konsolen, de raderna stryks) ---
            mark = len(CONSOLE)
            status = page.evaluate("""async () => {
              const post = (command, args) => fetch('/api/' + command, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(args) }).then((r) => r.status);
              return [await post('wish_send', { text: '   ' }), await post('wish_send', { text: 'x'.repeat(20001) }),
                      await post('wish_retry', { id: '..\\\\koppling' }), await post('wish_send', { text: 'a', replyTo: '../x' })];
            }""")
            check(all(code >= 400 for code in status), f'tom text, för lång text och konstiga id stoppas: {status}')
            CONSOLE[mark:] = [line for line in CONSOLE[mark:] if 'Failed to load resource' not in line]

            # --- I läsaren ---
            page.set_input_files('[data-testid="file-input"]', [os.path.join(args.books, "test.pdf")])
            check(wait_for(page, lambda: page.locator('[data-testid="book"]').count() == 1, 20), 'boken lades till')
            open_book(page, 'Testbok i PDF')
            page.wait_for_selector('.pdf-spread .pdf-page canvas')
            check(page.locator('[data-testid="wish-button"]').count() == 1, 'knappen Önskemål finns i läsaren')
            page.locator('[data-testid="search-button"]').click()
            page.wait_for_selector('[data-testid="search-input"]')
            page.locator('[data-testid="search-input"]').press_sequentially('h')
            press_o(page)
            page.wait_for_timeout(300)
            check(page.locator('[data-testid="wish-dialog"]').count() == 0
                  and page.locator('[data-testid="search-input"]').input_value() == 'hö', 'ö i sökfältet skriver bara ett ö')
            page.keyboard.press('Escape')
            page.wait_for_timeout(300)
            page.mouse.click(640, 300)
            page.wait_for_timeout(300)
            if page.locator('[data-testid="wish-dialog"]').count() == 0:
                press_o(page, upper=True)
            check(bool(wait_for(page, lambda: page.locator('[data-testid="wish-dialog"]').count() == 1, 3)), 'Ö öppnar rutan i läsaren')
            check(page.locator('[data-testid="wish"]').count() == 3, 'rutan i läsaren visar alla tre önskemålen')
            page.screenshot(path=os.path.join(args.out, "o5-lasaren.png"))
            page.keyboard.press('Escape')
            browser.close()
    finally:
        server.stop()

    errors = [line for line in CONSOLE if not any(known in line for known in KNOWN)]
    check(not errors, f'inga fel i konsolen: {errors[:5]}')
    print()
    print("Inga fel" if not FAILURES else f"{len(FAILURES)} fel")
    return 1 if FAILURES else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dictionary", required=True)
    parser.add_argument("--books", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--port", type=int, default=8972)
    parser.add_argument("--windows", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    sys.exit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
