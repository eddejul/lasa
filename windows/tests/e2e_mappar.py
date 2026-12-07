"""Provkör indelningssystemet (mappar, önskemål 2026-12-07) i Chrome (huvudlöst) mot dev/server.py.

  python windows/tests/e2e_mappar.py --dictionary <lasa-ordbok.sqlite> --books <testböcker> --out <mapp>
      [--port 8980]

Edvin ville kunna dela upp böckerna efter kurs (Reta30, Personligt) och undermappar (DK1, Uppgift 1).
Testet startar själv dev/server.py och provar:
* Första starten: Alla böcker är valt, sidopanelen visar Mappar-rubriken, Ny mapp-knappen.
* Skapa Reta30 (rotmapp), sedan DK1 som undermapp, sedan Uppgift 1 under DK1 (tre nivåer).
* Lägg till en bok när Uppgift 1 är vald: boken hamnar i mappen.
* Lägg till en bok när Alla böcker är valt: boken hamnar i roten.
* Alla böcker visar bägge, Reta30 räknas till 1 bok (via undermappar), Uppgift 1 räknas till 1 bok direkt.
* Flytta boken ur mappen till Alla böcker, kontrollera att den försvunnit ur mappen.
* Byt namn på DK1 till DK2.
* Flytta DK2 till roten.
* Ta bort DK2: Uppgift 1 (dess undermapp) flyttas till roten, inte försvinner.
* Ta bort Reta30: Uppgift 1 flyttas också upp, inget försvinner.
"""

import argparse
import os
import re
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
FAILURES = []
CONSOLE = []
KNOWN = ("can escape its sandboxing", "XML parsing error: OEBPS/nav.xhtml", "favicon", "status of 404")


def check(condition, message):
    print(("ok   " if condition else "FEL  ") + message, flush=True)
    if not condition:
        FAILURES.append(message)


class Server:
    """dev/server.py som egen process. Stoppas på sitt eget PID, aldrig på namn (regel 25)."""

    def __init__(self, script, dictionary, data, port, log):
        self.url = f"http://127.0.0.1:{port}/"
        self.log = open(log, "a", encoding="utf-8")
        self.process = subprocess.Popen([sys.executable, script, "--dictionary", dictionary, "--data", data,
                                         "--port", str(port)], stdout=self.log, stderr=self.log)
        print(f"server PID {self.process.pid} på port {port}", flush=True)
        for _ in range(100):
            try:
                urllib.request.urlopen(self.url, timeout=1).read()
                return
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        raise RuntimeError("servern startade inte")

    def stop(self):
        self.process.terminate()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()
        self.log.close()


def wait_for(page, predicate, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            value = predicate()
            if value:
                return value
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(80)
    return None


def answer_prompt(page, text):
    """promptDialog har ett textfält. Text None betyder Avbryt."""
    page.wait_for_selector('.dialog-backdrop, .modal-backdrop', state='visible')
    page.wait_for_selector('.modal-backdrop input.text-input')
    page.locator('.modal-backdrop input.text-input').fill(text)
    page.locator('.modal-backdrop .button.primary').click()


def choose(page, value):
    """choiceDialog: klicka valet med data-choice = value."""
    page.wait_for_selector('[data-testid="choice-dialog"]')
    page.locator(f'[data-testid="choice-dialog"] [data-choice="{value}"]').click()


def confirm(page, confirm_label='Ta bort'):
    """confirmDialog: klicka primary- eller danger-knappen."""
    page.wait_for_selector('.modal-backdrop .dialog')
    page.locator('.modal-backdrop .dialog .button', has_text=confirm_label).click()


def tree_row(page, name):
    """Hitta raden i trädet med exakt namn name (på .folder-name-spannen i raden)."""
    return page.locator('[data-testid="folder-tree-row"]').filter(
        has=page.locator('.folder-name', has_text=re.compile('^' + re.escape(name) + '$'))).first


def select_folder(page, name_or_empty):
    """Klicka Alla böcker eller en mapp med namnet name_or_empty i trädet."""
    if name_or_empty == '':
        page.locator('[data-testid="folder-root"]').click()
    else:
        tree_row(page, name_or_empty).click()
    page.wait_for_timeout(100)


def library_title(page):
    return page.locator('[data-testid="library-title"]').inner_text().strip()


def run(args):
    data = os.path.join(args.out, "data-mappar")
    os.makedirs(data, exist_ok=False)
    script = os.path.join(os.path.abspath(args.windows), "dev", "server.py")
    server = Server(script, args.dictionary, data, args.port, os.path.join(args.out, "server.log"))
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            # Edvins fönster: 1920 x 1080 i 150 procent (regel 152).
            context = browser.new_context(viewport={"width": 1278, "height": 720}, device_scale_factor=1.5)
            page = context.new_page()
            page.on("console", lambda m: CONSOLE.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda e: CONSOLE.append(f"pageerror: {e}"))
            page.goto(server.url)
            page.wait_for_selector('[data-testid="tab-library"]')

            # --- Första starten: sidopanelen finns, Alla böcker är valt ---
            check(page.locator('[data-testid="library-sidebar"]').count() == 1, 'sidopanelen visas')
            check(page.locator('[data-testid="folder-root"]').count() == 1, 'Alla böcker finns i trädet')
            check('Alla böcker' in library_title(page), f'rubriken är Alla böcker ({library_title(page)})')
            check(page.locator('[data-testid="new-folder-root"]').count() == 1, 'knappen Ny mapp finns')
            check(page.locator('[data-testid="rename-folder"]').count() == 0, 'Byt namn visas bara när en mapp är vald')
            page.screenshot(path=os.path.join(args.out, "m1-tom-sidopanel.png"))

            # --- Skapa Reta30 i roten ---
            page.locator('[data-testid="new-folder-root"]').click()
            answer_prompt(page, 'Reta30')
            check(bool(wait_for(page, lambda: library_title(page) == 'Reta30', 5)),
                  f'Reta30 valdes när mappen skapades ({library_title(page)})')
            check(page.locator('[data-testid="folder-tree-row"]').count() == 1, 'Reta30 finns i trädet')
            check(page.locator('[data-testid="new-subfolder"]').count() == 1, 'Ny undermapp visas när en mapp är vald')

            # --- Skapa DK1 som undermapp till Reta30 ---
            page.locator('[data-testid="new-subfolder"]').click()
            answer_prompt(page, 'DK1')
            check(bool(wait_for(page, lambda: library_title(page) == 'Reta30 · DK1', 5)),
                  f'DK1 valdes, sökvägen är Reta30 · DK1 ({library_title(page)})')
            check(page.locator('[data-testid="folder-tree-row"]').count() == 2, 'trädet har Reta30 och DK1')

            # --- Skapa Uppgift 1 under DK1 (tre nivåer) ---
            page.locator('[data-testid="new-subfolder"]').click()
            answer_prompt(page, 'Uppgift 1')
            check(bool(wait_for(page, lambda: library_title(page) == 'Reta30 · DK1 · Uppgift 1', 5)),
                  f'tre nivåer djupt ({library_title(page)})')
            page.screenshot(path=os.path.join(args.out, "m2-tre-nivaer.png"))

            # --- Lägg till en bok när Uppgift 1 är vald: boken hamnar i mappen ---
            check(page.locator('[data-testid="add-here"]').count() == 1, 'knappen Lägg till i den här mappen finns')
            with page.expect_file_chooser() as chooser_info:
                page.locator('[data-testid="add-here"]').click()
            chooser_info.value.set_files(os.path.join(args.books, "test.pdf"))
            check(bool(wait_for(page, lambda: page.locator('[data-testid="book"]').count() == 1, 20)), 'boken lades till')
            folder_attr = page.locator('[data-testid="book"]').first.get_attribute('data-folder')
            check(bool(folder_attr), f'boken har en mapp (data-folder: {folder_attr!r})')

            # --- Alla böcker visar boken, Reta30 räknas till 1 bok via undermappar ---
            select_folder(page, '')
            check(bool(wait_for(page, lambda: page.locator('[data-testid="book"]').count() == 1, 3)),
                  'Alla böcker visar bägge (den enda just nu)')
            select_folder(page, 'Reta30')
            check(page.locator('[data-testid="book"]').count() == 0, 'Reta30 direkt har inga egna böcker')
            check(page.locator('[data-testid="folder-card"]').count() == 1, 'Reta30 visar DK1 som undermapp')
            card_count = page.locator('[data-testid="folder-card"]').first.inner_text()
            check('1 bok' in card_count, f'DK1-kortet räknar 1 bok (via undermappar) ({card_count})')

            # --- Lägg till en bok när Alla böcker är valt: boken hamnar i roten ---
            select_folder(page, '')
            with page.expect_file_chooser() as chooser_info:
                page.locator('[data-testid="add-books"]').click()
            chooser_info.value.set_files(os.path.join(args.books, "test.epub"))
            check(bool(wait_for(page, lambda: page.locator('[data-testid="book"]').count() == 2, 20)), 'EPUB lades till')
            # Hitta EPUB-boken
            epub = page.locator('[data-testid="book"]').filter(has=page.locator('.book-format', has_text='EPUB')).first
            check(epub.get_attribute('data-folder') == '', 'EPUB hamnade i roten')
            page.screenshot(path=os.path.join(args.out, "m3-bocker-i-mappar.png"))

            # --- Flytta boken ur Uppgift 1 till Alla böcker ---
            select_folder(page, 'Uppgift 1')
            check(page.locator('[data-testid="book"]').count() == 1, 'Uppgift 1 har en bok')
            page.locator('[data-testid="move-book"]').click()
            # Första choice är 'Alla böcker (ingen mapp)' med value=''
            choose(page, '')
            check(bool(wait_for(page, lambda: page.locator('[data-testid="book"]').count() == 0, 5)),
                  'boken flyttades ur Uppgift 1')
            select_folder(page, '')
            check(page.locator('[data-testid="book"]').count() == 2, 'Alla böcker har båda nu')

            # --- Byt namn på DK1 till DK2 ---
            select_folder(page, 'DK1')
            page.locator('[data-testid="rename-folder"]').click()
            answer_prompt(page, 'DK2')
            check(bool(wait_for(page, lambda: library_title(page) == 'Reta30 · DK2', 5)),
                  f'DK1 bytte namn till DK2 ({library_title(page)})')

            # --- Flytta DK2 till roten (bort från Reta30) ---
            page.locator('[data-testid="move-folder"]').click()
            # Första valet är 'Högst upp (Alla böcker)' med value=''
            choose(page, '')
            check(bool(wait_for(page, lambda: library_title(page) == 'DK2', 5)),
                  f'DK2 flyttades till roten ({library_title(page)})')

            # --- Ta bort DK2: Uppgift 1 ska följa upp, inte försvinna ---
            page.locator('[data-testid="delete-folder"]').click()
            confirm(page, 'Ta bort')
            check(bool(wait_for(page, lambda: page.locator('[data-testid="folder-tree-row"]').filter(
                                                           has=page.locator('.folder-name', has_text=re.compile('^DK2$'))).count() == 0, 5)),
                  'DK2 är borta ur trädet')
            check(page.locator('[data-testid="folder-tree-row"]').filter(has=page.locator('.folder-name', has_text=re.compile('^Uppgift 1$'))).count() == 1,
                  'Uppgift 1 finns kvar, nu i roten')

            # --- Ta bort Reta30: ska gå även när den har en underliggande mapp som följde med DK2:s flytt ---
            select_folder(page, 'Reta30')
            page.locator('[data-testid="delete-folder"]').click()
            confirm(page, 'Ta bort')
            check(bool(wait_for(page, lambda: page.locator('[data-testid="folder-tree-row"]').filter(
                                                           has=page.locator('.folder-name', has_text=re.compile('^Reta30$'))).count() == 0, 5)),
                  'Reta30 är borta ur trädet')
            check(page.locator('[data-testid="folder-tree-row"]').filter(has=page.locator('.folder-name', has_text=re.compile('^Uppgift 1$'))).count() == 1,
                  'Uppgift 1 finns kvar i roten efter att Reta30 tagits bort')
            check(page.locator('[data-testid="book"]').count() == 2, 'ingen bok försvann när mappar togs bort')

            # --- En lång omgång: ett namn med bara mellanslag ska inte skapa en mapp ---
            page.locator('[data-testid="new-folder-root"]').click()
            answer_prompt(page, '   ')
            page.wait_for_timeout(300)
            check(page.locator('[data-testid="folder-tree-row"]').filter(has=page.locator('.folder-name', has_text=re.compile('^Uppgift 1$'))).count() == 1
                  and page.locator('[data-testid="folder-tree-row"]').count() == 1,
                  'ett tomt namn skapar ingen mapp')

            page.screenshot(path=os.path.join(args.out, "m4-slut.png"))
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
    parser.add_argument("--port", type=int, default=8980)
    parser.add_argument("--windows", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    sys.exit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
