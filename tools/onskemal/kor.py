"""Kör Edvins önskemål från Sensus med Claude Code, ett i taget (Edvin 7 dec 2026).

Sensus för Windows (knappen Önskemål, windows/src/js/wishes.js) sparar varje önskemål som <id>.json i
Dokument\\Sensus önskemål och startar det här skriptet med --inkorg <mappen>, enligt koppling.json i samma
mapp (Rust-delens wish_send). Skriptet

1. tar ett lås (.kor.lock med PID), så att bara en körning pågår. Kör en redan avslutas den här direkt,
   eftersom den som kör tar de nya önskemålen när den är klar med det förra,
2. tar det äldsta önskemålet med status skickad och sätter pågår,
3. gör arbetskopian (repot som skriptet ligger i) redo: hämtar origin, sparar rester från ett avbrutet
   önskemål som en commit på dess egen gren och byter till grenen onskemal-<id> från origin/main. Ett svar
   på Claudes fråga fortsätter i samma gren och samma Claude-session,
4. kör Claude Code utan fönster (claude -p) med instruktionen i tools/onskemal/INSTRUKTION.md,
5. skriver svaret i önskemålets fil: klar, fråga (svaret börjar med FRÅGA:) eller fel.

Loggen per önskemål ligger i logg/<id>.txt i inkorgen, skriptets egen logg i logg/kor.txt.

  python tools/onskemal/kor.py --inkorg "<Dokument>\\Sensus önskemål" [--claude '["program", "arg"]']
      [--ingen-git] [--tidsgrans 10800]

--claude och --ingen-git är till för testet (tools/onskemal/test_kor.py).
"""

import argparse
import ctypes
import datetime
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
CREATE_NO_WINDOW = 0x0800_0000
LOCK = ".kor.lock"
LOG = None


def now_ms():
    return int(time.time() * 1000)


def log(message):
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"{stamp} {message}"
    try:
        with open(LOG, "a", encoding="utf-8") as file:
            file.write(line + "\n")
    except OSError:
        pass


def read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as file:
            value = json.load(file)
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def write_json(path, value):
    """Atomiskt: en tillfällig fil som byter namn. Sensus kan läsa filen samtidigt, så bytet provas några gånger."""
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
    for attempt in range(20):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            time.sleep(0.1 * (attempt + 1))
    os.replace(temporary, path)


def update(path, **fields):
    wish = read_json(path) or {}
    wish.update(fields)
    wish["uppdaterad"] = now_ms()
    write_json(path, wish)
    return wish


def is_wish_file(name):
    return name.endswith(".json") and name[:-5].isascii() and name[:-5].isdigit()


def wishes(inbox):
    result = []
    for name in os.listdir(inbox):
        if is_wish_file(name):
            wish = read_json(os.path.join(inbox, name))
            if wish and str(wish.get("id")) == name[:-5]:
                result.append(wish)
    result.sort(key=lambda wish: int(wish.get("skapad") or 0))
    return result


def next_wish(inbox):
    return next((wish for wish in wishes(inbox) if wish.get("status") == "skickad"), None)


# Låset

def pid_alive(pid):
    if pid <= 0:
        return False
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def take_lock(inbox):
    path = os.path.join(inbox, LOCK)
    for _ in range(3):
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                with open(path, encoding="utf-8") as file:
                    pid = int(file.read().strip() or 0)
            except (OSError, ValueError):
                pid = 0
            if pid and pid != os.getpid() and pid_alive(pid):
                return False
            try:
                os.remove(path)
            except OSError:
                time.sleep(0.2)
            continue
        os.write(descriptor, str(os.getpid()).encode("ascii"))
        os.close(descriptor)
        return True
    return False


def release_lock(inbox):
    path = os.path.join(inbox, LOCK)
    try:
        with open(path, encoding="utf-8") as file:
            mine = file.read().strip() == str(os.getpid())
        if mine:
            os.remove(path)
    except OSError:
        pass


# Arbetskopian

def git(*args, check=True):
    done = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=CREATE_NO_WINDOW)
    if check and done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {(done.stderr or done.stdout).strip()[:400]}")
    return done.stdout


def prepare(wid, branch):
    """Grenen att arbeta i. Ett svar på en fråga (branch satt) fortsätter i samma gren."""
    git("fetch", "origin", "--quiet")
    current = git("branch", "--show-current").strip()
    if git("status", "--porcelain").strip():
        if current in ("", "main"):
            raise RuntimeError("arbetskopian har osparade ändringar på main, och dem rör skriptet inte")
        # Arbetskopian används bara av det här skriptet, så allt i den hör till förra önskemålet.
        git("add", "-A")
        git("commit", "--quiet", "-m", "Rester från ett avbrutet önskemål")
        log(f"sparade rester på {current}")
    if branch and git("branch", "--list", branch).strip():
        git("checkout", "--quiet", branch)
        return branch
    branch = f"onskemal-{wid}"
    git("checkout", "--quiet", "-B", branch, "origin/main")
    return branch


# Claude

def claude_program(override):
    if override:
        return json.loads(override)
    found = shutil.which("claude")
    if not found:
        fallback = os.path.join(os.environ.get("APPDATA", ""), "npm", "claude.cmd")
        found = fallback if os.path.isfile(fallback) else None
    if not found:
        raise RuntimeError("Claude Code finns inte på datorn (programmet claude hittades inte)")
    # claude.cmd från npm startar ett vanligt program. Det startas direkt, så att inget passerar cmd.exe.
    if found.lower().endswith(".cmd"):
        program = os.path.join(os.path.dirname(found), "node_modules", "@anthropic-ai", "claude-code", "bin", "claude.exe")
        if os.path.isfile(program):
            return [program]
    return [found]


def kill_tree(pid):
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, creationflags=CREATE_NO_WINDOW)


def run_claude(program, prompt, session, logfile, limit):
    """Ger (returkod, JSON-svaret eller None). Prompten går in på stdin."""
    command = [*program, "-p", "--output-format", "json", "--dangerously-skip-permissions"]
    if session:
        command += ["--resume", session]
    with open(logfile, "a", encoding="utf-8") as errors:
        errors.write(f"\n--- {datetime.datetime.now():%Y-%m-%d %H:%M:%S} {' '.join(command[1:])}\n")
        errors.flush()
        process = subprocess.Popen(command, cwd=REPO, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                                   creationflags=CREATE_NO_WINDOW)
        try:
            out, _ = process.communicate(prompt.encode("utf-8"), timeout=limit)
        except subprocess.TimeoutExpired:
            kill_tree(process.pid)
            out, _ = process.communicate()
            errors.write(f"stoppad efter {limit} sekunder\n")
            return None, None
        text = out.decode("utf-8", "replace")
        errors.write(text[-20000:] + "\n")
    try:
        return process.returncode, json.loads(text)
    except ValueError:
        return process.returncode, None


LOGGED_OUT = ("Claude Code på datorn är inte inloggat, så önskemålet kunde inte göras. Be Claude i "
              "desktopappen logga in Claude Code igen, och tryck sedan Försök igen här.")


def explain_error(text, logfile):
    """Felet som Edvin ser. Ett inloggningsfel blir en mening om vad han kan göra. Loggen läses bara när
    Claude inte gav något svar alls (då står felet där)."""
    seen = text
    if not seen:
        try:
            with open(logfile, encoding="utf-8", errors="replace") as file:
                seen = file.read()[-2000:]
        except OSError:
            seen = ""
    seen = seen.lower()
    markers = ("failed to authenticate", "oauth access token is invalid", "invalid api key", "run /login",
               "not logged in")
    if any(marker in seen for marker in markers):
        return LOGGED_OUT
    return text[:2000]


def when(millis):
    return datetime.datetime.fromtimestamp(int(millis) / 1000).strftime("%Y-%m-%d %H:%M")


def prompt_for(wish, original, branch):
    wid = str(wish["id"])
    target = str(original["id"]) if original else wid
    setup = f"Sensus-windows-onskemal-{wid}-setup.exe"
    lines = [
        "Du kör som Sensus önskemålsagent, utan fönster och utan någon som kan svara medan du arbetar.",
        "Läs först tools/onskemal/INSTRUKTION.md i den här arbetskopian och följ den.",
        "",
    ]
    if original:
        lines += [
            f"Edvin svarar på din fråga om önskemålet {target} (skickat {when(original.get('skapad', 0))}).",
            "Önskemålet:", "<<<", str(original.get("text", "")), ">>>",
            "Din fråga:", "<<<", str(original.get("svar", "")), ">>>",
            "Edvins svar:", "<<<", str(wish.get("text", "")), ">>>",
        ]
    else:
        lines += [f"Önskemål {wid}, skickat {when(wish.get('skapad', 0))}:", "<<<", str(wish.get("text", "")), ">>>"]
    lines += [
        "",
        f"Arbetskopia: {REPO}, gren {branch or '(ingen git i provet)'}.",
        f"Installationsfilen i Hämtade filer ska heta {setup}.",
        "Portar för provservrar: 8980 till 8989.",
    ]
    return "\n".join(lines)


def process(inbox, wish, args):
    wid = str(wish["id"])
    path = os.path.join(inbox, f"{wid}.json")
    logfile = os.path.join(inbox, "logg", f"{wid}.txt")
    update(path, status="pågår", startad=now_ms())
    log(f"börjar på {wid}")
    original = read_json(os.path.join(inbox, f"{wish['svar_pa']}.json")) if wish.get("svar_pa") else None
    session = (original or {}).get("session")
    branch = (original or {}).get("gren")
    try:
        if not args.ingen_git:
            branch = prepare(wid, branch)
        program = claude_program(args.claude)
    except Exception as error:  # noqa: BLE001 (allt som går fel ska stå i appen)
        update(path, status="fel", svar=f"Claude kunde inte starta: {error}")
        log(f"{wid}: {error}")
        return
    prompt = prompt_for(wish, original, branch)
    code, answer = run_claude(program, prompt, session, logfile, args.tidsgrans)
    if session and (answer is None or not answer.get("session_id")) and code not in (None, 0):
        # Sessionen fanns inte längre: börja om med hela sammanhanget i prompten.
        log(f"{wid}: --resume {session} gick inte, kör utan")
        code, answer = run_claude(program, prompt, None, logfile, args.tidsgrans)
    fields = {"gren": branch, "klar": now_ms()}
    if answer:
        fields["session"] = answer.get("session_id") or session
        if answer.get("total_cost_usd") is not None:
            fields["kostnad_usd"] = answer.get("total_cost_usd")
    text = str((answer or {}).get("result") or "").strip()
    if code is None:
        fields.update(status="fel", svar=f"Claude arbetade längre än {args.tidsgrans // 60} minuter och stoppades.")
    elif answer is None or answer.get("is_error") or code != 0:
        fields.update(status="fel", svar=explain_error(text, logfile)
                      or f"Claude avslutade med fel (kod {code}). Loggen: logg\\{wid}.txt.")
    elif text.upper().startswith("FRÅGA:"):
        fields.update(status="fråga", svar=text[len("FRÅGA:"):].strip()[:2000])
    else:
        fields.update(status="klar", svar=text[:2000] or "Klart.")
    update(path, **fields)
    log(f"{wid}: {fields['status']}")


def main():
    global LOG
    parser = argparse.ArgumentParser()
    parser.add_argument("--inkorg", required=True)
    parser.add_argument("--claude", default="", help="JSON-lista med programmet och dess argument (för testet)")
    parser.add_argument("--ingen-git", action="store_true", help="rör inte arbetskopian (för testet)")
    parser.add_argument("--tidsgrans", type=int, default=3 * 3600, help="sekunder per körning av Claude")
    args = parser.parse_args()
    inbox = os.path.abspath(args.inkorg)
    os.makedirs(os.path.join(inbox, "logg"), exist_ok=True)
    LOG = os.path.join(inbox, "logg", "kor.txt")
    while True:
        if not take_lock(inbox):
            log("en körning pågår redan och tar det nya önskemålet sedan")
            return 0
        try:
            # Står något på pågår utan att någon kör har förra körningen avbrutits (datorn stängdes av).
            for wish in wishes(inbox):
                if wish.get("status") == "pågår":
                    update(os.path.join(inbox, f"{wish['id']}.json"), status="fel",
                           svar="Körningen avbröts innan den var klar, till exempel för att datorn stängdes av. Tryck Försök igen.")
                    log(f"{wish['id']}: avbruten körning")
            while True:
                wish = next_wish(inbox)
                if not wish:
                    break
                process(inbox, wish, args)
        finally:
            release_lock(inbox)
        # Ett önskemål som kom precis när låset släpptes hade ingen som tog det.
        if not next_wish(inbox):
            return 0


if __name__ == "__main__":
    sys.exit(main())
