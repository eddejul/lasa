"""Provkör mushjul och pekplatta i Windows-appen (2026-12-07) i Chrome (huvudlöst) mot dev/server.py.

  python windows/tests/e2e_rullning.py --dictionary <lasa-ordbok.sqlite> --books <testböcker> --out <mapp>
      [--port 8971] [--windows <windows-mappen vars kod provas>]

Edvin: när pekplattan rullat ner till slutet av en PDF-sida hoppade Sensus till nästa sida, fast han bara
ville se slutet. Orsaken: rörelsen och pekplattans efterglidning fortsatte efter att sidan nått kanten, och
hjulhändelserna i kanten räknades som en bläddring. Nu bläddrar en rörelse högst en sida, och rörelsen som
rullade ner till slutet bläddrar inte.

Pekplattan simuleras med många små hjulhändelser tätt efter varandra (fingrarna) och sedan avtagande
(efterglidningen). Testet räknar bläddringarna genom att lyssna på läsarens next och prev.
* Sidbredd, en sida: en rörelse som rullar ner till slutet och fortsätter bläddrar inte, sidan står kvar i
  slutet. En ny rörelse i kanten bläddrar en sida, och efterglidningen rullar inte vidare på nya sidan.
  Uppåt överst på sidan bläddrar tillbaka till slutet av förra sidan.
* Hela sidan (sidan ryms): en lång rörelse bläddrar en sida, inte flera. Ett hack i hjulet bläddrar.
* EPUB: en lång rörelse bläddrar en sida, en ny rörelse en till.
Kör testet mot den gamla koden med --windows <gammal arbetskopia>/windows för att se felen.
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
    """dev/server.py som egen process. Stoppas på sitt eget PID, aldrig på namn."""

    def __init__(self, script, dictionary, data, port, log):
        self.url = f"http://127.0.0.1:{port}/"
        self.log = open(log, "a", encoding="utf-8")
        self.process = subprocess.Popen([sys.executable, script, "--dictionary", dictionary, "--data", data,
                                         "--port", str(port)], stdout=self.log, stderr=self.log)
        print(f"server PID {self.process.pid} på port {port}, kod {os.path.dirname(os.path.dirname(script))}", flush=True)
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
        page.wait_for_timeout(100)
    return None


COUNT_TURNS = """() => {
  const r = lasaTest.reader;
  if (r.countingTurns) return;
  r.countingTurns = true;
  window.turns = [];
  const next = r.next.bind(r);
  const prev = r.prev.bind(r);
  r.next = (...a) => { window.turns.push(1); return next(...a); };
  r.prev = (...a) => { window.turns.push(-1); return prev(...a); };
}"""

VIEW = """() => {
  const v = lasaTest.reader.spreadElement;
  return { top: Math.round(v.scrollTop), max: Math.round(v.scrollHeight - v.clientHeight), page: lasaTest.reader.current[0] };
}"""


def turns(page):
    return page.evaluate("window.turns.length")


def gesture(page, dy, fingers=12, step=40, glide=25, frame=16):
    """En rörelse på pekplattan: fingrarna (fingers händelser om step px) och sedan efterglidningen
    (glide händelser som avtar från step till 1 px). Alla med frame ms mellanrum."""
    sign = 1 if dy > 0 else -1
    for _ in range(fingers):
        page.mouse.wheel(0, sign * step)
        page.wait_for_timeout(frame)
    for i in range(glide):
        page.mouse.wheel(0, sign * max(1, round(step * (1 - (i + 1) / glide))))
        page.wait_for_timeout(frame)


def pause(page):
    # Längre än WHEEL_GAP (300 ms) i reader.js: nästa rörelse är en ny.
    page.wait_for_timeout(700)


def choose_view(page, testid):
    if not page.locator('[data-testid="fit-auto"]').is_visible():
        page.locator('[data-testid="zoom-button"]').click()
    page.locator(f'[data-testid="{testid}"]').click()
    page.wait_for_timeout(400)


def open_book(page, title):
    page.locator('.book-card').filter(has=page.locator('.book-title', has_text=re.compile('^' + re.escape(title) + '$'))) \
        .first.locator('.book-cover').click()


def run(args):
    data = os.path.join(args.out, "data-rullning")
    os.makedirs(data, exist_ok=False)
    script = os.path.join(os.path.abspath(args.windows), "dev", "server.py")
    server = Server(script, args.dictionary, data, args.port, os.path.join(args.out, "server.log"))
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
            page.set_input_files('[data-testid="file-input"]',
                                 [os.path.join(args.books, name) for name in ("test.pdf", "test.epub")])
            check(wait_for(page, lambda: page.locator('[data-testid="book"]').count() == 2, 20), 'böckerna lades till')

            # --- PDF, Sidbredd och en sida: sidan rullas ---
            open_book(page, 'Testbok i PDF')
            page.wait_for_selector('.pdf-spread .pdf-page canvas')
            choose_view(page, 'fit-width')
            choose_view(page, 'spread-one')
            page.keyboard.press('Escape')
            page.wait_for_timeout(500)
            page.evaluate(COUNT_TURNS)
            view = page.evaluate(VIEW)
            check(page.locator('.pdf-spread.scroll').count() == 1 and view["max"] > 600,
                  f'Sidbredd: sidan är högre än fönstret och rullas: {view}')
            page.mouse.move(640, 300)

            # En rörelse som når slutet av sidan och fortsätter (med efterglidning).
            gesture(page, 1, fingers=40, step=60, glide=40)
            page.wait_for_timeout(500)
            view = page.evaluate(VIEW)
            check(turns(page) == 0, f'rörelsen som rullar ner till slutet bläddrar inte: {turns(page)} bläddringar')
            check(view["page"] == 0 and view["top"] >= view["max"] - 3, f'sidan står kvar i slutet: {view}')
            page.screenshot(path=os.path.join(args.out, "r1-slutet-av-sidan.png"))

            # Ett litet ryck i kanten (under 100 px) bläddrar inte heller.
            pause(page)
            gesture(page, 1, fingers=2, step=30, glide=0)
            page.wait_for_timeout(400)
            check(turns(page) == 0, f'ett litet ryck i kanten bläddrar inte: {turns(page)} bläddringar')

            # En ny rörelse i kanten bläddrar en sida, och efterglidningen rullar inte nya sidan.
            pause(page)
            gesture(page, 1, fingers=12, step=40, glide=30)
            page.wait_for_timeout(600)
            view = page.evaluate(VIEW)
            check(turns(page) == 1, f'en ny rörelse i kanten bläddrar en sida: {turns(page)} bläddringar')
            check(view["page"] == 1 and view["top"] <= 3, f'nästa sida visas från början och rullar inte vidare: {view}')
            page.screenshot(path=os.path.join(args.out, "r2-nasta-sida.png"))

            # Uppåt överst på sidan: tillbaka till slutet av förra sidan.
            pause(page)
            gesture(page, -1, fingers=12, step=40, glide=30)
            page.wait_for_timeout(600)
            view = page.evaluate(VIEW)
            check(turns(page) == 2 and view["page"] == 0 and view["top"] >= view["max"] - 3,
                  f'uppåt överst bläddrar tillbaka till slutet av förra sidan: {turns(page)} bläddringar, {view}')

            # Rullar man uppåt mitt på sidan och sedan nedåt hela vägen i en rörelse bläddrar den inte.
            pause(page)
            gesture(page, -1, fingers=6, step=60, glide=0)
            page.wait_for_timeout(150)
            gesture(page, 1, fingers=20, step=60, glide=30)
            page.wait_for_timeout(500)
            view = page.evaluate(VIEW)
            check(turns(page) == 2 and view["page"] == 0, f'upp och ned i samma rörelse bläddrar inte: {turns(page)}, {view}')

            # --- PDF, Hela sidan: sidan ryms, hjulet bläddrar ---
            choose_view(page, 'fit-page')
            choose_view(page, 'spread-auto')
            page.keyboard.press('Escape')
            page.wait_for_timeout(500)
            page.keyboard.press('Home')
            page.wait_for_timeout(500)
            check(page.locator('.pdf-spread.scroll').count() == 0, 'Hela sidan: sidan rullas inte')
            before = turns(page)
            gesture(page, 1, fingers=50, step=40, glide=40)
            page.wait_for_timeout(600)
            check(turns(page) - before == 1, f'Hela sidan: en lång rörelse bläddrar en sida, inte flera: {turns(page) - before}')
            pause(page)
            before = turns(page)
            page.mouse.wheel(0, 100)
            page.wait_for_timeout(500)
            check(turns(page) - before == 1, f'Hela sidan: ett hack i hjulet bläddrar: {turns(page) - before}')
            page.screenshot(path=os.path.join(args.out, "r3-hela-sidan.png"))

            # --- EPUB ---
            page.locator('.toolbar-button', has_text='Bibliotek').click()
            page.wait_for_selector('[data-testid="book"]')
            open_book(page, 'Testbok för Läsa')
            check(wait_for(page, lambda: page.evaluate("!!lasaTest.reader.view?.renderer"), 20), 'EPUB öppnas')
            page.wait_for_timeout(1500)
            page.evaluate(COUNT_TURNS)
            page.mouse.move(640, 300)
            gesture(page, 1, fingers=50, step=40, glide=40)
            page.wait_for_timeout(800)
            check(turns(page) == 1, f'EPUB: en lång rörelse bläddrar en sida: {turns(page)}')
            pause(page)
            gesture(page, 1, fingers=12, step=40, glide=20)
            page.wait_for_timeout(800)
            check(turns(page) == 2, f'EPUB: en ny rörelse bläddrar en till: {turns(page)}')
            page.screenshot(path=os.path.join(args.out, "r4-epub.png"))

            bad = [line for line in CONSOLE if not any(k in line for k in KNOWN)]
            check(not bad, f'konsolen är tom: {bad[:5]}')
            browser.close()
    finally:
        server.stop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dictionary", required=True)
    parser.add_argument("--books", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--port", type=int, default=8971)
    parser.add_argument("--windows", default=os.path.join(HERE, ".."))
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)
    run(args)
    print(f"\n{len(FAILURES)} fel" if FAILURES else "\nalla kontroller gick igenom", flush=True)
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
