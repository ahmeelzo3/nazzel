import ctypes
import multiprocessing
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    multiprocessing.freeze_support()
    try:
        import nazzel
        nazzel.main()
    except SystemExit:
        raise
    except BaseException:
        text = traceback.format_exc()
        log = Path(os.environ.get("LOCALAPPDATA", ".")) / "Nazzel-error.log"
        log.write_text(text, encoding="utf-8")
        ctypes.windll.user32.MessageBoxW(0, text[-1500:], "Nazzel - startup error", 16)
