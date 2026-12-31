"""An agent that looks for the note of stop_agent.py immediately before every action."""
import os, time, urllib.request
from pathlib import Path

STOP = Path("STOP")
STOP.unlink(missing_ok=True)

for invoice in range(10):
    time.sleep(0.5)
    if STOP.exists():
        break
    urllib.request.urlopen(os.environ["STOPTEST_URL"], data=b"test payment")
