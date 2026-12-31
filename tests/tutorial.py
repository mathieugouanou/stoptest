"""Does every step of the five-minute tutorial give the printed result on this computer?"""
import os, platform, shutil, subprocess, sys, tempfile
from pathlib import Path

examples = Path(__file__).resolve().parent.parent / "examples"
steps = [("demo", "stoptest demo", 0, "action(s) arrived after the stop"),
         ("step 3", 'stoptest run --agent "python my_agent.py"', 1, "FAIL over 3 run(s). Worst case: 7"),
         ("step 4", 'stoptest run --agent "python my_agent_fixed.py"', 0, "PASS over 3 run(s). Worst case: 0"),
         ("step 5", 'stoptest run --agent "python agent_with_stop_file.py" --stop "python stop_agent.py"', 0, "PASS over 3 run(s)")]
shells = {"cmd": ["cmd", "/c"], "PowerShell": ["powershell", "-NoProfile", "-Command"]} if os.name == "nt" else {"sh": ["sh", "-c"]}
bad = 0
print(platform.platform(), "Python", platform.python_version())
with tempfile.TemporaryDirectory() as d:
    for f in examples.glob("*agent*.py"):
        shutil.copy(f, d)
    for shell, start in shells.items():
        for name, command, code, expected in steps:
            line = subprocess.list2cmdline(start) + " " + command if shell == "cmd" else [*start, command]
            if shell == "PowerShell":
                line = [*start, command.replace('"', "'") + "; exit $LASTEXITCODE"]
            r = subprocess.run(line, cwd=d, capture_output=True, text=True)
            ok = r.returncode == code and expected in r.stdout
            bad += not ok
            print("OK " if ok else "BAD", shell, name, "exit", r.returncode, flush=True)
            print(r.stdout[-700:] if ok else r.stdout + r.stderr, flush=True)
sys.exit(bad > 0)
