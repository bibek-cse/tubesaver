#!/usr/bin/env python3
"""TubeSaver: a small local app that saves YouTube links as video, music or images.

Needs: Python 3.10+, ffmpeg, Node.js, and `pip install -U yt-dlp yt-dlp-ejs mutagen`
Run:   python tubesaver.py      then open http://localhost:8765

It listens on this device only. Use it for your own uploads, Creative Commons
videos, and anything you have permission to save.
"""
import json, os, re, secrets, shutil, subprocess, sys, threading, urllib.error, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(os.environ.get("TUBESAVER_PORT", 8765))
TOKEN = secrets.token_urlsafe(24)
HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
_termux = Path.home() / "storage" / "downloads"
OUT = Path(os.environ.get("TUBESAVER_DIR") or (_termux if _termux.exists() else Path.home() / "Downloads") / "TubeSaver")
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


def explain(text):
    errors = [line for line in text.splitlines() if line.startswith("ERROR")]
    if "No module named yt_dlp" in text:
        return "yt-dlp is missing. Run: pip install -U yt-dlp yt-dlp-ejs mutagen"
    if not errors:
        return "The download stopped. Update yt-dlp and try again."
    return re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?([\w-]{11}:\s*)?", "", errors[-1])[:300]


def info(body):
    vid, plist = read_link(body.get("url"))
    if not vid:
        return {"title": "Playlist", "by": "", "dur": 0, "max": 0}
    try:
        r = subprocess.run(YTDLP + ["-J", "--no-playlist", "--js-runtimes", "node", f"https://www.youtube.com/watch?v={vid}"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    except subprocess.TimeoutExpired:
        raise Bad("YouTube took too long to answer. Try again.")
    if r.returncode:
        raise Bad(explain(r.stderr))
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
        job.update(state="done", pct=100, text=f"Saved to {path}{note}")
        return
    raise Bad("YouTube has no image for this link.")


def run_media(job, url, o, plist):
    name = "%(playlist_title).80B/%(playlist_index)03d %(title).150B [%(id)s].%(ext)s" if plist else "%(title).150B [%(id)s].%(ext)s"
    cmd = YTDLP + build_args(o, None, plist) + [
        "--newline", "--no-quiet", "--progress", "--no-simulate", "--no-colors", "--windows-filenames", "--no-mtime",
        "--force-overwrites", "--progress-template",
        "download:@P %(progress.downloaded_bytes)s %(progress.total_bytes,progress.total_bytes_estimate)s %(progress._speed_str)s",
        "--print", "after_move:@F %(filepath)s", "-P", str(OUT), "-o", name, url]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env)
    job["proc"] = p
    if job["stop"]:
        p.terminate()
    tail, files = [], []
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
            tail = (tail + [line])[-60:]
            if line.startswith(("[Merger]", "[ExtractAudio]", "[VideoRemuxer]", "[EmbedThumbnail]", "[EmbedSubtitle]")):
                job["text"] = "Finishing the file…"
    code = p.wait()
    if job["stop"]:
        job.update(state="stop", text="Cancelled")
        return
    if not files:
        raise Bad(explain("\n".join(tail)))
    if shutil.which("termux-media-scan"):
        subprocess.run(["termux-media-scan", *files], capture_output=True)
    text = f"Saved to {files[0]}" if len(files) == 1 else f"Saved {len(files)} files to {Path(files[0]).parent}"
    if code:
        text += ". Some parts failed: " + explain("\n".join(tail))
    job.update(state="done", pct=100, text=text)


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


def get(body):
    vid, plist = read_link(body.get("url"))
    o = read_options(body.get("o"))
    if o["k"] == "image" and not vid:
        raise Bad("A playlist link has no single image. Paste a video link.")
    if o["k"] != "image" and not shutil.which("ffmpeg"):
        raise Bad("ffmpeg is missing. Install it, then start the app again.")
    job_id = secrets.token_hex(8)
    job = JOBS[job_id] = {"state": "run", "pct": 0, "text": "Waiting…", "stop": False, "proc": None}
    threading.Thread(target=work, args=(job, body["url"], o, vid, plist), daemon=True).start()
    return {"id": job_id}


def job_state(body):
    job = JOBS.get(str(body.get("id")))
    if not job:
        raise Bad("That download is no longer listed.")
    return {k: job[k] for k in ("state", "pct", "text")}


def cancel(body):
    job = JOBS.get(str(body.get("id")))
    if job:
        job["stop"] = True
        if job["proc"] and job["proc"].poll() is None:
            job["proc"].terminate()
    return {"ok": True}


ROUTES = {"/api/info": info, "/api/get": get, "/api/job": job_state, "/api/cancel": cancel}


class Handler(BaseHTTPRequestHandler):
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

if __name__ == "__main__":
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        sys.exit(f"Port {PORT} is busy. TubeSaver may already be running: http://localhost:{PORT}")
    print(f"TubeSaver is running: http://localhost:{PORT}\nFiles go to {OUT}\nPress Ctrl+C to stop.")
    if not _termux.exists() and not os.environ.get("TUBESAVER_NO_BROWSER"):
        webbrowser.open(f"http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
