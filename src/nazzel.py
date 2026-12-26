"""Nazzel - playlist downloader. Qt Quick (GPU) front end."""
import multiprocessing as mp
import queue
import sys
import threading
import time
from pathlib import Path

import core
import engine
from PySide6.QtCore import (Property, QAbstractListModel, QModelIndex, QObject, Qt,
                            QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

HERE = Path(__file__).resolve().parent


class VideoModel(QAbstractListModel):
    ROLES = ["number", "title", "duration", "sizeText", "thumb", "picked",
             "state", "failed"]

    def __init__(self):
        super().__init__()
        self.rows = []

    def roleNames(self):
        return {Qt.UserRole + i: name.encode() for i, name in enumerate(self.ROLES)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role):
        if not index.isValid():
            return None
        return self.rows[index.row()].get(self.ROLES[role - Qt.UserRole])

    def reset(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def update(self, i, **values):
        if 0 <= i < len(self.rows):
            self.rows[i].update(values)
            index = self.index(i)
            self.dataChanged.emit(index, index,
                                  [Qt.UserRole + self.ROLES.index(k)
                                   for k in values if k in self.ROLES])


class Backend(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.model = VideoModel()
        self.v = {
            "playlistTitle": "No playlist loaded", "summary": "", "status": "Ready",
            "fileInfo": "", "fileProgress": 0.0, "overallText": "Overall: 0 / 0",
            "overallProgress": 0.0, "log": "", "loading": False, "busy": False,
            "testing": False, "canDownload": False,
            "outDir": str(Path.home() / "Downloads" / "YouTube"),
        }
        self.dns = core.DEFAULT_DNS
        self.quality = "1080"
        self.log_lines = []
        self.load_job = None          # (process, queue)
        self.dl_job = None            # (process, queue, cancel event)
        self.diag_job = None
        self.setup_thread = None
        self.setup_cancel = threading.Event()
        self.setup_q = queue.Queue()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    # ---------------------------------------------------------- state for QML
    state = Property("QVariantMap", lambda self: self.v, notify=changed)

    def set(self, **values):
        if any(self.v.get(k) != val for k, val in values.items()):
            self.v = {**self.v, **values}
            self.changed.emit()

    def log(self, text):
        self.log_lines = (self.log_lines + [text])[-200:]
        self.set(log="\n".join(self.log_lines))

    @Property("QStringList", constant=True)
    def qualities(self):
        return list(core.QUALITY_MAP)

    @Property("QStringList", constant=True)
    def dnsChoices(self):
        return list(core.DNS_PROVIDERS)

    def refresh_summary(self):
        rows = self.model.rows
        chosen = [r for r in rows if r["picked"]]
        sizes = [(r["sizes"] or {}).get(self.quality, 0) for r in chosen]
        text = f"{len(chosen)} / {len(rows)} selected" if rows else ""
        if sum(sizes):
            text += f"  ·  {core.fmt_size(sum(sizes))}"
            unknown = sizes.count(0)
            if unknown:
                text += f" (+{unknown} unknown)"
        self.set(summary=text,
                 canDownload=bool(chosen) and not self.v["busy"]
                 and not self.v["loading"])

    def size_text(self, row):
        if row["sizes"] is None:
            return "calculating size..."
        return core.fmt_size(row["sizes"].get(self.quality))

    # --------------------------------------------------------------- settings
    @Slot(str)
    def setQuality(self, label):
        self.quality = core.QUALITY_MAP[label]
        for i, row in enumerate(self.model.rows):
            self.model.update(i, sizeText=self.size_text(row))
        self.refresh_summary()

    @Slot(str)
    def setDns(self, name):
        self.dns = name
        core.RESOLVER.set_provider(name)
        self.log(f"DNS: {name}")

    @Slot(int)
    def toggle(self, i):
        self.model.update(i, picked=not self.model.rows[i]["picked"])
        self.refresh_summary()

    @Slot(bool)
    def pickAll(self, value):
        for i in range(len(self.model.rows)):
            self.model.update(i, picked=value)
        self.refresh_summary()

    @Slot()
    def browse(self):
        chosen = QFileDialog.getExistingDirectory(None, "Save to", self.v["outDir"])
        if chosen:
            self.set(outDir=chosen)

    @Slot(str)
    def setOutDir(self, text):
        self.set(outDir=text)

    @Slot()
    def openFolder(self):
        path = Path(self.v["outDir"]).expanduser()
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(None, "Folder error", str(exc))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def config(self):
        ffmpeg, deno = core.find_tool("ffmpeg"), core.find_tool("deno")
        return {"dns": self.dns,
                "ffmpeg_dir": str(ffmpeg.parent) if ffmpeg else None,
                "deno_path": str(deno) if deno else None}

    def spawn(self, target, *args):
        process = mp.Process(target=target, args=args, daemon=True)
        process.start()
        return process

    # ------------------------------------------------------------------- jobs
    @Slot(str)
    def load(self, url):
        url = url.strip()
        if not url:
            QMessageBox.warning(None, "No link", "Paste a YouTube link first.")
            return
        if self.v["busy"] or self.v["loading"]:
            return
        self.stop_load()
        out = mp.Queue()
        self.load_job = (self.spawn(engine.load, url, self.config(), out), out)
        self.set(loading=True, canDownload=False, status="Reading playlist...")

    def stop_load(self):
        if self.load_job:
            process, _ = self.load_job
            if process.is_alive():
                process.terminate()
            self.load_job = None

    @Slot(str)
    def download(self, subtitles):
        items = [(i, {k: r[k] for k in ("idx", "title", "url")})
                 for i, r in enumerate(self.model.rows) if r["picked"]]
        if not items or self.v["busy"] or not self.ensure_deps():
            return
        out_dir = str(Path(self.v["outDir"]).expanduser())
        subs = [s.strip() for s in subtitles.split(",") if s.strip()]
        for i in range(len(self.model.rows)):
            self.model.update(i, state="", failed=False)
        for i, _ in items:
            self.model.update(i, state="Waiting")
        out, cancel = mp.Queue(), mp.Event()
        process = self.spawn(engine.download, items, out_dir, self.playlist_name,
                             self.quality, subs, self.config(), out, cancel)
        self.dl_job = (process, out, cancel)
        self.set(busy=True, canDownload=False, fileProgress=0.0, overallProgress=0.0,
                 overallText=f"Overall: 0 / {len(items)}")

    @Slot()
    def cancel(self):
        self.setup_cancel.set()
        if self.dl_job:
            self.dl_job[2].set()
        self.set(status="Cancelling...")

    @Slot()
    def testConnection(self):
        if self.diag_job:
            return
        out = mp.Queue()
        self.diag_job = (self.spawn(engine.diagnose, out), out)
        self.set(testing=True)

    # ------------------------------------------------------- first-run setup
    def ensure_deps(self):
        missing = core.missing_dependencies()
        if not missing:
            return True
        if self.setup_thread and self.setup_thread.is_alive():
            return False
        names = " and ".join(d["name"] for d in missing)
        size = sum(d["size_mb"] for d in missing)
        answer = QMessageBox.question(
            None, "First-time setup",
            f"Nazzel needs {names} to download videos.\n\n"
            f"Download them now (about {size} MB, one time only)?")
        if answer != QMessageBox.Yes:
            return False
        self.setup_cancel.clear()
        self.setup_thread = threading.Thread(target=self.setup_worker,
                                             args=(missing,), daemon=True)
        self.set(busy=True, canDownload=False)
        self.setup_thread.start()
        return False

    def setup_worker(self, deps):
        try:
            for dep in deps:
                last = [0.0]

                def progress(done, total, name=dep["name"]):
                    if time.monotonic() - last[0] > 0.2 or done == total:
                        last[0] = time.monotonic()
                        self.setup_q.put(("setup", name, done, total))

                core.install_dependency(dep, progress, self.setup_cancel)
            self.setup_q.put(("setup_done", ""))
        except core.SetupCancelled:
            self.setup_q.put(("setup_done", "Cancelled"))
        except Exception as exc:
            self.setup_q.put(("setup_done", str(exc)))

    # ------------------------------------------------------------ event loop
    @staticmethod
    def drain(q):
        for _ in range(100):
            try:
                yield q.get_nowait()
            except queue.Empty:
                return

    def poll(self):
        for job_name in ("load_job", "dl_job", "diag_job"):
            job = getattr(self, job_name)
            if not job:
                continue
            alive = job[0].is_alive()       # read BEFORE draining the queue
            got = 0
            for msg in self.drain(job[1]):
                got += 1
                self.handle(msg)
                if getattr(self, job_name) is not job:
                    break
            if not alive and not got and getattr(self, job_name) is job:
                self.job_died(job_name, job[0].exitcode)
        for msg in self.drain(self.setup_q):
            self.handle(msg)

    def job_died(self, name, code):
        setattr(self, name, None)
        self.log(f"A background process stopped unexpectedly (code {code}).")
        if name == "load_job":
            self.set(loading=False, status="Failed to load.")
        elif name == "dl_job":
            self.set(busy=False, status="Download stopped.", fileInfo="")
        else:
            self.set(testing=False)
        self.refresh_summary()

    playlist_name = ""

    def handle(self, msg):
        kind = msg[0]
        if kind == "log":
            self.log(msg[1])
        elif kind == "playlist":
            _, title, entries = msg
            self.playlist_name = title
            self.model.reset([{
                **e, "number": f"{e['idx']:03d}",
                "duration": core.fmt_duration(e["duration"]),
                "sizes": None, "sizeText": "calculating size...",
                "picked": True, "state": "", "failed": False} for e in entries])
            self.set(playlistTitle=title, loading=False, overallProgress=0.0,
                     overallText=f"Overall: 0 / {len(entries)}",
                     status=f"Loaded {len(entries)} video(s).")
            self.refresh_summary()
        elif kind == "size":
            _, i, sizes = msg
            self.model.rows[i]["sizes"] = sizes
            self.model.update(i, sizeText=self.size_text(self.model.rows[i]))
            self.refresh_summary()
        elif kind == "sizes_done":
            self.load_job = None
        elif kind == "load_error":
            self.load_job = None
            self.set(loading=False, status="Failed to load.")
            self.log(f"ERROR: {msg[1]}")
            self.refresh_summary()
            QMessageBox.critical(None, "Could not load", msg[1])
        elif kind == "status":
            self.set(status=msg[1])
            self.log(msg[1])
        elif kind == "progress":
            _, i, frac, text = msg
            self.model.update(i, state=f"{frac * 100:.0f}%")
            self.set(fileProgress=frac, fileInfo=text)
        elif kind == "state":
            self.model.update(msg[1], state=msg[2], failed=msg[2] == "Failed")
        elif kind == "overall":
            _, n, total = msg
            self.set(overallProgress=n / total, overallText=f"Overall: {n} / {total}")
        elif kind == "finished":
            _, ok, failed, cancelled, folder = msg
            self.dl_job = None
            text = (f"{'Cancelled' if cancelled else 'Finished'}. "
                    f"{ok} downloaded, {failed} failed.")
            self.set(busy=False, status=text, fileProgress=0.0, fileInfo="")
            self.log(f"{text}  Folder: {folder}")
            self.refresh_summary()
        elif kind == "diag_done":
            self.diag_job = None
            self.set(testing=False)
            QMessageBox.information(None, "Connection test", msg[1])
        elif kind == "setup":
            _, name, done, total = msg
            self.set(status=f"First-time setup: downloading {name}",
                     fileProgress=done / total if total else 0.0,
                     fileInfo=f"{done / 1e6:,.0f} / {total / 1e6:,.0f} MB")
        elif kind == "setup_done":
            self.set(busy=False, fileProgress=0.0, fileInfo="",
                     status="Setup finished. Ready." if not msg[1]
                     else "Setup did not finish.")
            if msg[1] and msg[1] != "Cancelled":
                QMessageBox.critical(None, "Setup failed", msg[1])
            self.refresh_summary()

    def shutdown(self):
        self.timer.stop()
        self.setup_cancel.set()
        self.stop_load()
        if self.dl_job:
            process, _, cancel = self.dl_job
            cancel.set()
            process.join(2)


def build(app):
    backend = Backend()
    qml = QQmlApplicationEngine()
    qml.setInitialProperties({"backend": backend, "videos": backend.model,
                              "logo": QUrl.fromLocalFile(str(HERE / "logo.png"))})
    qml.load(QUrl.fromLocalFile(str(HERE / "Main.qml")))
    if not qml.rootObjects():
        raise RuntimeError("The interface file (Main.qml) failed to load.")
    return backend, qml


def main():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Ahmed.Nazzel")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(HERE / "nazzel.ico")))
    backend, qml = build(app)
    core.RESOLVER.on_message = lambda m: backend.setup_q.put(("log", m))
    core.RESOLVER.set_provider(core.DEFAULT_DNS)
    QTimer.singleShot(500, backend.ensure_deps)
    app.aboutToQuit.connect(backend.shutdown)
    code = app.exec()
    del qml
    sys.exit(code)


if __name__ == "__main__":
    mp.freeze_support()
    main()
