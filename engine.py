#!/usr/bin/env python3
"""TubeSaver: a small local app that saves YouTube links as video, music or images.

Needs: Python 3.10+, ffmpeg, Node.js 22+ (or Deno), and `pip install -U yt-dlp yt-dlp-ejs mutagen`
Run:   python tubesaver.py            opens http://localhost:8765
       python tubesaver.py --setup    Android (Termux): installs everything and adds TubeSaver to Share
       python tubesaver.py --open URL opens the app with a link filled in

It listens on this device only. Use it for your own uploads, Creative Commons
videos, and anything you have permission to save.
"""
import http.client, json, os, re, secrets, shutil, subprocess, sys, threading, time
import urllib.error, urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(os.environ.get("TUBESAVER_PORT", 8765))
TOKEN = secrets.token_urlsafe(24)
HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
_termux = Path.home() / "storage" / "downloads"
OUT = Path(os.environ.get("TUBESAVER_DIR") or (_termux if _termux.exists() else Path.home() / "Downloads") / "TubeSaver")
HOME = Path.home() / ".tubesaver"
# Tools installed beside Python (such as Deno in a virtual environment) should be found too.
os.environ["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", "")
TERMUX = "com.termux" in os.environ.get("PREFIX", "")
PACKAGES = ["yt-dlp", "yt-dlp-ejs", "mutagen"]
YTDLP = [sys.executable, "-m", "yt_dlp", "--ignore-config"]
LINK = re.compile(r"https://www\.youtube\.com/(?:watch\?v=([\w-]{11})(?:&list=([\w-]{2,80}))?|playlist\?list=([\w-]{2,80}))", re.A)
TIME = re.compile(r"\d{1,4}(:\d{2}){0,2}", re.A)
ALLOWED = {
    "k": {"video", "short", "music", "image"},
    "q": {"best", "2160", "1440", "1080", "720", "480", "360", "144"},
    "fmt": {"mp4", "webm", "mkv"}, "snd": {"on", "off"}, "sub": {"none", "en", "hi", "bn"},
    "af": {"mp3", "m4a", "opus", "wav"}, "br": {"320", "192", "128"}, "art": {"yes", "no"},
    "img": {"maxresdefault", "sddefault", "hqdefault", "mqdefault", "oardefault", "hq1", "hq2", "hq3"},
}
JOBS, SLOTS = {}, threading.Semaphore(2)
STEADY = ["--retries", "15", "--fragment-retries", "15", "--extractor-retries", "3", "--retry-sleep", "exp=1:10",
          "--socket-timeout", "20", "--concurrent-fragments", "4"]


class Bad(Exception):
    """A problem worth showing to the person."""


def read_link(url):
    m = LINK.fullmatch(str(url))
    if not m:
        raise Bad("That isn't a YouTube link this app can use.")
    return m[1], m[2] or m[3]


def read_options(o):
    if not isinstance(o, dict):
        raise Bad("Missing options.")
    for key, values in ALLOWED.items():
        if o.get(key) not in values:
            raise Bad(f"Unknown choice for {key}.")
    for key in ("from", "to"):
        if o.get(key) and not TIME.fullmatch(str(o[key])):
            raise Bad("Use times like 1:20.")
    return o


def build_args(o, vid, plist):
    """Mirrors args() in the page."""
    a = []
    if o["k"] == "music":
        a += ["-x", "--audio-format", o["af"]]
        if o["af"] == "mp3":
            a += ["--audio-quality", o["br"] + "K"]
        if o["art"] == "yes":
            a += ["--embed-metadata"]
            if o["af"] != "wav":
                a += ["--embed-thumbnail"]
    else:
        res = "res" if o["q"] == "best" else "res:" + o["q"]
        web, silent = o["fmt"] == "webm", o["snd"] == "off"
        if web:
            a += ["-f", "bv[ext=webm]" if silent else "bv[ext=webm]+ba[ext=webm]"]
        else:
            a += ["-f", "bv" if silent else "bv*+ba/b"]
        a += ["-S", f"{res},fps," + ("vcodec:vp9,acodec:opus" if web else "vcodec:h264,acodec:aac")]
        if not silent:
            a += ["--merge-output-format", o["fmt"]]
        if not web:
            a += ["--remux-video", o["fmt"]]
        if o["sub"] != "none":
            a += ["--write-subs", "--write-auto-subs", "--sub-langs", o["sub"], "--embed-subs"]
    if o.get("from") or o.get("to"):
        a += ["--download-sections", f"*{o.get('from') or '0'}-{o.get('to') or 'inf'}", "--force-keyframes-at-cuts"]
    a += ["--yes-playlist", "--playlist-end", "50"] if plist else ["--no-playlist"]
    return a + ["--js-runtimes", "node"]


# What YouTube says, what to tell the person, and whether trying again could help.
REASONS = [
    ("not a bot", "YouTube is refusing this network for now. Wait a while, then try again.", False),
    ("confirm your age", "This video is age-restricted, and TubeSaver doesn't sign in, so it can't open it.", False),
    ("private video", "This video is private.", False),
    ("members-only", "This video is for channel members only.", False),
    ("join this channel", "This video is for channel members only.", False),
    ("requires payment", "This is a paid video.", False),
    ("drm protected", "This video is DRM-protected, so it can't be saved.", False),
    ("does not pass filter", "This is live or hasn't started yet. Try again after it ends.", False),
    ("live event will begin", "This hasn't started yet. Try again after it ends.", False),
    ("premieres in", "This hasn't premiered yet. Try again later.", False),
    ("in your country", "The owner has blocked this video in your country.", False),
    ("has been removed", "This video has been removed from YouTube.", False),
    ("account associated with this video has been terminated", "This video's channel no longer exists.", False),
    ("no space left", "Your device is out of storage. Free some space and try again.", False),
    ("permission denied", "TubeSaver can't write to the Downloads folder. On Android, run: termux-setup-storage", False),
    ("no module named yt_dlp", "The download engine is missing. Run: pip install -U yt-dlp yt-dlp-ejs mutagen", True),
    ("name resolution", "No internet connection.", True),
    ("getaddrinfo", "No internet connection.", True),
    ("failed to resolve", "No internet connection.", True),
    ("video unavailable", "YouTube says this video is unavailable.", False),
]


def diagnose(text):
    """Returns (message, worth_retrying)."""
    low = text.lower().replace("\u2019", "'")
    errors = [line for line in text.splitlines() if line.startswith("ERROR")]
    look = "\n".join(errors).lower().replace("\u2019", "'") or low
    for sign, message, again in REASONS:
        if sign in look or (sign in low and sign in ("does not pass filter", "no module named yt_dlp")):
            return message, again
    if not errors:
        return "The download stopped before it finished.", True
    return re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?([\w-]{11}:\s*)?", "", errors[-1])[:300], True


# The engine is never updated while something is using it.
BUSY = threading.Condition()
USERS, UPDATING, LAST_UPDATE = 0, False, 0.0


class using_engine:
    def __enter__(self):
        global USERS
        with BUSY:
            BUSY.wait_for(lambda: not UPDATING, timeout=240)
            USERS += 1

    def __exit__(self, *_):
        global USERS
        with BUSY:
            USERS -= 1
            BUSY.notify_all()


def update_engine(min_age):
    """Gets the newest yt-dlp. Most sudden YouTube failures are fixed this way."""
    global UPDATING, LAST_UPDATE
    if os.environ.get("TUBESAVER_NO_UPDATE"):
        return False
    stamp = HOME / "updated"
    last = max(LAST_UPDATE, stamp.stat().st_mtime if stamp.exists() else 0)
    with BUSY:
        if UPDATING or USERS or time.time() - last < min_age:
            return False
        UPDATING = True
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-U", "-q", "--disable-pip-version-check", *PACKAGES],
                           capture_output=True, text=True, timeout=200)
        if r.returncode == 0:
            HOME.mkdir(exist_ok=True)
            stamp.touch()
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        with BUSY:
            UPDATING, LAST_UPDATE = False, time.time()
            BUSY.notify_all()


def runtime_ok():
    for name, least in (("deno", (2, 3)), ("node", (22, 0))):
        if shutil.which(name):
            try:
                out = subprocess.run([name, "--version"], capture_output=True, text=True, timeout=15).stdout
            except (OSError, subprocess.TimeoutExpired):
                continue
            m = re.search(r"(\d+)\.(\d+)", out)
            if m and (int(m[1]), int(m[2])) >= least:
                return True
    return False


def health(_body):
    problems = []
    if not shutil.which("ffmpeg"):
        problems.append("ffmpeg is missing, so videos can't be put together.")
    if not runtime_ok():
        problems.append("Node.js 22 or newer is missing, so many videos will fail.")
    with using_engine():
        r = subprocess.run([sys.executable, "-c", "import yt_dlp, yt_dlp_ejs"], capture_output=True)
    if r.returncode:
        problems.append("The download engine is incomplete. Run: pip install -U yt-dlp yt-dlp-ejs mutagen")
    if TERMUX and not _termux.exists():
        problems.append("Termux can't reach your Downloads folder yet. Run: termux-setup-storage")
    return {"problems": problems}


def info(body):
    vid, plist = read_link(body.get("url"))
    if not vid:
        return {"title": "Playlist", "by": "", "dur": 0, "max": 0}
    try:
        with using_engine():
            r = subprocess.run(YTDLP + ["-J", "--no-playlist", "--js-runtimes", "node", f"https://www.youtube.com/watch?v={vid}"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    except subprocess.TimeoutExpired:
        raise Bad("YouTube took too long to answer. Try again.")
    if r.returncode:
        raise Bad(diagnose(r.stderr)[0])
    d = json.loads(r.stdout)
    sizes = [min(f["height"], f.get("width") or f["height"]) for f in d.get("formats") or []
             if f.get("height") and f.get("vcodec") not in (None, "none")]
    return {"title": d.get("title") or "", "by": d.get("channel") or "", "dur": d.get("duration") or 0, "max": max(sizes, default=0)}


def run_image(job, vid, name):
    names = [name] + [n for n in ("hqdefault",) if n != name]
    for n in names:
        try:
            with urllib.request.urlopen(f"https://i.ytimg.com/vi/{vid}/{n}.jpg", timeout=30) as r:
                data = r.read(20_000_000)
        except urllib.error.HTTPError:
            continue
        path = OUT / f"{vid} {n}.jpg"
        path.write_bytes(data)
        note = "" if n == name else " (that size isn't offered, so this is the medium cover)"
        job.update(state="done", pct=100, text=f"Saved to {path}{note}", files=[str(path)])
        return
    raise Bad("YouTube has no image for this link.")


def label(o):
    """Goes in the file name, so different qualities of one video don't collide."""
    if o["k"] == "music":
        parts = [o["br"] + "k"] if o["af"] == "mp3" else []
    else:
        parts = [o["q"] if o["q"] == "best" else o["q"] + "p"] + (["silent"] if o["snd"] == "off" else [])
    if o.get("from") or o.get("to"):
        parts.append(f"{o.get('from') or '0'}-{o.get('to') or 'end'}".replace(":", "."))
    return " ".join([""] + parts)


def attempt(job, url, o, plist):
    """Runs yt-dlp once. Returns (exit code, saved files, its output)."""
    name = "%(title).150B [%(id)s]" + label(o) + ".%(ext)s"
    if plist:
        name = "%(playlist_title).80B/%(playlist_index)03d " + name
    cmd = YTDLP + build_args(o, None, plist) + STEADY + [
        "--newline", "--no-quiet", "--progress", "--no-simulate", "--no-colors", "--windows-filenames", "--no-mtime",
        "--match-filters", "live_status!=?is_live & live_status!=?is_upcoming", "--progress-template",
        "download:@P %(progress.downloaded_bytes)s %(progress.total_bytes,progress.total_bytes_estimate)s %(progress._speed_str)s",
        "--print", "after_move:@F %(filepath)s", "-P", str(OUT), "-o", name, url]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    tail, files = [], []
    with using_engine():
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env)
        job["proc"] = p
        if job["stop"]:
            p.terminate()
        for line in p.stdout:
            line = line.rstrip()
            if line.startswith("@P "):
                part = line.split(None, 3)
                try:
                    job["pct"] = round(min(99, 100 * float(part[1]) / float(part[2])), 1)
                    job["text"] = f"{job['pct']:.0f}% at {part[3].strip()}" if len(part) > 3 else f"{job['pct']:.0f}%"
                except (ValueError, IndexError, ZeroDivisionError):
                    job["text"] = "Downloading…"
            elif line.startswith("@F "):
                files.append(line[3:])
            else:
                tail = (tail + [line])[-80:]
                if line.startswith(("[Merger]", "[ExtractAudio]", "[VideoRemuxer]", "[EmbedThumbnail]", "[EmbedSubtitle]")):
                    job["text"] = "Finishing the file…"
        return p.wait(), files, "\n".join(tail)


def simpler(o):
    """The same request without the parts most likely to be missing for a video."""
    s = {**o, "sub": "none", "art": "no", "snd": "on"}
    if s["fmt"] == "webm":
        s["fmt"] = "mp4"
    return s


def run_media(job, url, o, plist):
    note, tried_update, tried_simple = "", False, False
    while True:
        code, files, out = attempt(job, url, o, plist)
        if job["stop"]:
            job.update(state="stop", text="Cancelled")
            return
        if files:
            break
        why, again = diagnose(out)
        extras = "subtitles" in why.lower() or "format is not available" in why.lower()
        if not again:
            raise Bad(why)
        if not extras and not tried_update:
            tried_update = True
            job.update(pct=0, text="That didn't work. Updating the engine and trying again…")
            update_engine(600)
            time.sleep(2)
        elif not tried_simple and simpler(o) != o:
            tried_simple = True
            o, note = simpler(o), " The options you picked weren't available, so this is the plain version."
            job.update(pct=0, text="Trying a simpler version…")
        else:
            raise Bad(why)
    if shutil.which("termux-media-scan"):
        try:
            subprocess.run(["termux-media-scan", *files], capture_output=True, timeout=20)
        except subprocess.TimeoutExpired:
            pass
    text = f"Saved to {files[0]}" if len(files) == 1 else f"Saved {len(files)} files to {Path(files[0]).parent}"
    if code:
        text += ". Some parts failed: " + diagnose(out)[0]
    job.update(state="done", pct=100, text=text + note, files=files)


def work(job, url, o, vid, plist):
    with SLOTS:
        if job["stop"]:
            job.update(state="stop", text="Cancelled")
            return
        try:
            OUT.mkdir(parents=True, exist_ok=True)
            if o["k"] == "image":
                run_image(job, vid, o["img"])
            else:
                run_media(job, url, o, plist)
        except Bad as e:
            job.update(state="err", text=str(e))
        except Exception as e:
            job.update(state="err", text=f"Something went wrong: {e}")


def launch(job):
    threading.Thread(target=work, args=(job, job["url"], job["o"], *read_link(job["url"])), daemon=True).start()


def get(body):
    vid, _ = read_link(body.get("url"))
    o = read_options(body.get("o"))
    if o["k"] == "image" and not vid:
        raise Bad("A playlist link has no single image. Paste a video link.")
    if o["k"] != "image" and not shutil.which("ffmpeg"):
        raise Bad("ffmpeg is missing. Install it, then start the app again.")
    job_id = secrets.token_hex(8)
    job = JOBS[job_id] = {"id": job_id, "name": str(body.get("name") or "YouTube")[:200], "url": body["url"], "o": o,
                          "state": "run", "pct": 0, "text": "Waiting…", "stop": False, "proc": None, "files": []}
    launch(job)
    return show(job)


def show(job):
    return {k: job[k] for k in ("id", "name", "state", "pct", "text")}


def find(body):
    job = JOBS.get(str(body.get("id")))
    if not job:
        raise Bad("That download is no longer listed.")
    return job


def cancel(body):
    job = find(body)
    job["stop"] = True
    if job["proc"] and job["proc"].poll() is None:
        job["proc"].terminate()
    return show(job)


def retry(body):
    job = find(body)
    if job["state"] in ("err", "stop"):
        job.update(state="run", pct=0, text="Waiting…", stop=False, proc=None)
        launch(job)
    return show(job)


def play(body):
    job = find(body)
    path = Path(job["files"][0]) if job["files"] else None
    if not path or not path.exists():
        raise Bad("The file has been moved or deleted.")
    if len(job["files"]) > 1:
        path = path.parent
    if os.name == "nt":
        os.startfile(path)
    else:
        tool = next((t for t in ("termux-open", "open", "xdg-open") if shutil.which(t)), None)
        if not tool:
            raise Bad(f"Open it from your files: {path}")
        subprocess.Popen([tool, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return show(job)


ROUTES = {"/api/info": info, "/api/get": get, "/api/cancel": cancel, "/api/retry": retry, "/api/play": play, "/api/health": health,
          "/api/job": lambda b: show(find(b)), "/api/jobs": lambda b: {"jobs": [show(j) for j in reversed(JOBS.values())]}}


class Handler(BaseHTTPRequestHandler):
    server_version = "TubeSaver"

    def log_message(self, *_):
        pass

    def reply(self, code, data, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") not in HOSTS:
            return self.reply(403, b"{}")
        if self.path != "/":
            return self.reply(404, b"{}")
        page = PAGE.replace("<!--ENGINE-->", f'<meta name="engine" content="{TOKEN}">', 1)
        self.reply(200, page.encode(), "text/html")

    def do_POST(self):
        # Only this app's own page knows the token, so other sites can't start downloads.
        sent = (self.headers.get("X-TubeSaver") or "").encode()
        if self.headers.get("Host") not in HOSTS or not secrets.compare_digest(sent, TOKEN.encode()):
            return self.reply(403, b'{"error":"Reload the page to reconnect."}')
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if self.path not in ROUTES or not 0 < size < 10_000:
                raise Bad("Unknown request.")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise Bad("Unknown request.")
            self.reply(200, json.dumps(ROUTES[self.path](body)).encode())
        except (Bad, ValueError) as e:
            self.reply(400, json.dumps({"error": str(e)}).encode())


PAGE = r'''@@PAGE@@'''

def running():
    try:
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=3)
        c.request("GET", "/", headers={"Host": f"localhost:{PORT}"})
        return (c.getresponse().getheader("Server") or "").startswith("TubeSaver")
    except OSError:
        return False


def show_page(shared=""):
    if os.environ.get("TUBESAVER_NO_BROWSER"):
        return
    link = re.search(r"https?://\S+", shared)
    address = f"http://localhost:{PORT}/" + ("#" + urllib.parse.quote(link[0], safe="") if link else "")
    if shutil.which("termux-open-url"):
        subprocess.run(["termux-open-url", address])
    else:
        webbrowser.open(address)


def quiet(tool):
    if shutil.which(tool):
        subprocess.run([tool], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def setup():
    """Android only: installs the tools, a `tubesaver` command, and the Share handler."""
    if not TERMUX:
        sys.exit("--setup is for Termux on Android. For other systems, follow the README.")
    if not _termux.is_dir():
        subprocess.run(["termux-setup-storage"], check=True)
        for _ in range(120):
            if _termux.is_dir() and os.access(_termux, os.W_OK):
                break
            time.sleep(0.5)
    if not _termux.is_dir() or not os.access(_termux, os.W_OK):
        sys.exit("Allow Termux file access in Android Settings, then repeat setup.")
    subprocess.run(["pkg", "install", "-y", "ffmpeg", "nodejs"], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "-U", *PACKAGES], check=True)
    HOME.mkdir(exist_ok=True)
    app = HOME / "tubesaver.py"
    if Path(__file__).resolve() != app.resolve():
        shutil.copyfile(__file__, app)
    shell = f"#!{os.environ['PREFIX']}/bin/sh\n"
    command = Path(os.environ["PREFIX"], "bin", "tubesaver")
    command.write_text(shell + f'exec python "{app}" "$@"\n')
    command.chmod(0o755)
    share = Path.home() / "bin" / "termux-url-opener"
    ours = "# TubeSaver share handler\n"
    if share.exists() and ours not in share.read_text(errors="replace"):
        print(f"\nYou already have your own {share}, so it was left alone.\nTo use Share with TubeSaver, make it run: tubesaver --open \"$1\"")
    else:
        share.parent.mkdir(exist_ok=True)
        share.write_text(shell + ours + 'exec tubesaver --open "$1"\n')
        share.chmod(0o755)
    print("\nTubeSaver is ready.\nIn the YouTube app: Share, then More, then Termux.\nOr type: tubesaver")


def main():
    if "--setup" in sys.argv[1:2]:
        return setup()
    shared = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--open" else ""
    if running():
        return show_page(shared)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        sys.exit(f"Another program is using port {PORT}. Close it, or set TUBESAVER_PORT to a different number.")
    print(f"TubeSaver is running: http://localhost:{PORT}\nFiles go to {OUT}\nKeep this open while downloading. Press Ctrl+C to stop.")
    quiet("termux-wake-lock")
    threading.Thread(target=update_engine, args=(20 * 3600,), daemon=True).start()
    threading.Timer(0.5, show_page, args=(shared,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        quiet("termux-wake-unlock")


if __name__ == "__main__":
    main()
