"""Provar tools/onskemal/kor.py med en låtsas-Claude, utan git och utan riktiga anrop.

  python tools/onskemal/test_kor.py

Låtsas-Claude (fake_claude nedan) väljer svar efter önskemålets text: FRÅGA ger en fråga, FEL ett fel,
SOV en körning som aldrig blir klar. Varje anrop skrivs i anrop.jsonl i provmappen, med argumenten och prompten.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
KOR = os.path.join(HERE, "kor.py")

FAKE = textwrap.dedent('''
    import json, os, sys, time
    prompt = sys.stdin.buffer.read().decode("utf-8")
    args = sys.argv[1:]
    folder = os.environ["FAKE_DIR"]
    with open(os.path.join(folder, "anrop.jsonl"), "a", encoding="utf-8") as file:
        file.write(json.dumps({"args": args, "prompt": prompt}, ensure_ascii=False) + "\\n")
    session = args[args.index("--resume") + 1] if "--resume" in args else None
    if session == "borta":
        sys.stderr.write("No conversation found with session ID: borta\\n")
        sys.exit(1)
    count = sum(1 for _ in open(os.path.join(folder, "anrop.jsonl"), encoding="utf-8"))
    new_session = session or f"session-{count}"
    wish = prompt.split("<<<")[-1].split(">>>")[0].strip()
    if "SOV" in wish:
        time.sleep(60)
    if "UTLOGGAD" in wish:
        print(json.dumps({"type": "result", "is_error": True, "session_id": new_session,
                          "result": "Failed to authenticate. API Error: 401 OAuth access token is invalid."}))
        sys.exit(1)
    if "FEL" in wish:
        print(json.dumps({"type": "result", "is_error": True, "result": "Det gick inte.", "session_id": new_session}))
        sys.exit(1)
    if "FRÅGA" in wish:
        result = "FRÅGA: Vilken knapp menar du?"
    else:
        result = f"Klart: {wish}"
    print(json.dumps({"type": "result", "is_error": False, "result": result, "session_id": new_session,
                      "total_cost_usd": 0.5}, ensure_ascii=False))
''')


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="onskemal-test-")
        self.inbox = os.path.join(self.folder, "Sensus önskemål")
        os.makedirs(self.inbox)
        self.fake = os.path.join(self.folder, "fake_claude.py")
        with open(self.fake, "w", encoding="utf-8") as file:
            file.write(FAKE)
        self.clock = 1_765_000_000_000

    def tearDown(self):
        def writable(function, path, _):
            os.chmod(path, stat.S_IWRITE)  # git gör sina objektfiler skrivskyddade
            function(path)
        shutil.rmtree(self.folder, onexc=writable)

    def wish(self, text, status="skickad", **extra):
        self.clock += 1000
        wid = str(self.clock)
        value = {"id": wid, "skapad": self.clock, "uppdaterad": self.clock, "status": status, "text": text,
                 "svar_pa": None, **extra}
        with open(os.path.join(self.inbox, f"{wid}.json"), "w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False)
        return wid

    def read(self, wid):
        with open(os.path.join(self.inbox, f"{wid}.json"), encoding="utf-8") as file:
            return json.load(file)

    def calls(self):
        path = os.path.join(self.folder, "anrop.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as file:
            return [json.loads(line) for line in file]

    def run_kor(self, *extra, timeout=60):
        env = dict(os.environ, FAKE_DIR=self.folder)
        done = subprocess.run([sys.executable, KOR, "--inkorg", self.inbox, "--ingen-git",
                               "--claude", json.dumps([sys.executable, self.fake]), *extra],
                              env=env, capture_output=True, text=True, timeout=timeout)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done


class KorTest(Base):
    def test_klar(self):
        wid = self.wish("Gör knappen större")
        self.run_kor()
        wish = self.read(wid)
        self.assertEqual(wish["status"], "klar")
        self.assertEqual(wish["svar"], "Klart: Gör knappen större")
        self.assertEqual(wish["session"], "session-1")
        self.assertEqual(wish["kostnad_usd"], 0.5)
        self.assertGreater(wish["uppdaterad"], wish["skapad"])
        call = self.calls()[0]
        self.assertIn("-p", call["args"])
        self.assertIn("--dangerously-skip-permissions", call["args"])
        self.assertNotIn("--resume", call["args"])
        self.assertIn("INSTRUKTION.md", call["prompt"])
        self.assertIn(f"Sensus-windows-onskemal-{wid}-setup.exe", call["prompt"])
        self.assertTrue(os.path.isfile(os.path.join(self.inbox, "logg", f"{wid}.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.inbox, ".kor.lock")), "låset ska släppas")

    def test_ordning(self):
        first = self.wish("Första")
        second = self.wish("Andra")
        self.run_kor()
        self.assertEqual([call["prompt"].split("<<<")[-1].split(">>>")[0].strip() for call in self.calls()],
                         ["Första", "Andra"])
        self.assertEqual(self.read(first)["status"], "klar")
        self.assertEqual(self.read(second)["status"], "klar")

    def test_bara_skickade(self):
        done = self.wish("Redan klar", status="klar", svar="Klart.")
        question = self.wish("Öppen fråga", status="fråga", svar="Vilken?")
        self.run_kor()
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read(done)["status"], "klar")
        self.assertEqual(self.read(question)["status"], "fråga")

    def test_fraga_och_svar(self):
        wid = self.wish("FRÅGA om knappen")
        self.run_kor()
        wish = self.read(wid)
        self.assertEqual(wish["status"], "fråga")
        self.assertEqual(wish["svar"], "Vilken knapp menar du?")
        # Appen sparar svaret och sätter frågan till besvarad (wish_send).
        wish["status"] = "besvarad"
        with open(os.path.join(self.inbox, f"{wid}.json"), "w", encoding="utf-8") as file:
            json.dump(wish, file, ensure_ascii=False)
        reply = self.wish("Den i läsaren", svar_pa=wid)
        self.run_kor()
        call = self.calls()[-1]
        self.assertEqual(call["args"][call["args"].index("--resume") + 1], "session-1")
        self.assertIn("FRÅGA om knappen", call["prompt"])
        self.assertIn("Vilken knapp menar du?", call["prompt"])
        self.assertIn("Den i läsaren", call["prompt"])
        self.assertIn(f"Sensus-windows-onskemal-{reply}-setup.exe", call["prompt"])
        self.assertEqual(self.read(reply)["status"], "klar")
        self.assertEqual(self.read(reply)["session"], "session-1")
        self.assertEqual(self.read(wid)["status"], "besvarad")

    def test_sessionen_borta(self):
        original = self.wish("Gammalt", status="besvarad", svar="Vilken?", session="borta")
        reply = self.wish("Den blå", svar_pa=original)
        self.run_kor()
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertIn("--resume", calls[0]["args"])
        self.assertNotIn("--resume", calls[1]["args"])
        self.assertIn("Gammalt", calls[1]["prompt"], "utan sessionen ska prompten ha hela sammanhanget")
        self.assertEqual(self.read(reply)["status"], "klar")

    def test_fel(self):
        wid = self.wish("FEL i allt")
        self.run_kor()
        wish = self.read(wid)
        self.assertEqual(wish["status"], "fel")
        self.assertEqual(wish["svar"], "Det gick inte.")

    def test_utloggad(self):
        wid = self.wish("UTLOGGAD")
        self.run_kor()
        wish = self.read(wid)
        self.assertEqual(wish["status"], "fel")
        self.assertIn("inte inloggat", wish["svar"])
        self.assertIn("Försök igen", wish["svar"])

    def test_tidsgrans(self):
        wid = self.wish("SOV länge")
        start = time.time()
        self.run_kor("--tidsgrans", "3")
        self.assertLess(time.time() - start, 30)
        wish = self.read(wid)
        self.assertEqual(wish["status"], "fel")
        self.assertIn("stoppades", wish["svar"])

    def test_las_hos_levande_process(self):
        wid = self.wish("Väntar")
        with open(os.path.join(self.inbox, ".kor.lock"), "w", encoding="utf-8") as file:
            file.write(str(os.getpid()))
        self.run_kor()
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read(wid)["status"], "skickad")
        self.assertTrue(os.path.exists(os.path.join(self.inbox, ".kor.lock")), "någon annans lås får inte tas bort")

    def test_las_efter_dod_process(self):
        wid = self.wish("Tas ändå")
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        with open(os.path.join(self.inbox, ".kor.lock"), "w", encoding="utf-8") as file:
            file.write(str(dead.pid))
        self.run_kor()
        self.assertEqual(self.read(wid)["status"], "klar")
        self.assertFalse(os.path.exists(os.path.join(self.inbox, ".kor.lock")))

    def test_avbruten_korning(self):
        stale = self.wish("Avbröts", status="pågår")
        fresh = self.wish("Ny")
        self.run_kor()
        self.assertEqual(self.read(stale)["status"], "fel")
        self.assertIn("Försök igen", self.read(stale)["svar"])
        self.assertEqual(self.read(fresh)["status"], "klar")
        self.assertEqual(len(self.calls()), 1)

    def test_andra_filer(self):
        with open(os.path.join(self.inbox, "koppling.json"), "w", encoding="utf-8") as file:
            json.dump({"python": "python", "skript": "x"}, file)
        with open(os.path.join(self.inbox, "123.json"), "w", encoding="utf-8") as file:
            file.write("inte json")
        with open(os.path.join(self.inbox, "456.json"), "w", encoding="utf-8") as file:
            json.dump({"id": "999", "status": "skickad", "text": "fel id"}, file)
        wid = self.wish("Riktigt")
        self.run_kor()
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.read(wid)["status"], "klar")


class GitTest(Base):
    """kor.py i en egen arbetskopia med en egen origin (ett tomt repo i provmappen), aldrig i det riktiga."""

    def setUp(self):
        super().setUp()
        self.origin = os.path.join(self.folder, "origin.git")
        self.repo = os.path.join(self.folder, "arbete")
        self.git_in(self.folder, "init", "--quiet", "--bare", "--initial-branch=main", self.origin)
        self.git_in(self.folder, "clone", "--quiet", self.origin, self.repo)
        for key, value in (("user.name", "Prov"), ("user.email", "prov@example.invalid"), ("core.autocrlf", "false")):
            self.git_in(self.repo, "config", key, value)
        os.makedirs(os.path.join(self.repo, "tools", "onskemal"))
        with open(KOR, encoding="utf-8") as source, \
                open(os.path.join(self.repo, "tools", "onskemal", "kor.py"), "w", encoding="utf-8") as target:
            target.write(source.read())
        with open(os.path.join(self.repo, "bok.txt"), "w", encoding="utf-8") as file:
            file.write("ett\n")
        self.git_in(self.repo, "add", "tools/onskemal/kor.py", "bok.txt")
        self.git_in(self.repo, "commit", "--quiet", "-m", "start")
        self.git_in(self.repo, "push", "--quiet", "origin", "HEAD:main")

    def git_in(self, cwd, *args):
        done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def run_git_kor(self):
        env = dict(os.environ, FAKE_DIR=self.folder)
        done = subprocess.run([sys.executable, os.path.join(self.repo, "tools", "onskemal", "kor.py"),
                               "--inkorg", self.inbox, "--claude", json.dumps([sys.executable, self.fake])],
                              env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_grenar(self):
        first = self.wish("FRÅGA om färgen")
        self.run_git_kor()
        self.assertEqual(self.git_in(self.repo, "branch", "--show-current"), f"onskemal-{first}")
        self.assertEqual(self.read(first)["gren"], f"onskemal-{first}")
        self.assertEqual(self.read(first)["status"], "fråga")
        # Någon annan har lagt till något i main sedan dess.
        other = os.path.join(self.folder, "annan")
        self.git_in(self.folder, "clone", "--quiet", self.origin, other)
        for key, value in (("user.name", "Prov"), ("user.email", "prov@example.invalid")):
            self.git_in(other, "config", key, value)
        with open(os.path.join(other, "ny.txt"), "w", encoding="utf-8") as file:
            file.write("ny\n")
        self.git_in(other, "add", "ny.txt")
        self.git_in(other, "commit", "--quiet", "-m", "ny")
        self.git_in(other, "push", "--quiet", "origin", "HEAD:main")
        # Rester från ett avbrutet arbete på första grenen.
        with open(os.path.join(self.repo, "bok.txt"), "a", encoding="utf-8") as file:
            file.write("halvfärdigt\n")
        second = self.wish("Ett nytt önskemål")
        self.run_git_kor()
        self.assertEqual(self.git_in(self.repo, "branch", "--show-current"), f"onskemal-{second}")
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "ny.txt")), "ny gren ska utgå från origin/main")
        self.assertEqual(self.git_in(self.repo, "log", "-1", "--format=%s", f"onskemal-{first}"),
                         "Rester från ett avbrutet önskemål")
        self.assertEqual(self.git_in(self.repo, "status", "--porcelain"), "")
        # Svaret på frågan fortsätter i första grenen.
        original = self.read(first)
        original["status"] = "besvarad"
        with open(os.path.join(self.inbox, f"{first}.json"), "w", encoding="utf-8") as file:
            json.dump(original, file, ensure_ascii=False)
        reply = self.wish("Blå", svar_pa=first)
        self.run_git_kor()
        self.assertEqual(self.git_in(self.repo, "branch", "--show-current"), f"onskemal-{first}")
        self.assertEqual(self.read(reply)["gren"], f"onskemal-{first}")
        with open(os.path.join(self.repo, "bok.txt"), encoding="utf-8") as file:
            self.assertIn("halvfärdigt", file.read())

    def test_osparat_pa_main(self):
        with open(os.path.join(self.repo, "bok.txt"), "a", encoding="utf-8") as file:
            file.write("osparat\n")
        wid = self.wish("Något")
        self.run_git_kor()
        wish = self.read(wid)
        self.assertEqual(wish["status"], "fel")
        self.assertIn("osparade ändringar på main", wish["svar"])
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.git_in(self.repo, "branch", "--show-current"), "main")


if __name__ == "__main__":
    unittest.main(verbosity=2)
