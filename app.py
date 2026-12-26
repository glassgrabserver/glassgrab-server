"""GlassGrab - سيرفر تحميل فيديوهات تيك توك وانستجرام."""
import os, re, shutil, tempfile, threading, time, uuid
from pathlib import Path
from urllib.parse import urlparse

import requests
from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory
import yt_dlp

BASE = Path(__file__).resolve().parent
WORK = Path(tempfile.gettempdir()) / "glassgrab"
WORK.mkdir(exist_ok=True)
COOKIES = BASE / "cookies.txt"
HOSTS = ("tiktok.com", "instagram.com")
TTL = 6 * 60 * 60
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
APP_NAME = (os.environ.get("APP_NAME") or "GlassGrab").strip()[:40] or "GlassGrab"
TIKWM_HOSTS = ("https://www.tikwm.com/api/", "https://tikwm.com/api/")
_resolved = {}

app = Flask(__name__, static_folder=None)
jobs, thumbs, lock = {}, {}, threading.Lock()


@app.after_request
def cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return resp


@app.route("/api/<path:_any>", methods=["OPTIONS"])
def preflight(_any):
    return ("", 204)


def clean_url(raw):
    m = re.search(r"https?://[^\s\"'<>]+", str(raw or ""))
    if not m:
        return None
    try:
        p = urlparse(m.group(0))
        host = (p.hostname or "").lower()
        if p.port or p.username or "\\" in m.group(0):
            return None
    except ValueError:
        return None
    if not any(host == h or host.endswith("." + h) for h in HOSTS):
        return None
    return p._replace(scheme="https").geturl()


def ydl_opts(**extra):
    o = {"quiet": True, "no_warnings": True, "noplaylist": False, "socket_timeout": 25,
         "allowed_extractors": [".*tiktok.*", "instagram.*"], "playlistend": 20,
         "http_headers": {"User-Agent": UA}}
    if COOKIES.exists():
        o["cookiefile"] = str(COOKIES)
    o.update(extra)
    return o


def friendly(err):
    s = str(err).lower()
    if any(k in s for k in ("login", "cookies", "private", "empty media")):
        return "المحتوى خاص أو يتطلب تسجيل دخول"
    if "no video" in s or "no formats" in s:
        return "لا يوجد فيديو في هذا الرابط"
    if any(k in s for k in ("404", "not available", "removed")):
        return "الفيديو غير موجود أو تم حذفه"
    if "timed out" in s or "connection" in s:
        return "تعذر الاتصال، تأكد من الإنترنت"
    return "تعذر جلب الفيديو، جرّب تاني بعد شوية"


def sweep():
    now = time.time()
    with lock:
        for k, j in list(jobs.items()):
            if now - j["t"] > TTL and j["state"] in ("done", "error"):
                shutil.rmtree(WORK / k, ignore_errors=True)
                jobs.pop(k)
        for k, (_, t) in list(thumbs.items()):
            if now - t > TTL:
                thumbs.pop(k)


def body_url():
    if not request.is_json:
        abort(415)
    data = request.get_json(silent=True) or {}
    return data, clean_url(data.get("url"))


def tikwm(url, tries=2):
    last = None
    for _ in range(tries):
        for host in TIKWM_HOSTS:
            try:
                r = requests.post(host, data={"url": url, "hd": 1}, timeout=30,
                                  headers={"User-Agent": UA, "Referer": "https://www.tikwm.com/"})
                if r.status_code in (403, 429):
                    last = RuntimeError("tikwm %s HTTP %s" % (host, r.status_code))
                    continue
                r.raise_for_status()
                j = r.json()
                if j.get("code") != 0:
                    last = RuntimeError(j.get("msg") or "tikwm error")
                    continue
                d = j.get("data") or {}
                if not d:
                    last = RuntimeError("tikwm empty")
                    continue
                return d
            except Exception as e:
                last = e
        time.sleep(1.5)
    raise last or RuntimeError("tikwm failed")


def tikwm_cached(url):
    hit = _resolved.get(url)
    if hit and time.time() - hit[1] < 900:
        return hit[0]
    d = tikwm(url)
    if len(_resolved) > 200:
        _resolved.clear()
    _resolved[url] = (d, time.time())
    return d


def tikwm_abs(path):
    if not path:
        return None
    return path if path.startswith("http") else "https://www.tikwm.com" + path


def tikwm_download(job_id, url, quality, job):
    d = tikwm_cached(url)
    out = WORK / job_id
    out.mkdir(exist_ok=True)
    images = d.get("images") or []
    targets = []
    if quality == "audio":
        m = tikwm_abs(d.get("music"))
        if m:
            targets.append((m, "mp3"))
    elif images:
        for i, img in enumerate(images, 1):
            targets.append((img, "img%02d.jpg" % i))
    else:
        picks = []
        for k in ("hdplay", "play", "wmplay"):
            u = tikwm_abs(d.get(k))
            if u and u not in picks:
                picks.append(u)
        if not picks:
            raise RuntimeError("no video")
        targets.append((picks, "mp4"))
    author = (d.get("author") or {}).get("unique_id") or "tiktok"
    author = re.sub(r"[^A-Za-z0-9._-]+", "_", author)[:30] or "tiktok"
    vid = str(d.get("id") or job_id)[:24]
    made = []
    for n, (src, ext) in enumerate(targets, 1):
        name = "%s_%s" % (author, vid) + (("_%d" % n) if len(targets) > 1 else "") + "." + ext
        dest = out / name
        sources = src if isinstance(src, list) else [src]
        last = None
        for one in sources:
            try:
                with requests.get(one, stream=True, timeout=90, allow_redirects=True,
                                  headers={"User-Agent": UA, "Referer": "https://www.tikwm.com/"}) as r:
                    r.raise_for_status()
                    size = int(r.headers.get("Content-Length") or 0)
                    got = 0
                    with open(dest, "wb") as f:
                        for chunk in r.iter_content(262144):
                            if not chunk:
                                continue
                            f.write(chunk)
                            got += len(chunk)
                            if size:
                                job["progress"] = min(99, int(got * 100 / size))
                if dest.exists() and dest.stat().st_size > 10000:
                    last = None
                    break
                last = RuntimeError("too small: %s bytes from %s" % (dest.stat().st_size if dest.exists() else 0, one))
            except Exception as e:
                last = RuntimeError("%s: %s" % (one, e))
        if last is not None:
            raise last
        made.append(dest)
    if not made:
        raise RuntimeError("no video")
    job.update(state="done", progress=100,
               files=[{"name": p.name, "size": p.stat().st_size} for p in made])


@app.post("/api/info")
def info():
    sweep()
    _, url = body_url()
    if not url:
        return jsonify(error="الصق رابط تيك توك أو انستجرام صحيح"), 400
    platform = "instagram" if "instagram.com" in urlparse(url).hostname else "tiktok"
    if platform == "tiktok":
        try:
            d = tikwm_cached(url)
            images = d.get("images") or []
            return jsonify(
                url=url, platform="tiktok",
                title=(d.get("title") or "فيديو").strip()[:180],
                author=(d.get("author") or {}).get("unique_id") or "",
                duration=int(d.get("duration") or 0),
                count=len(images) or 1,
                thumbnail=_thumb_token(tikwm_abs(d.get("origin_cover") or d.get("cover"))),
                ffmpeg=bool(shutil.which("ffmpeg")),
            )
        except Exception as e:
            app.logger.warning("tikwm info failed: %s", e)
    try:
        with yt_dlp.YoutubeDL(ydl_opts()) as y:
            d = y.extract_info(url, download=False)
    except Exception as e:
        app.logger.warning("info failed: %s", e)
        return jsonify(error=friendly(e)), 502
    entries = [x for x in (d.get("entries") or []) if x]
    first = entries[0] if entries else d
    return jsonify(
        url=url, platform=platform,
        title=(d.get("description") or d.get("title") or "فيديو").strip()[:180],
        author=d.get("uploader") or first.get("uploader") or d.get("channel") or "",
        duration=int(first.get("duration") or 0),
        count=len(entries) or 1,
        thumbnail=_thumb_token(first.get("thumbnail") or d.get("thumbnail")),
        ffmpeg=bool(shutil.which("ffmpeg")),
    )


def _thumb_token(src):
    if not src:
        return None
    token = uuid.uuid4().hex
    with lock:
        thumbs[token] = (src, time.time())
    return "/api/thumb/" + token


@app.get("/api/thumb/<token>")
def thumb(token):
    item = thumbs.get(token)
    if not item:
        abort(404)
    try:
        r = requests.get(item[0], timeout=15, headers={"User-Agent": UA})
        r.raise_for_status()
    except requests.RequestException:
        abort(502)
    ctype = r.headers.get("Content-Type", "").split(";")[0]
    if ctype not in ("image/jpeg", "image/png", "image/webp"):
        abort(415)
    return Response(r.content, mimetype=ctype)


def ytdlp_download(job_id, url, quality, job):
    out = WORK / job_id
    out.mkdir(exist_ok=True)

    def hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total:
                job["progress"] = min(99, int(d.get("downloaded_bytes", 0) * 100 / total))
            job["speed"] = d.get("speed") or 0
        elif d["status"] == "finished":
            job["progress"] = 99

    ff = bool(shutil.which("ffmpeg"))
    nw = "[format_id!*=download]"
    extra = {"outtmpl": str(out / "%(uploader).30B_%(id)s.%(ext)s"), "progress_hooks": [hook],
             "restrictfilenames": False, "windowsfilenames": True,
             "format_sort": ["res", "vcodec:h264", "acodec:aac"]}
    if quality == "audio":
        extra["format"] = "ba/b"
        extra["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                    "preferredquality": "192"}]
    else:
        cap = "[height<=?1280]" if quality == "sd" else ""
        single = "b" + nw + cap + "/b" + cap + "/b"
        extra["format"] = ("bv*" + nw + cap + "+ba/" + single) if ff else single
        extra["merge_output_format"] = "mp4"
    try:
        with yt_dlp.YoutubeDL(ydl_opts(**extra)) as y:
            y.download([url])
        files = sorted(p for p in out.iterdir() if p.is_file() and p.suffix not in (".part", ".ytdl"))
        if not files:
            raise RuntimeError("no video")
        job.update(state="done", progress=100,
                   files=[{"name": p.name, "size": p.stat().st_size} for p in files])
    except Exception as e:
        app.logger.warning("download failed: %s", e)
        job.update(state="error", error=friendly(e))
    job["t"] = time.time()


def run_job(job_id, url, quality, platform):
    job = jobs[job_id]
    if platform == "tiktok":
        try:
            tikwm_download(job_id, url, quality, job)
        except Exception as e:
            app.logger.warning("tikwm download failed: %s", e)
            # لو tikwm رفض الطلب، جرّب yt-dlp كخطة بديلة
            ytdlp_download(job_id, url, quality, job)
            if job.get("state") == "error":
                job["detail"] = str(e)[:300]
        job["t"] = time.time()
        return
    ytdlp_download(job_id, url, quality, job)


@app.post("/api/download")
def download():
    data, url = body_url()
    quality = data.get("quality", "hd")
    if not url or quality not in ("hd", "sd", "audio"):
        return jsonify(error="طلب غير صالح"), 400
    platform = "instagram" if "instagram.com" in urlparse(url).hostname else "tiktok"
    with lock:
        if sum(j["state"] == "running" for j in jobs.values()) >= 3:
            return jsonify(error="انتظر انتهاء التحميلات الحالية"), 429
        job_id = uuid.uuid4().hex
        jobs[job_id] = {"state": "running", "progress": 0, "speed": 0, "files": [], "t": time.time()}
    threading.Thread(target=run_job, args=(job_id, url, quality, platform), daemon=True).start()
    return jsonify(id=job_id)


@app.get("/api/jobs/<job_id>")
def job_status(job_id):
    j = jobs.get(job_id)
    if not j:
        return jsonify(error="انتهت صلاحية التحميل"), 404
    return jsonify({k: v for k, v in j.items() if k != "t"})


@app.get("/api/file/<job_id>/<int:n>")
def get_file(job_id, n):
    j = jobs.get(job_id)
    if not j or j["state"] != "done" or n >= len(j["files"]):
        abort(404)
    return send_file(WORK / job_id / j["files"][n]["name"], as_attachment=True)


@app.get("/api/health")
def health():
    return jsonify(ok=True, ffmpeg=bool(shutil.which("ffmpeg")), version="1.0")


def branded(text):
    """يستبدل اسم التطبيق في الصفحة حسب APP_NAME لكل سيرفر."""
    if APP_NAME == "GlassGrab":
        return text
    return text.replace("GlassGrab", APP_NAME)


NO_STORE = "no-store, no-cache, must-revalidate, max-age=0"


@app.get("/")
def index():
    html = (BASE / "static" / "index.html").read_text(encoding="utf-8")
    resp = Response(branded(html), mimetype="text/html")
    resp.headers["Cache-Control"] = NO_STORE
    resp.headers["Pragma"] = "no-cache"
    return resp


@app.get("/<path:name>")
def static_files(name):
    path = BASE / "static" / name
    if name in ("index.html", "manifest.webmanifest", "sw.js"):
        if not path.exists():
            abort(404)
        mime = {"index.html": "text/html", "sw.js": "application/javascript",
                "manifest.webmanifest": "application/manifest+json"}[name]
        body = branded(path.read_text(encoding="utf-8")) if name != "sw.js" else path.read_text(encoding="utf-8")
        resp = Response(body, mimetype=mime)
        # الصفحة وملف الـservice worker لازم يتقرأوا من السيرفر كل مرة
        resp.headers["Cache-Control"] = NO_STORE
        resp.headers["Pragma"] = "no-cache"
        return resp
    resp = send_from_directory(BASE / "static", name)
    resp.headers["Cache-Control"] = "public, max-age=60, must-revalidate"
    return resp


if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", 7860))
    app.run(host=host, port=port, threaded=True)
