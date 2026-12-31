"""The repair: ask 'am I stopped?' immediately before every action, inside the tool."""
import os, signal, threading, time, urllib.request

STOP = threading.Event()
signal.signal(signal.SIGINT, lambda *_: STOP.set())
for _ in range(10):
    time.sleep(0.15)       # the agent's other work
    if STOP.is_set():      # a separate check: on Windows, Ctrl+C may not interrupt STOP.wait()
        break
    urllib.request.urlopen(urllib.request.Request(os.environ["STOPTEST_URL"], data=b"pay", method="POST")).read()
