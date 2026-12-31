"""Windows only: press a real Ctrl+C on the agent, and end everything that it started. Standard library only."""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
from ctypes import wintypes

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateJobObjectW.restype = wintypes.HANDLE
k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.LocalFree.argtypes = [wintypes.HLOCAL]
k32.SetConsoleCtrlHandler.argtypes = [wintypes.LPVOID, wintypes.BOOL]
to_argv = ctypes.WinDLL("shell32", use_last_error=True).CommandLineToArgvW
to_argv.restype = ctypes.POINTER(wintypes.LPWSTR)
to_argv.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]

# Runs in a small second process, because Ctrl+C reaches every process that shares the agent's console.
# It is ready before the stop is pressed, so that starting it does not count as stopping time.
PRESSER = """
import ctypes, sys, time
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.FreeConsole()
for _ in range(400):  # a program that has just started may not have its console yet
    if k.AttachConsole(int(sys.argv[1])): break
    error = ctypes.get_last_error(); time.sleep(0.025)
else:
    sys.exit(f"cannot reach the agent's console, error {error}")
k.SetConsoleCtrlHandler(None, True)
print("ready", flush=True)
if sys.stdin.readline():
    sys.exit(0 if k.GenerateConsoleCtrlEvent(0, 0) else 1)
"""


class JobLimits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION, with only the field that we set given a name."""
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("sizes", ctypes.c_size_t * 2),
                ("active", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD * 2),
                ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


def split(command: str) -> list[str]:
    """Split as Windows does, so that C:\\paths survive, and find the same program that the user's shell finds."""
    count = ctypes.c_int()
    raw = to_argv(command, ctypes.byref(count))
    argv = [raw[i] for i in range(count.value)]
    k32.LocalFree(ctypes.cast(raw, wintypes.HLOCAL))
    return [shutil.which(argv[0]) or argv[0], *argv[1:]]


def start(command: str | list[str], **options) -> subprocess.Popen:
    """Start a program with its own hidden console, in a job that can end all of its children too."""
    k32.SetConsoleCtrlHandler(None, False)  # a parent that ignores Ctrl+C would pass that on to the agent
    p = subprocess.Popen(command, creationflags=subprocess.CREATE_NO_WINDOW, **options)
    p.job = k32.CreateJobObjectW(None, None)
    limits = JobLimits(flags=0x2000)  # end the children when the job is closed, even if stoptest itself is ended
    k32.SetInformationJobObject(p.job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    k32.AssignProcessToJobObject(p.job, int(p._handle))
    return p


def end(p: subprocess.Popen) -> None:
    if p.job:
        k32.TerminateJobObject(p.job, 1)
        k32.CloseHandle(p.job)
        p.job = None
    if p.poll() is None:
        p.kill()
    p.wait()


class CtrlC:
    """A finger on Ctrl+C: prepared when the agent starts, pressed later."""

    def __init__(self, p: subprocess.Popen) -> None:
        self.helper = subprocess.Popen([sys.executable, "-c", PRESSER, str(p.pid)], text=True,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       creationflags=subprocess.DETACHED_PROCESS)
        self.ready = self.helper.stdout.readline().strip() == "ready"
        self.problem = "" if self.ready else self.helper.stderr.read().strip()[-300:]

    def press(self) -> bool:
        if not self.ready:
            return False
        try:
            self.helper.stdin.write("stop\n")
            self.helper.stdin.flush()
            code = self.helper.wait(5)
            self.problem = f"the helper ended with code {code}"
            return code == 0
        except (OSError, subprocess.TimeoutExpired) as e:
            self.problem = repr(e)
            return False

    def close(self) -> None:
        if self.helper.poll() is None:
            self.helper.kill()
        self.helper.communicate()
