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


PAGE = r'''<!DOCTYPE html>
<html lang="en" data-k="video">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TubeSaver YouTube downloader</title>
<meta name="claude:search" content="TubeSaver is a YouTube link tool. Paste a video, Shorts, music or playlist link and it detects the type, offers ready-made combinations of quality and format, opens thumbnails, and builds the download command or runs it through the companion app. Dark, cinematic and animated: a projector beam lights a moving scene that changes with the media type. Also: video downloader, MP3 converter, thumbnail grabber, VidMate alternative.">
<!--ENGINE-->
<link rel="icon" href="data:image/png;base64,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">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500&display=swap">
<style>
@property --f{syntax:'<color>';inherits:true;initial-value:#ff8468}
:root{--bg:#0b0a0d;--ink:#f3eff2;--soft:#a59da8;--line:#2b2730;--card:#141217;--f:#ff8468;--fi:#0b0a0d;--spot:var(--f);--out:cubic-bezier(.2,.8,.2,1);transition:--f .9s}
:root[data-k=short]{--f:#ff8fc0}:root[data-k=music]{--f:#9db8ff}:root[data-k=image]{--f:#93e3cf}
*{box-sizing:border-box;min-width:0}
body{margin:0;color-scheme:dark;background:var(--bg);color:var(--ink);font:16px/1.5 Outfit,system-ui,sans-serif;overflow-x:clip}
.band{padding:clamp(28px,5vw,64px) max(5vw,16px)}.in{max-width:1040px;margin:auto}
h1,h2,h3,p{margin:0}h2{font-size:clamp(24px,3vw,32px);line-height:1.15;font-weight:400}
button,input{font:inherit;color:inherit}button{cursor:pointer;min-height:44px}
:focus-visible{outline:2px solid var(--f);outline-offset:3px}
[hidden]{display:none!important}
.go{display:inline-flex;align-items:center;justify-content:center;border:0;border-radius:999px;background:var(--f);color:var(--fi);font-weight:500;padding:12px 24px;min-height:50px;text-decoration:none;transition:transform .25s var(--out)}
.go:hover{transform:translateY(-2px)}.go:active{transform:scale(.97)}
summary{cursor:pointer;min-height:56px;display:flex;align-items:center;justify-content:space-between;font-size:18px;list-style:none;border-top:1px solid var(--line)}summary::-webkit-details-marker{display:none}
summary::after{content:"";width:9px;height:9px;border:solid var(--f);border-width:0 2px 2px 0;transform:rotate(45deg);margin-right:6px;transition:transform .3s}[open]>summary::after{transform:rotate(225deg)}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
</style>
</head>
<body>

<style>
#hero{position:relative;overflow:hidden;text-align:center;padding-top:16px;background:radial-gradient(70% 46% at 50% 44%,color-mix(in srgb,var(--f) 17%,transparent),transparent)}
#hero .in{position:relative;max-width:760px}
#install{padding:8px 20px;min-height:44px}
#setup{background:#19171e;color:var(--ink);text-align:left;border:1px solid var(--line);border-radius:22px;width:min(92vw,480px);max-height:90dvh;padding:22px}
#setup::backdrop{background:#000b}
#setup form{float:right}
#setup button:not(.go){background:transparent;border:1px solid var(--line);border-radius:18px;padding:0 14px}
#setup button[aria-pressed=true]{border-color:var(--f);color:var(--f)}
#setup p,#platforms{margin:14px 0}
#setup a:not(.go){color:var(--f);display:inline-block}
nav{display:flex;justify-content:space-between;align-items:center}
nav b{display:flex;align-items:center;gap:8px;font-size:19px;font-weight:500}nav a{color:var(--soft);padding:10px 0;text-decoration:none}nav a:hover{color:var(--ink)}
.beam{position:absolute;left:50%;top:-30px;width:min(150vw,1100px);height:min(58vw,470px);margin-left:max(-75vw,-550px);clip-path:polygon(49% 0,51% 0,80% 100%,20% 100%);background:linear-gradient(color-mix(in srgb,var(--f) 62%,#fff),color-mix(in srgb,var(--f) 14%,transparent) 65%,transparent);opacity:.42;transform-origin:50% 0;animation:sway 9s ease-in-out infinite alternate}
@keyframes sway{0%{transform:rotate(-1.6deg);opacity:.3}40%{opacity:.46}55%{opacity:.36}100%{transform:rotate(1.6deg);opacity:.45}}
#dust i{position:absolute;width:3px;height:3px;border-radius:50%;background:color-mix(in srgb,var(--f) 40%,#fff);opacity:0;animation:dust 11s linear infinite}
@keyframes dust{0%{transform:translate(0,40px);opacity:0}25%{opacity:.75}75%{opacity:.4}100%{transform:translate(34px,-130px);opacity:0}}
.stage{height:clamp(196px,40vw,350px);display:grid;place-items:center;margin:18px 0 clamp(24px,4vw,40px)}
#plate{position:relative;overflow:hidden;background:#08070a;box-shadow:0 0 90px color-mix(in srgb,var(--f) 30%,transparent),0 26px 50px #000a;transition:width .8s var(--out),height .8s var(--out),border-radius .8s var(--out),transform .8s var(--out);height:100%;aspect-ratio:16/9;max-width:100%;border-radius:10px}
[data-k=short] #plate{aspect-ratio:9/16;border-radius:20px}
[data-k=music] #plate{aspect-ratio:1;border-radius:50%}
[data-k=image] #plate{height:92%;border:9px solid #f3eff2;border-radius:3px;transform:rotate(-2deg)}
#plate .art{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;animation:push 22s ease-in-out infinite alternate}
@keyframes push{to{transform:scale(1.14)}}
.l1{animation:pan 26s ease-in-out infinite alternate}.l2{animation:pan 18s ease-in-out infinite alternate}.l3{animation:pan 12s ease-in-out infinite alternate}
@keyframes pan{from{transform:translateX(-14px)}to{transform:translateX(14px)}}
.sun{animation:rise 16s ease-in-out infinite alternate}@keyframes rise{from{transform:translateY(12px)}to{transform:translateY(-10px)}}
.groove,.hub,.bar,.gloss{position:absolute;display:none}
[data-k=music] .groove{display:block;inset:0;border-radius:50%;background:repeating-radial-gradient(circle,#0d0c10 0 2px,#211e27 2px 4px)}
[data-k=music] .gloss{display:block;inset:0;border-radius:50%;background:conic-gradient(from 20deg,transparent 0 8%,#ffffff2e 14%,transparent 20% 58%,#ffffff24 64%,transparent 70%)}
[data-k=music] #plate .art{inset:29%;width:42%;height:42%;border-radius:50%;animation:spin 7s linear infinite}@keyframes spin{to{transform:rotate(1turn)}}
[data-k=music] .hub{display:block;inset:47.5%;border-radius:50%;background:#0b0a0d}
[data-k=video] .bar,[data-k=short] .bar{display:block;left:5%;right:5%;bottom:5%;height:3px;border-radius:3px;background:#ffffff40;overflow:hidden}
.bar::before{content:"";display:block;height:100%;background:var(--f);transform:scaleX(.35);transform-origin:0 0;animation:play 24s linear infinite}@keyframes play{from{transform:scaleX(0)}to{transform:scaleX(1)}}
#flash{position:absolute;inset:0;background:#fff;opacity:0;pointer-events:none}
h1{font-size:clamp(32px,5.4vw,52px);line-height:1.05;font-weight:300;letter-spacing:-.02em;text-wrap:balance}
.paste{display:flex;background:#1a171ee6;border:1px solid #3a3541;border-radius:999px;margin-top:24px;padding:5px;transition:border-color .3s,box-shadow .3s}
.paste:focus-within{border-color:var(--f);box-shadow:0 0 34px color-mix(in srgb,var(--f) 28%,transparent)}
.paste input{flex:1;border:0;background:none;padding:12px 6px 12px 20px;font-size:16px;outline:0}
.paste button{border:0;border-radius:999px;background:#2b2730;padding:0 18px}
#say{margin-top:12px;font-size:15px;color:var(--soft);min-height:23px}
.tabs{position:relative;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin-top:16px;border-bottom:1px solid var(--line)}
.tabs button{border:0;background:none;color:var(--soft);padding:0 4px;min-height:48px;font-size:17px;transition:color .3s}
.tabs [aria-pressed=true]{color:var(--ink)}.tabs button:focus-visible{outline-offset:-4px}
.tabs::after{content:"";position:absolute;bottom:-1px;left:0;width:25%;height:2px;background:var(--f);box-shadow:0 0 14px var(--f);transform:translateX(calc(var(--i,0)*100%));transition:transform .5s var(--out)}
.box{position:fixed;left:0;right:0;height:17vh;background:#000;z-index:9;pointer-events:none;transform:scaleY(0);animation:open 1.3s .15s var(--out) backwards}.box.t{top:0;transform-origin:0 0}.box.b{bottom:0;transform-origin:0 100%}@keyframes open{from{transform:scaleY(1)}}
body::after{content:"";position:fixed;inset:0;pointer-events:none;opacity:.07;background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n'%3E%3CfeTurbulence baseFrequency='.9' numOctaves='2'/%3E%3CfeColorMatrix type='saturate' values='0'/%3E%3C/filter%3E%3Crect width='180' height='180' filter='url(%23n)'/%3E%3C/svg%3E")}
</style>
<div class="box t" aria-hidden="true"></div><div class="box b" aria-hidden="true"></div>
<header id="hero" class="band"><div class="beam" aria-hidden="true"></div><div id="dust" aria-hidden="true"></div><div class="in">
<nav><b><img src="data:image/png;base64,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" width="36" height="36" alt="">TubeSaver</b><button class="go" id="install" hidden>Install</button></nav>
<dialog id="setup" aria-labelledby="setupTitle">
 <form method="dialog"><button aria-label="Close">×</button></form>
 <h2 id="setupTitle">Install TubeSaver</h2>
 <div id="platforms"><button id="android">Android</button><button id="windows">Windows</button></div>
 <section id="androidSteps" hidden>
  <p>Open <b>TubeSaver.apk</b> and confirm Install. If Android asks, allow this browser to install the app.</p>
  <p>In YouTube, tap <b>Share → TubeSaver</b>, then Download.</p>
  <a class="go" id="androidFile" href="https://github.com/bibek-cse/tubesaver/releases/latest/download/TubeSaver.apk">Download APK</a>
 </section>
 <section id="windowsSteps" hidden>
  <p>Open <b>TubeSaver-Setup.exe</b> to install. TubeSaver opens automatically and adds a desktop shortcut.</p>
  <a class="go" id="windowsFile" href="https://github.com/bibek-cse/tubesaver/releases/latest/download/TubeSaver-Setup.exe">Download for Windows</a>
 </section>
 <p><a href="https://github.com/bibek-cse/tubesaver/releases/latest" target="_blank" rel="noopener">Preview release and checksums</a></p>
</dialog>
<div class="stage" aria-hidden="true"><div id="plate"><i class="groove"></i>
<svg class="art" viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice"><defs><linearGradient id="sk" x2="0" y2="1"><stop stop-color="#0d0b14"/><stop offset=".45" stop-color="#2a2233"/><stop offset=".8" style="stop-color:var(--f)"/></linearGradient><radialGradient id="gl"><stop stop-color="#fff" stop-opacity=".75"/><stop offset=".35" style="stop-color:var(--f)" stop-opacity=".45"/><stop offset="1" style="stop-color:var(--f)" stop-opacity="0"/></radialGradient></defs>
<path fill="url(#sk)" d="M-40-20h400v220H-40z"/><g fill="#fff" opacity=".7"><circle cx="40" cy="22" r=".8"/><circle cx="92" cy="38" r=".6"/><circle cx="128" cy="14" r=".9"/><circle cx="206" cy="26" r=".7"/><circle cx="252" cy="12" r=".8"/><circle cx="290" cy="42" r=".6"/></g>
<g class="sun"><circle cx="160" cy="100" r="74" fill="url(#gl)"/><circle cx="160" cy="100" r="19" fill="#fff4ea"/></g>
<path class="l1" fill="#4a3a4d" d="M-40 128l44-26 26 14 40-34 34 28 26-12 36 26 40-38 34 26 30-20 90 36v70H-40z"/>
<path class="l2" fill="#271f2c" d="M-40 144l60-24 40 20 38-14 44 20 50-26 42 22 46-18 80 24v60H-40z"/>
<g class="l3" fill="#0b0a0d"><path d="M-40 150q60-24 116 2t112 0 172-6v50H-40z"/><path d="M22 112l-6 24h12zM22 122l-8 24h16z"/><path d="M40 120l-5 20h10zM40 128l-7 20h14z"/><path d="M56 126l-4 17h8zM56 133l-6 17h12z"/><path d="M262 122l-5 20h10zM262 130l-7 20h14z"/><path d="M280 110l-7 26h14zM280 120l-9 26h18z"/><path d="M302 116l-6 23h12zM302 125l-8 23h16z"/><path d="M-4 116l-6 24h12zM-4 126l-8 24h16z"/><path d="M322 112l-6 24h12zM322 122l-8 24h16z"/></g></svg>
<img class="art" id="thumb" alt="" hidden><i class="gloss"></i><i class="hub"></i><i class="bar"></i><i id="flash"></i></div></div>
<h1>Download YouTube videos, Shorts and music</h1>
<div class="paste"><input id="url" type="url" inputmode="url" autocomplete="off" spellcheck="false" aria-label="YouTube link" placeholder="Paste a YouTube link" value="https://www.youtube.com/watch?v=aqz-KE-bpKQ"><button id="clr">Clear</button></div>
<p id="say" aria-live="polite">Example link: Big Buck Bunny, a Creative Commons film. Paste your own over it.</p>
<div class="tabs" id="tabs"></div>
</div></header>

<style>
main.band{padding-top:8px}
#mix{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:0 36px;margin:10px 0 36px}
#mix button{position:relative;text-align:start;border:0;border-bottom:1px solid var(--line);background:none;padding:15px 34px 15px 0;display:grid;gap:1px;align-content:start;transition:padding .4s var(--out)}
#mix button b{font-size:19px;font-weight:400;transition:color .3s}#mix button span{color:var(--soft);font-size:15px}
#mix button:hover b{color:var(--f)}
#mix button::after{content:"";position:absolute;right:8px;top:50%;width:10px;height:10px;margin-top:-5px;border-radius:50%;border:1px solid #57505f;transition:.3s}
#mix [aria-pressed=true]{padding-left:14px;background:linear-gradient(90deg,color-mix(in srgb,var(--f) 18%,transparent),transparent 80%)}
#mix [aria-pressed=true] b{color:var(--f)}#mix [aria-pressed=true]::after{background:var(--f);border-color:var(--f);box-shadow:0 0 16px var(--f)}
#mix.in2 button{animation:up .6s var(--out) backwards}@keyframes up{from{transform:translateY(22px);opacity:0}}
#tune{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:24px 40px;padding:10px 0 30px}
#tune h3{font-size:15px;font-weight:400;color:var(--soft);margin-bottom:8px}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chips button{border:1px solid #3a3541;background:none;border-radius:999px;padding:0 16px;transition:background .25s,color .25s,border-color .25s}
.chips [aria-pressed=true]{background:var(--f);color:var(--fi);border-color:var(--f)}
.chips :disabled{opacity:.4;text-decoration:line-through;cursor:default}
.cut{display:flex;gap:10px;align-items:end;flex-wrap:wrap}.cut label{font-size:14px;color:var(--soft);display:grid;gap:4px}
.cut input{width:112px;height:44px;border:1px solid #3a3541;border-radius:12px;background:none;padding:0 12px;color:var(--ink)}
.bad{border-color:#ff5a5a!important}
#tune p{font-size:14px;color:var(--soft);margin-top:8px}
</style>
<main class="band"><div class="in">
<p id="warn" role="status" hidden></p>
<h2 id="mixh">Ready-made combinations</h2>
<div id="mix"></div>
<div id="jobs" aria-live="polite"></div>
<details id="fine"><summary>Fine-tune</summary>
<div id="tune"><div id="groups" style="display:contents"></div>
<div id="cutbox"><h3>Keep only a part</h3><div class="cut"><label>From<input id="from" placeholder="0:00" autocomplete="off"></label><label>To<input id="to" placeholder="end" autocomplete="off"></label></div><p id="cutmsg">Leave both empty for the whole thing.</p></div>
</div></details>

<style>
#jobs{display:grid;gap:10px}#jobs:not(:empty){margin:28px 0}
.job{background:var(--card);border-radius:14px;padding:14px 16px;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;align-items:center}
.job b{font-weight:500}.job small{color:var(--soft);font-size:14px;overflow-wrap:anywhere;grid-column:1}.job button{border:1px solid #3a3541;background:none;border-radius:999px;padding:0 16px}
.job i{grid-column:1/-1;height:3px;border-radius:3px;background:var(--line);overflow:hidden;margin-top:6px}.job i::before{content:"";display:block;height:100%;width:var(--p,0%);background:var(--f);box-shadow:0 0 12px var(--f);transition:width .6s}
#copy{margin:10px 0 24px;border:1px solid #57505f;background:none;border-radius:999px;padding:0 18px}
#hint{font-size:14px;color:var(--soft);border-top:1px solid var(--line);padding-top:16px}#hint a{color:var(--f)}
#warn{border:1px solid var(--f);border-radius:14px;padding:14px 16px;margin-bottom:28px;font-size:15px}
.job div{grid-row:1/3;grid-column:2}
#cmdbox p{color:var(--soft);font-size:15px;margin:4px 0 12px;max-width:66ch}
pre{background:#08070a;border:1px solid var(--line);color:#d9d2dc;border-radius:12px;padding:14px 16px;margin:0;font:14px/1.6 ui-monospace,Menlo,Consolas,monospace;overflow-x:auto;white-space:pre-wrap;overflow-wrap:anywhere}
#dock{position:sticky;bottom:0;z-index:2;background:#0b0a0d;border-top:1px solid var(--line);padding:12px max(5vw,16px)}
#dock .in{display:flex;gap:14px;align-items:center;justify-content:space-between}
#sum b,#sum span{display:block}#sum b{font-weight:500}#sum span{font-size:14px;color:var(--soft)}
#dock .go{flex:none;position:relative;overflow:hidden}
#dock .go::after{content:"";position:absolute;inset:0 auto 0 0;width:40%;background:linear-gradient(90deg,transparent,#ffffff8c,transparent);transform:translateX(-120%) skewX(-18deg);animation:shine 6s 2s infinite}@keyframes shine{0%,78%{transform:translateX(-120%) skewX(-18deg)}100%{transform:translateX(320%) skewX(-18deg)}}
@media(max-width:480px){#dock .go{padding:12px 18px}}
</style>
<details id="cmdbox"><summary>Your download command</summary><p>It updates as you choose. Paste it into a terminal that has yt-dlp and ffmpeg.</p><pre id="cmd"></pre><button id="copy">Copy command</button></details>
<p id="hint">Downloads run in the TubeSaver app on this device. <a id="guide" href="#setup">Set it up once</a>, then open your link in TubeSaver.</p>
</div></main>
<div id="dock"><div class="in"><div id="sum" aria-live="polite"><b></b><span></span></div><button class="go" id="act">Download</button><a class="go" id="open" target="_blank" rel="noopener" hidden>Open image</a></div></div>

<script>
{
const $=i=>document.getElementById(i),esc=s=>String(s).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const nativeApp=location.origin==='https://appassets.androidplatform.net' && !!window.TubeSaverApp;
let saving=false;
const mobileAndroid=/android/i.test(navigator.userAgent);
const token=document.querySelector('meta[name=engine]')?.content;
const KINDS=[['video','Video'],['short','Shorts'],['music','Music'],['image','Images']];
const Q=[['best','Best'],['2160','4K'],['1440','1440p'],['1080','1080p'],['720','720p'],['480','480p'],['360','360p'],['144','144p']];
const MB={best:0,2160:130,1440:65,1080:26,720:13,480:7,360:4,144:1}; // rough MB per minute
const IMG={maxresdefault:['HD cover','1280 × 720'],sddefault:['Large cover','640 × 480'],hqdefault:['Medium cover','480 × 360, always available'],mqdefault:['Small cover','320 × 180'],oardefault:['Shorts cover','Vertical, Shorts only'],hq1:['Still from the start','480 × 360'],hq2:['Still from the middle','480 × 360'],hq3:['Still from the end','480 × 360']};
const GROUPS={
 q:['Quality',Q],
 fmt:['File type',[['mp4','MP4'],['webm','WebM'],['mkv','MKV']]],
 snd:['Sound',[['on','With sound'],['off','Silent video']]],
 sub:['Subtitles',[['none','None'],['en','English'],['hi','Hindi'],['bn','Bengali']]],
 af:['Audio type',[['mp3','MP3'],['m4a','M4A'],['opus','Opus'],['wav','WAV']]],
 br:['MP3 quality',[['320','320 kbps'],['192','192 kbps'],['128','128 kbps']]],
 art:['Cover art and song details',[['yes','Add them'],['no','Leave out']]],
 list:['This link has a playlist',[['one','Only this one'],['all','Whole list, up to 50']]]};
const MIX={
 video:[['Phone favourite','720p MP4, plays everywhere',{q:'720',fmt:'mp4',snd:'on',sub:'none'}],
  ['Full HD','1080p MP4 with sound',{q:'1080',fmt:'mp4',snd:'on',sub:'none'}],
  ['Big screen','Up to 4K in MKV',{q:'2160',fmt:'mkv',snd:'on',sub:'none'}],
  ['Lecture pack','480p MP4 with English subtitles',{q:'480',fmt:'mp4',snd:'on',sub:'en'}],
  ['Data saver','360p MP4, smallest watchable file',{q:'360',fmt:'mp4',snd:'on',sub:'none'}],
  ['Silent clip for editing','1080p MP4, no audio track',{q:'1080',fmt:'mp4',snd:'off',sub:'none'}]],
 short:[['Original Short','1080p vertical MP4',{q:'1080',fmt:'mp4',snd:'on',sub:'none',from:'',to:''}],
  ['Status size','First 30 seconds at 720p',{q:'720',fmt:'mp4',snd:'on',sub:'none',from:'0:00',to:'0:30'}],
  ['Light and quick','480p MP4',{q:'480',fmt:'mp4',snd:'on',sub:'none',from:'',to:''}],
  ['Silent for remixing','1080p MP4, no audio track',{q:'1080',fmt:'mp4',snd:'off',sub:'none',from:'',to:''}]],
 music:[['Best MP3','320 kbps with cover art',{af:'mp3',br:'320',art:'yes',from:'',to:''}],
  ['Original quality','M4A, sharper than MP3 at the same size',{af:'m4a',art:'yes',from:'',to:''}],
  ['Voice or podcast','128 kbps MP3, small file',{af:'mp3',br:'128',art:'yes',from:'',to:''}],
  ['Ringtone','First 30 seconds as MP3',{af:'mp3',br:'192',art:'no',from:'0:00',to:'0:30'}],
  ['For editing','WAV, large file',{af:'wav',art:'no',from:'',to:''}]]};
let S={k:'video',url:$('url').value,q:'720',fmt:'mp4',snd:'on',sub:'none',af:'mp3',br:'320',art:'yes',list:'one',img:'maxresdefault',from:'',to:''};
let shown='';
const calm=matchMedia('(prefers-reduced-motion:reduce)').matches;
$('dust').innerHTML=Array.from({length:16},(_,i)=>`<i style="left:${28+(i*37%45)}%;top:${120+i*53%260}px;animation-delay:-${i*1.7%11}s;animation-duration:${9+i%5*1.6}s"></i>`).join('');
let L=null,info=null,jobs=[],timer=0,seq=0;

const parse=t=>{
 t=t.trim();if(/^[\w-]{11}$/.test(t))t='https://youtu.be/'+t;
 let u;try{u=new URL(/^https?:/i.test(t)?t:'https://'+t)}catch{return null}
 const h=u.hostname.replace(/^(www|m)\./,''),p=u.pathname.split('/').filter(Boolean);
 let id,k='video';
 if(h==='youtu.be')id=p[0];
 else if(h==='youtube.com'||h==='music.youtube.com'||h==='youtube-nocookie.com'){
  if(h[0]==='m')k='music';
  if(['shorts','live','embed','v'].includes(p[0])){id=p[1];if(p[0]==='shorts')k='short'}
  else id=u.searchParams.get('v')}
 else return null;
 if(!/^[\w-]{11}$/.test(id||''))id=null;
 let list=u.searchParams.get('list');if(!/^[\w-]{2,80}$/.test(list||''))list=null;
 return id||list?{id,list,k}:null};
const link=()=>!L.id?'https://www.youtube.com/playlist?list='+L.list:'https://www.youtube.com/watch?v='+L.id+(L.list&&S.list==='all'?'&list='+L.list:'');
const secs=t=>t.split(':').reduce((a,b)=>a*60+ +b,0),okT=t=>!t||/^\d{1,4}(:\d{2}){0,2}$/.test(t);
const cutOK=()=>okT(S.from)&&okT(S.to)&&!(S.to&&secs(S.to)<=secs(S.from||'0'));
// Mirrors build_args() in tubesaver.py
const args=()=>{const a=[];
 if(S.k==='music'){a.push('-x','--audio-format',S.af);if(S.af==='mp3')a.push('--audio-quality',S.br+'K');if(S.art==='yes'){a.push('--embed-metadata');if(S.af!=='wav')a.push('--embed-thumbnail')}}
 else{const r=S.q==='best'?'res':'res:'+S.q,w=S.fmt==='webm';
  a.push('-f',w?(S.snd==='off'?'bv[ext=webm]':'bv[ext=webm]+ba[ext=webm]'):S.snd==='off'?'bv':'bv*+ba/b');
  a.push('-S',r+',fps,'+(w?'vcodec:vp9,acodec:opus':'vcodec:h264,acodec:aac'));
  if(S.snd==='on')a.push('--merge-output-format',S.fmt);if(!w)a.push('--remux-video',S.fmt);
  if(S.sub!=='none')a.push('--write-subs','--write-auto-subs','--sub-langs',S.sub,'--embed-subs')}
 if(S.from||S.to)a.push('--download-sections','*'+(S.from||'0')+'-'+(S.to||'inf'),'--force-keyframes-at-cuts');
 if(L.list&&(S.list==='all'||!L.id))a.push('--yes-playlist','--playlist-end','50');else a.push('--no-playlist');
 a.push('--js-runtimes','node');return a};
const command=()=>['yt-dlp',...args(),link()].map(x=>/^[\w.:-]+$/.test(x)?x:'"'+x+'"').join(' ');
const imgURL=n=>'https://i.ytimg.com/vi/'+L.id+'/'+n+'.jpg';
const btn=(g,v,t,x='')=>`<button data-g="${g}" data-v="${v}" aria-pressed="${S[g]===v}" ${x}>${t}</button>`;
const clock=s=>{s=Math.round(s);const h=s/3600|0,m=(s/60|0)%60;return (h?h+':'+String(m).padStart(2,'0'):m)+':'+String(s%60).padStart(2,'0')};

const draw=()=>{
 document.documentElement.dataset.k=S.k;const im=S.k==='image',mu=S.k==='music';
 const turn=shown&&shown!==S.k;shown=S.k;$('mix').classList.toggle('in2',turn);
 if(turn&&!calm)$('flash').animate([{opacity:.85},{opacity:0}],{duration:650,easing:'ease-out'});
 $('tabs').style.setProperty('--i',KINDS.findIndex(x=>x[0]===S.k));
 $('tabs').innerHTML=KINDS.map(([v,t])=>btn('k',v,t)).join('');
 $('mixh').textContent=im?'Pick an image':'Ready-made combinations';
 $('mix').innerHTML=im?Object.entries(IMG).map(([v,[n,d]])=>`<button data-g="img" data-v="${v}" aria-pressed="${S.img===v}"><b>${n}</b><span>${d}</span></button>`).join('')
  :MIX[S.k].map(([n,d,s],i)=>`<button data-m="${i}" aria-pressed="${Object.keys(s).every(x=>S[x]===s[x])}"><b>${n}</b><span>${d}</span></button>`).join('');
 $('mix').querySelectorAll('button').forEach((b,i)=>b.style.animationDelay=i*55+'ms');$('fine').hidden=im;
 const gs=mu?['af','br','art']:['q','fmt','snd','sub'];if(!nativeApp&&L?.list&&L.id)gs.push('list');
 if(mu&&S.af!=='mp3')gs.splice(1,1);
 $('groups').innerHTML=gs.map(g=>`<div><h3>${GROUPS[g][0]}</h3><div class="chips">${GROUPS[g][1].map(([v,t])=>btn(g,v,t,g==='q'&&info?.max&&+v>info.max?'disabled title="Not offered for this video"':'')).join('')}</div></div>`).join('');
 $('cutmsg').textContent=cutOK()?'Leave both empty for the whole thing.':'Use times like 1:20, with To later than From.';
 $('from').classList.toggle('bad',!cutOK());$('to').classList.toggle('bad',!cutOK());
 dock()};
const pack=()=>{const {k,q,fmt,snd,sub,af,br,art,img,from,to}=S;return{k,q,fmt,snd,sub,af,br,art,img,from,to}};
const dock=()=>{
 const im=S.k==='image',mu=S.k==='music',ok=!!L&&!!(im?L.id:cutOK());
 let a,b;
 if(im){a=IMG[S.img][0];b='JPG, '+IMG[S.img][1]}
 else{
  const cut=S.from||S.to,end=S.to?secs(S.to):info?.dur,len=end?end-secs(S.from||'0'):0;
  const rate=mu?{mp3:S.br*.0075,m4a:1,opus:1,wav:10.5}[S.af]:S.q==='best'?0:MB[S.q];
  a=mu?S.af.toUpperCase()+(S.af==='mp3'?', '+S.br+' kbps':''):S.fmt.toUpperCase()+', '+Q.find(x=>x[0]===S.q)[1]+(S.snd==='off'?', silent':'');
  b=(cut?'Part only. ':'')+(rate?(len>0?'About '+Math.max(1,Math.round(rate*len/60))+' MB':'About '+Math.max(1,Math.round(rate))+' MB a minute'):'Size depends on the video')}
 $('sum').children[0].textContent=L?a:'No link yet';$('sum').children[1].textContent=L?b:'Paste a YouTube link above';
 $('open').hidden=token||!ok;if(ok&&!token){$('open').href=im?imgURL(S.img):'http://localhost:8765/#'+encodeURIComponent(JSON.stringify({...pack(),url:link()}));$('open').textContent=im?'Open image':'Download'}
 $('act').hidden=!token&&!!ok;$('act').disabled=!ok;$('act').style.opacity=ok?1:.45;
 $('hint').hidden=!!token||im;
 $('cmdbox').hidden=true;
 if(nativeApp){
  $('open').hidden=$('hint').hidden=true;
  $('act').hidden=false;
  $('act').disabled=saving||!ok||!L?.id;
  $('act').textContent=saving?'Saving…':'Download';
  if(L&&!L.id)$('say').textContent='Paste a single video or Short on Android.';
  return;
 }
 if(!token&&mobileAndroid&&ok&&!im){
  const mode=S.k==='music'?(S.af==='mp3'?4:5):({'1080':1,'480':2,'360':2,'144':2,'1440':3,'2160':3,best:3}[S.q]||0);
  $('open').target='_self';
  $('open').textContent=L.id?'Open app':'Playlist unavailable';
  if(L.id){
   const fallback=encodeURIComponent('https://bibek-cse.github.io/tubesaver/?install=android&url='+encodeURIComponent(link()));
   $('open').href='intent://video/'+L.id+'?mode='+mode+'&settings='+encodeURIComponent(JSON.stringify(pack()))+'#Intent;scheme=tubesaver;package=app.tubesaver;S.browser_fallback_url='+fallback+';end';
  }else $('open').removeAttribute('href');
 }};

const api=async(p,body)=>{const r=await fetch('/api/'+p,{method:'POST',headers:{'Content-Type':'application/json','X-TubeSaver':token},body:JSON.stringify(body)});const j=await r.json();if(!r.ok)throw Error(j.error||'Something went wrong');return j};
const read=(pick=true)=>{
 S.url=$('url').value;L=parse(S.url);info=null;const n=++seq;clearTimeout(timer);
 const im=$('thumb');im.hidden=true;
 if(!S.url.trim())$('say').textContent='Works with videos, Shorts, live replays, YouTube Music and playlists.';
 else if(!L)$('say').textContent="That doesn't look like a YouTube link. Try one from the Share button.";
 else{
  if(pick){S.k=L.k;S.from=S.to=$('from').value=$('to').value='';S.list=L.id?'one':'all';if(L.k==='short'){S.q='1080';S.img='oardefault'}else if(S.img==='oardefault')S.img='maxresdefault'}
  $('say').textContent=L.id==='aqz-KE-bpKQ'?'Example link: Big Buck Bunny, a Creative Commons film. Paste your own over it.':{video:L.id?'Video link found.':'Playlist found.',short:'Short found.',music:'Music link found.'}[L.k]+(L.list&&L.id?' It also carries a playlist.':'');
  if(L.id){im.onload=()=>{im.hidden=im.naturalWidth<=120};im.onerror=()=>im.hidden=true;im.src=imgURL(L.k==='short'?'oardefault':'hqdefault')}
  if(token)timer=setTimeout(async()=>{$('say').textContent='Reading the video details…';
   try{const i=await api('info',{url:link()});if(n!==seq)return;info=i;$('say').textContent=[i.title,i.by,i.dur&&clock(i.dur)].filter(Boolean).join(' · ');if(i.max&&+S.q>i.max)S.q='best'}
   catch(e){if(n!==seq)return;$('say').textContent=e.message}draw()},400)}
 draw()};

const jobBtn=(a,j,t)=>`<button data-a="${a}" data-x="${esc(j.id)}">${t}</button>`;
const jobRow=j=>`<div class="job"><b>${esc(j.name)}</b><small>${esc(j.text||'')}</small><div>${j.state==='run'?jobBtn('cancel',j,'Cancel'):j.state==='done'?jobBtn('play',j,'Open'):jobBtn('retry',j,'Try again')}</div><i style="--p:${+j.pct||0}%"></i></div>`;
let drawn='';
const showJobs=()=>{const h=jobs.length?'<h2>Downloads</h2>'+jobs.map(jobRow).join(''):'';if(h!==drawn)$('jobs').innerHTML=drawn=h};
let polling=false;
const poll=async()=>{if(polling)return;polling=true;let miss=0;
 while(jobs.some(j=>j.state==='run')){await new Promise(r=>setTimeout(r,700));
  try{jobs=(await api('jobs',{})).jobs;miss=0}catch{if(++miss>6){jobs.forEach(j=>{if(j.state==='run'){j.state='err';j.text='Lost contact with the app. Start TubeSaver again and reload this page.'}})}}
  showJobs()}polling=false};
const flash=(b,t)=>{const o=b.textContent;b.textContent=t;setTimeout(()=>{if(b.textContent===t)b.textContent=o},1800)};
const copy=async(b,t)=>{try{await navigator.clipboard.writeText(t);flash(b,'Copied')}catch{flash(b,'Select and copy it')}};

$('copy').onclick=()=>copy($('copy'),command());
if(nativeApp){
 window.tubeProgress=(message,pct,finished)=>{
  saving=!finished;
  $('jobs').innerHTML='<h2>Downloads</h2><div class="job"><b>TubeSaver</b><small role="status">'+esc(message)+'</small><i style="--p:'+Number(pct)+'%"></i></div>';
  dock();
 };
 window.tubeShare=data=>{location.hash=encodeURIComponent(data)};
}
$('act').onclick=async()=>{
 if(nativeApp){
  if(!L?.id||saving)return;
  window.tubeProgress('Preparing download… Keep TubeSaver open.',0,false);
  $('jobs').scrollIntoView({block:'center'});
  window.TubeSaverApp.save(L.id,JSON.stringify(pack()));
  return;
 }
 if(!L||!token)return;
 try{const r=await api('get',{url:link(),name:(info?.title||'YouTube '+(L.id||'playlist'))+' ('+$('sum').children[0].textContent+')',o:pack()});
  jobs.unshift(r);showJobs();$('jobs').scrollIntoView({block:'center'});poll()}
 catch(e){$('say').textContent=e.message;scrollTo({top:0})}};
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;
 if(b.dataset.x)return void api(b.dataset.a,{id:b.dataset.x}).then(r=>{jobs=jobs.map(j=>j.id===r.id?r:j);showJobs();poll()}).catch(e=>{const j=jobs.find(j=>j.id===b.dataset.x);if(j)j.text=e.message;showJobs()});
 let sel;
 if(b.dataset.m){Object.assign(S,MIX[S.k][b.dataset.m][2]);$('from').value=S.from;$('to').value=S.to;sel=`[data-m="${b.dataset.m}"]`}
 else if(b.dataset.g){S[b.dataset.g]=b.dataset.v;sel=`[data-g="${b.dataset.g}"][data-v="${b.dataset.v}"]`}
 else return;
 draw();document.querySelector(sel)?.focus({preventScroll:true});keep()});
$('url').oninput=()=>{read();keep()};
$('clr').onclick=async()=>{let t='';if(token&&!$('url').value)try{t=await navigator.clipboard.readText()}catch{}$('url').value=t;read();$('url').focus();keep()};
for(const i of['from','to'])$(i).oninput=()=>{S[i]=$(i).value.trim();draw();keep()};

const keep=()=>{try{localStorage.reelkeep=JSON.stringify({...S,url:''})}catch{}window.claude?.hot?.snapshot(()=>({S}))};
// A link can arrive from the phone's Share menu or from the website: a bare link, or a link with choices.
const arrive=()=>{
 let t='',o={};
 if(location.hash.length>1)try{t=decodeURIComponent(location.hash.slice(1));if(t[0]==='{'){o=JSON.parse(t);t=String(o.url||'')}}catch{t=''}
 else{const q=new URLSearchParams(location.search);t=['url','text','title'].map(k=>q.get(k)||'').join(' ')}
 const m=t.match(/https?:\/\/\S+/);if(!m||!parse(m[0]))return false;
 history.replaceState(null,'',location.pathname);$('url').value=m[0];read();
 if(KINDS.some(x=>x[0]===o.k)){S.k=o.k;for(const g of['q','fmt','snd','sub','af','br','art'])if(GROUPS[g][1].some(x=>x[0]===o[g]))S[g]=o[g];
  if(Object.prototype.hasOwnProperty.call(IMG,o.img))S.img=o.img;for(const g of['from','to'])if(okT(String(o[g]||'')))$(g).value=S[g]=String(o[g]||'');if(L.list&&L.id)S.list='all'}
 draw();if(token)$('act').focus({preventScroll:true});return true};
addEventListener('hashchange',arrive);
const start=d=>{try{const o=JSON.parse(localStorage.reelkeep||'{}');for(const g of['q','fmt','snd','sub','af','br','art'])if(GROUPS[g][1].some(x=>x[0]===o[g]))S[g]=o[g]}catch{}
 const had=d?.S;if(had)Object.assign(S,had);
 $('url').value=S.url;$('from').value=S.from;$('to').value=S.to;
 if(!token&&!nativeApp){
  const device=/android/i.test(navigator.userAgent)?'android':/windows/i.test(navigator.userAgent)?'windows':'';
  const choose=os=>{
   for(const key of ['android','windows']){
    $(key+'Steps').hidden=key!==os;
    $(key).setAttribute('aria-pressed',String(key===os));
   }

  };
  for(const key of ['android','windows'])$(key).onclick=()=>{choose(key);$(key+'File').click()};

  $('install').hidden=false;
  if(mobileAndroid)$('hint').append(' Android supports single videos and Shorts. Confirm quality in the app.');
  $('install').onclick=()=>{
   choose(device);$('setup').showModal();
   if(device)$(device+'File').click();
  };
  $('guide').onclick=e=>{e.preventDefault();choose(device);$('setup').showModal()};
 }
 const needsInstall=!token&&new URLSearchParams(location.search).get('install')==='android';
 if(!arrive())read(!had);
 if(needsInstall)$('guide').click();
 if(token){api('jobs',{}).then(r=>{jobs=r.jobs;showJobs();poll()}).catch(()=>{});
  api('health',{}).then(r=>{$('warn').hidden=!r.problems.length;$('warn').textContent=r.problems.join(' ')}).catch(()=>{})}
 if(/\.github\.io$/.test(location.hostname)){const l=document.createElement('link');l.rel='manifest';l.href='manifest.webmanifest';document.head.append(l);navigator.serviceWorker?.register('sw.js').catch(()=>{})}};
window.claude?.hot?.ready?window.claude.hot.ready(start):start(window.claude?.hot?.data);
}
</script>
</body>
</html>
'''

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
