#!/usr/bin/env python3
"""Shared logic: formats, DNS over HTTPS, ffmpeg/deno setup."""

from __future__ import annotations

import copy
import http.client
import io
import ipaddress
import json
import os
import queue
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import quote

# A windowed (no console) EXE has no stdout/stderr; make sure writes can't crash.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

try:
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled, sanitize_filename
except ImportError:
    sys.exit('Missing packages. Run: pip install -U "yt-dlp[default]" ')


# --------------------------------------------------------------------------
# Quality presets
# --------------------------------------------------------------------------
QUALITY_MAP = {
    "Best available": "best",
    "2160p (4K)": "2160",
    "1440p": "1440",
    "1080p": "1080",
    "720p": "720",
    "480p": "480",
    "360p": "360",
    "Audio only (MP3)": "audio",
}


def build_format(quality: str) -> str:
    if quality == "audio":
        return "bestaudio/best"
    if quality == "best":
        return "bestvideo+bestaudio/best"
    h = int(quality)
    return f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"


def fmt_duration(seconds) -> str:
    if not seconds:
        return "--:--"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def open_folder(path: Path) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


# --------------------------------------------------------------------------
# First-run dependency manager (ffmpeg + deno), Windows only.
#   ffmpeg/ffprobe : merge video+audio, MP3 conversion, subtitle embedding
#   deno           : JavaScript runtime yt-dlp needs for YouTube
# Files are downloaded once into %LOCALAPPDATA%\YTPlaylistDownloader\bin.
# --------------------------------------------------------------------------
IS_WIN = sys.platform == "win32"
EXE_EXT = ".exe" if IS_WIN else ""
APP_NAME = "YTPlaylistDownloader"

DEPENDENCIES = [
    {
        "name": "ffmpeg",
        "tools": ["ffmpeg", "ffprobe"],
        "size_mb": 200,
        "url": "https://github.com/yt-dlp/FFmpeg-Builds/releases/latest/download/"
               "ffmpeg-master-latest-win64-gpl.zip",
    },
    {
        "name": "deno",
        "tools": ["deno"],
        "size_mb": 45,
        "url": "https://github.com/denoland/deno/releases/latest/download/"
               "deno-x86_64-pc-windows-msvc.zip",
    },
]


class SetupCancelled(Exception):
    pass


def check_youtube_reachable(url: str = "https://www.youtube.com/robots.txt",
                            timeout: float = 8.0) -> str | None:
    """Return None if YouTube answers normally, otherwise a short reason.

    Networks that block YouTube often just drop the connection, which makes
    yt-dlp wait for minutes with no error. Testing first gives a fast answer.
    """
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(4096)
    except Exception as exc:
        reason = getattr(exc, "reason", None) or exc
        return f"{type(exc).__name__}: {reason}"
    if b"User-agent" not in body:
        return "The network returned an unexpected page instead of YouTube."
    return None


# --------------------------------------------------------------------------
# Custom DNS over HTTPS, like the "Secure DNS" setting in Chrome/Edge.
# Name lookups go to Google/Cloudflare on port 443 instead of the network's own
# DNS server. This only helps when the block is done through DNS.
# --------------------------------------------------------------------------
# (server IP, certificate hostname, path). We connect to the IP directly, so
# finding the DoH server never depends on the local DNS.
DNS_PROVIDERS: dict[str, list[tuple[str, str, str]] | None] = {
    "System default": None,
    "Google DNS (DoH)": [("8.8.8.8", "dns.google", "/resolve"),
                         ("8.8.4.4", "dns.google", "/resolve")],
    "Cloudflare DNS (DoH)": [("1.1.1.1", "cloudflare-dns.com", "/dns-query"),
                             ("1.0.0.1", "cloudflare-dns.com", "/dns-query")],
}
DEFAULT_DNS = "Google DNS (DoH)"


class _PinnedHTTPS(http.client.HTTPSConnection):
    """HTTPS to a fixed IP while verifying the certificate for `hostname`."""

    def __init__(self, ip, hostname, port=443, timeout=5.0, context=None):
        super().__init__(hostname, port, timeout=timeout,
                         context=context or ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _valid_ipv4(values) -> list[str]:
    out: list[str] = []
    for v in values:
        try:
            ip = ipaddress.IPv4Address(v)
        except ValueError:
            continue
        if not ip.is_unspecified and str(ip) not in out:
            out.append(str(ip))
    return out


def doh_lookup(provider_name: str, host: str, context=None,
               port: int = 443) -> tuple[list[str], int]:
    """Resolve `host` (IPv4) through a DoH provider -> (addresses, ttl seconds).

    Raises OSError when none of the provider's servers can be reached.
    """
    last: Exception | None = None
    for ip, hostname, path in DNS_PROVIDERS[provider_name] or []:
        conn = _PinnedHTTPS(ip, hostname, port=port, context=context)
        try:
            conn.request("GET", f"{path}?name={quote(host)}&type=A",
                         headers={"Accept": "application/dns-json",
                                  "User-Agent": APP_NAME})
            resp = conn.getresponse()
            body = resp.read(65536)
            if resp.status != 200:
                raise OSError(f"HTTP {resp.status} from {hostname}")
            data = json.loads(body)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            last = exc
            continue
        finally:
            conn.close()
        answers = [a for a in data.get("Answer", []) if a.get("type") == 1]
        ips = _valid_ipv4(a.get("data") for a in answers)
        ttl = min([int(a.get("TTL", 60)) for a in answers] or [60])
        return ips, ttl
    raise OSError(f"DNS-over-HTTPS server not reachable ({last})")


class DoHResolver:
    """Hooks socket.getaddrinfo so name lookups can go through DNS-over-HTTPS.

    Everything that uses sockets in this process (yt-dlp, urllib) is covered.
    If the DoH server can't be reached, or has no answer, the normal system
    lookup is used, so turning this on can never make things worse than before.
    """

    MAX_FAILS = 3

    def __init__(self):
        self.system_getaddrinfo = socket.getaddrinfo
        self.provider: str | None = None
        self.on_message = None
        self._cache: dict[str, tuple[float, list[str]]] = {}
        self._fails = 0
        self._lock = threading.Lock()
        socket.getaddrinfo = self._getaddrinfo

    def _say(self, text: str):
        if self.on_message:
            try:
                self.on_message(text)
            except Exception:
                pass

    def set_provider(self, name: str | None):
        with self._lock:
            self.provider = name if DNS_PROVIDERS.get(name) else None
            self._cache.clear()
            self._fails = 0

    @staticmethod
    def _normalize(host, family, flags) -> str | None:
        """The name to look up, or None when the system DNS should handle it."""
        if isinstance(host, (bytes, bytearray)):
            host = bytes(host).decode("ascii", "ignore")
        if not isinstance(host, str) or not host:
            return None
        if family not in (0, socket.AF_INET) or flags & socket.AI_PASSIVE:
            return None
        host = host.strip(".").lower()
        if ("." not in host or host == "localhost"
                or host.endswith((".local", ".localhost"))):
            return None
        try:
            ipaddress.ip_address(host)
            return None                      # already an IP address
        except ValueError:
            pass
        try:
            return host.encode("idna").decode("ascii")
        except UnicodeError:
            return None

    def _lookup(self, host: str) -> list[str]:
        with self._lock:
            hit = self._cache.get(host)
            provider = self.provider
        if hit and hit[0] > time.monotonic():
            return hit[1]
        try:
            ips, ttl = doh_lookup(provider, host)
        except OSError as exc:
            with self._lock:
                self._fails += 1
                give_up = self._fails >= self.MAX_FAILS and self.provider == provider
                if give_up:
                    self.provider = None
            if give_up:
                self._say(f"{provider} is not reachable on this network, so the "
                          f"system DNS is used instead. ({exc})")
            return []
        with self._lock:
            self._fails = 0
            self._cache[host] = (time.monotonic() + min(max(ttl, 30), 300), ips)
        return ips

    def _getaddrinfo(self, host, port, family=0, type=0, proto=0, flags=0):
        if self.provider is not None:
            name = self._normalize(host, family, flags)
            ips = self._lookup(name) if name else []
            if ips:
                try:
                    port_n = 0 if port is None else int(port)
                except (TypeError, ValueError):
                    port_n = None            # service name like "https": let the OS do it
                if port_n is not None:
                    socktype = type or socket.SOCK_STREAM
                    if not proto:
                        proto = (socket.IPPROTO_TCP if socktype == socket.SOCK_STREAM
                                 else socket.IPPROTO_UDP
                                 if socktype == socket.SOCK_DGRAM else 0)
                    return [(socket.AF_INET, socktype, proto, "", (ip, port_n))
                            for ip in ips]
        return self.system_getaddrinfo(host, port, family, type, proto, flags)


RESOLVER = DoHResolver()


def _looks_fake(ip: str) -> bool:
    """Private/loopback answers for a public site usually mean a block page."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return a.is_private or a.is_loopback or a.is_unspecified or a.is_link_local


def diagnose_youtube(log, host: str = "www.youtube.com", port: int = 443,
                     context=None) -> None:
    """Find out which layer blocks YouTube: DNS, the connection, or the TLS handshake."""
    log(f"--- Connection test for {host} ---")

    # 1) the network's own DNS
    sys_ips: list[str] = []
    try:
        infos = RESOLVER.system_getaddrinfo(host, port, socket.AF_INET,
                                            socket.SOCK_STREAM)
        sys_ips = sorted({i[4][0] for i in infos})
        log(f"1) Network DNS answered: {', '.join(sys_ips)}")
    except OSError as exc:
        log(f"1) Network DNS failed: {exc}")
    fake = [ip for ip in sys_ips if _looks_fake(ip)]
    if fake:
        log("   That is a private/local address, so the network is probably "
            "redirecting YouTube to a block page.")

    # 2) Google DNS over HTTPS
    doh_ips: list[str] = []
    try:
        doh_ips, _ = doh_lookup("Google DNS (DoH)", host)
        log(f"2) Google DNS (DoH) answered: {', '.join(doh_ips) or 'no address'}")
    except OSError as exc:
        log(f"2) Google DNS (DoH) not reachable: {exc}")

    # 3) can we open a connection to YouTube's servers?
    target_ips = [ip for ip in (doh_ips or sys_ips) if not _looks_fake(ip)][:2]
    tcp_ip = None
    for ip in target_ips:
        t0 = time.monotonic()
        try:
            with socket.create_connection((ip, port), timeout=6):
                pass
            tcp_ip = ip
            log(f"3) Connecting to {ip}:{port} ... OK ({time.monotonic() - t0:.1f}s)")
            break
        except OSError as exc:
            log(f"3) Connecting to {ip}:{port} ... FAILED ({exc})")

    # 4) does the secure (TLS) handshake for that site name go through?
    tls_ok, tls_err = False, None
    if tcp_ip:
        ctx = context or ssl.create_default_context()
        try:
            with socket.create_connection((tcp_ip, port), timeout=6) as s:
                with ctx.wrap_socket(s, server_hostname=host):
                    tls_ok = True
            log("4) Secure (TLS) handshake ... OK")
        except ssl.SSLCertVerificationError as exc:
            tls_err = "cert"
            log(f"4) Secure handshake ... certificate not trusted ({exc.verify_message})")
        except OSError as exc:
            tls_err = "cut"
            log(f"4) Secure handshake ... FAILED ({exc})")

    log("Result:")
    if not target_ips:
        if fake:
            log("• The network's DNS redirects YouTube and Google DNS can't be "
                "reached either. The network blocks it; use another connection "
                "(for example a phone hotspot).")
        else:
            log("• YouTube's name can't be resolved at all. Check your internet "
                "connection, or try another network.")
    elif tls_ok:
        if fake or not sys_ips:
            log("• DNS-level block: the network's DNS gives a wrong or no answer, "
                "but YouTube itself is reachable. Set DNS to 'Google DNS (DoH)' "
                "and press Load.")
        else:
            log("• YouTube is reachable from here. If loading still fails, copy the "
                "log and send it.")
    elif tcp_ip is None:
        log("• The connection to YouTube's servers is dropped (IP-level block). "
            "Changing DNS can't fix this; use another connection.")
    elif tls_err == "cert":
        log("• The network intercepts secure connections (its own certificate is "
            "used). Changing DNS can't fix this; use another connection.")
    else:
        log("• The connection opens but is cut during the secure handshake, which "
            "is typical of a filter that checks the site name. Changing DNS can't "
            "fix this; use another connection.")


def bin_dir() -> Path:
    if IS_WIN:
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        root = Path.home() / ".local" / "share"
    return root / APP_NAME / "bin"


def find_tool(name: str) -> Path | None:
    """Look in our own bin folder first, then on PATH."""
    local = bin_dir() / f"{name}{EXE_EXT}"
    if local.is_file():
        return local
    found = shutil.which(name)
    return Path(found) if found else None


def missing_dependencies() -> list[dict]:
    if not IS_WIN:  # on Linux/macOS the user installs ffmpeg with their package manager
        return []
    return [d for d in DEPENDENCIES
            if any(find_tool(t) is None for t in d["tools"])]


def install_dependency(dep: dict, on_progress, cancel: threading.Event) -> None:
    """Download dep['url'] (a zip), pull out the wanted .exe files into bin_dir()."""
    target = bin_dir()
    target.mkdir(parents=True, exist_ok=True)
    part = target / f"{dep['name']}.zip.part"
    req = urllib.request.Request(
        dep["url"], headers={"User-Agent": f"Mozilla/5.0 ({APP_NAME})"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp, open(part, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if cancel.is_set():
                    raise SetupCancelled()
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                on_progress(done, total)

        if total and done != total:
            raise RuntimeError("The download was cut off before it finished.")
        if not zipfile.is_zipfile(part):
            raise RuntimeError("The downloaded file is not a valid zip archive.")

        wanted = {f"{t}{EXE_EXT}".lower() for t in dep["tools"]}
        found = set()
        with zipfile.ZipFile(part) as zf:
            for info in zf.infolist():
                name = Path(info.filename).name.lower()
                if info.is_dir() or name not in wanted:
                    continue
                dest = target / name              # basename only: no path traversal
                tmp = target / (name + ".tmp")
                with zf.open(info) as src, open(tmp, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                tmp.replace(dest)
                found.add(name)

        missing = wanted - found
        if missing:
            raise RuntimeError(f"Missing in archive: {', '.join(sorted(missing))}")
    finally:
        part.unlink(missing_ok=True)


FORMAT_SORT = ["lang", "res", "vcodec:h264", "acodec:aac"]


class SilentLogger:
    def debug(self, msg): pass
    info = warning = error = debug


def fmt_size(n) -> str:
    if not n:
        return "size unknown"
    return f"~{n / 1e9:.2f} GB" if n >= 1e9 else f"~{n / 1e6:.0f} MB"


def estimate_sizes(info: dict, base_opts: dict) -> dict:
    """Bytes per quality, using the same format selection as the download."""
    sizes = {}
    duration = info.get("duration") or 0
    for quality in QUALITY_MAP.values():
        if quality == "audio":
            sizes[quality] = int(duration * 192_000 / 8)   # MP3 192 kbps
            continue
        opts = {**base_opts, "format": build_format(quality),
                "format_sort": FORMAT_SORT, "simulate": True}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                res = ydl.process_ie_result(copy.deepcopy(info), download=False)
            total = 0
            for f in res.get("requested_formats") or [res]:
                n = f.get("filesize") or f.get("filesize_approx") or (
                    (f.get("tbr") or 0) * 1000 / 8 * duration)
                if not n:
                    total = 0
                    break
                total += n
            sizes[quality] = int(total)
        except Exception:
            sizes[quality] = 0
    return sizes


