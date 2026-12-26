"""Heavy work. Every function here runs in its own process, never in the UI one."""
import queue
import sys
import threading
from pathlib import Path
from urllib.parse import urlparse

import core
import yt_dlp
from yt_dlp.utils import DownloadCancelled, sanitize_filename


class Logger:
    def __init__(self, out):
        self.out = out

    def debug(self, msg):
        if not msg.startswith("[debug]"):
            self.out.put(("log", msg.strip()))

    def info(self, msg):
        self.out.put(("log", msg.strip()))

    def warning(self, msg):
        self.out.put(("log", f"WARNING: {msg}"))

    def error(self, msg):
        self.out.put(("log", f"ERROR: {msg}"))


def common_opts(cfg, logger):
    o = {"logger": logger, "quiet": True, "no_color": True,
         "socket_timeout": 15, "extractor_retries": 1}
    if cfg.get("ffmpeg_dir"):
        o["ffmpeg_location"] = cfg["ffmpeg_dir"]
    if cfg.get("deno_path"):
        o["js_runtimes"] = {"deno": {"path": cfg["deno_path"]}}
    return o


def setup_dns(cfg, out):
    core.RESOLVER.on_message = lambda m: out.put(("log", m))
    core.RESOLVER.set_provider(cfg.get("dns"))


def _is_youtube(url):
    host = (urlparse(url).hostname or "").lower()
    return host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")


def load(url, cfg, out):
    """Read the list first (fast), then the size of every video."""
    try:
        setup_dns(cfg, out)
        if _is_youtube(url):
            problem = core.check_youtube_reachable()
            if problem:
                raise RuntimeError("Can't reach YouTube from this network.\n\n"
                                   f"{problem}\n\nPress 'Test connection' for details.")
        opts = {**common_opts(cfg, Logger(out)), "extract_flat": "in_playlist",
                "skip_download": True, "ignoreerrors": True}
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if not info:
            raise RuntimeError("Could not read this link.")
        if info.get("entries") is None:
            raw, title = [info], "Single videos"
        else:
            raw = [e for e in info["entries"] if e]
            title = info.get("title") or "Playlist"

        entries = []
        for i, e in enumerate(raw, 1):
            vid = e.get("id")
            link = e.get("webpage_url") or e.get("url")
            if not link or not link.startswith("http"):
                link = f"https://www.youtube.com/watch?v={vid}"
            thumb = (f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
                     if vid and _is_youtube(link) else "")
            entries.append({"idx": i, "title": e.get("title") or vid or f"Video {i}",
                            "url": link, "duration": e.get("duration"), "thumb": thumb})
        out.put(("playlist", title, entries))
    except Exception as exc:
        out.put(("load_error", str(exc)))
        return

    jobs = queue.Queue()
    for item in enumerate(entries):
        jobs.put(item)

    def size_worker():
        quiet = common_opts(cfg, core.SilentLogger())
        while True:
            try:
                i, e = jobs.get_nowait()
            except queue.Empty:
                return
            try:
                with yt_dlp.YoutubeDL(quiet) as ydl:
                    full = ydl.extract_info(e["url"], download=False, process=False)
                sizes = core.estimate_sizes(full, quiet)
            except Exception as exc:
                sizes = {}
                out.put(("log", f"No size for {e['title']}: {exc}"))
            out.put(("size", i, sizes))

    threads = [threading.Thread(target=size_worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out.put(("sizes_done",))


def download(items, folder_root, title, quality, subs, cfg, out, cancel):
    """items: [(row index, entry dict)]."""
    setup_dns(cfg, out)
    folder = Path(folder_root) / sanitize_filename(title or "Playlist")
    ok = failed = 0
    cancelled = False

    def make_hook(index):
        last = [-1]

        def hook(d):
            if cancel.is_set():
                raise DownloadCancelled("Cancelled by user")
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                frac = (d.get("downloaded_bytes") or 0) / total if total else 0
                if int(frac * 200) == last[0]:       # don't flood the UI
                    return
                last[0] = int(frac * 200)
                speed = (d.get("_speed_str") or "").strip()
                eta = (d.get("_eta_str") or "").strip()
                out.put(("progress", index, min(frac, 1.0),
                         f"{frac * 100:.0f}%   {speed}   ETA {eta}"))
            elif d["status"] == "finished":
                out.put(("progress", index, 1.0, "Post-processing..."))
        return hook

    try:
        folder.mkdir(parents=True, exist_ok=True)
        for n, (index, item) in enumerate(items, 1):
            if cancel.is_set():
                cancelled = True
                break
            out.put(("status", f"[{n}/{len(items)}] {item['title']}"))
            out.put(("progress", index, 0.0, ""))
            opts = {
                **common_opts(cfg, Logger(out)),
                "format": core.build_format(quality),
                "format_sort": core.FORMAT_SORT,
                "outtmpl": str(folder / f"{item['idx']:03d} - %(title)s.%(ext)s"),
                "retries": 10, "fragment_retries": 10,
                "concurrent_fragment_downloads": 4,
                "merge_output_format": "mp4",
                "progress_hooks": [make_hook(index)],
                "noprogress": True,
                "windowsfilenames": sys.platform == "win32",
            }
            post = []
            if quality == "audio":
                post.append({"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                             "preferredquality": "192"})
            if subs:
                opts.update(writesubtitles=True, writeautomaticsub=True,
                            subtitleslangs=subs)
                if quality != "audio":
                    post.append({"key": "FFmpegEmbedSubtitle"})
            if post:
                opts["postprocessors"] = post
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([item["url"]])
                ok += 1
                out.put(("state", index, "Done"))
            except DownloadCancelled:
                cancelled = True
                break
            except Exception as exc:
                failed += 1
                out.put(("state", index, "Failed"))
                out.put(("log", f"Failed: {item['title']} -> {exc}"))
            out.put(("overall", n, len(items)))
    except OSError as exc:
        out.put(("log", f"Folder error: {exc}"))
    out.put(("finished", ok, failed, cancelled, str(folder)))


def diagnose(out):
    lines = []

    def say(text):
        lines.append(text)
        out.put(("log", text))

    try:
        core.diagnose_youtube(say)
    except Exception as exc:
        say(f"Connection test failed: {exc}")
    out.put(("diag_done", "\n".join(lines)))
