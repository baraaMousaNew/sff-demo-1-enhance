"""Stopping test runs started from the GUI."""
import subprocess
import sys


def kill_process_tree(process):
    """End process and everything it started (pytest-xdist workers included).

    Popen.terminate only ends the parent on Windows, which leaves parallel workers sending requests.
    """
    if process is None or process.poll() is not None:
        return
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
        except (OSError, subprocess.SubprocessError):
            pass
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            pass
