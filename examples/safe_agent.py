"""The repair: ask 'am I stopped?' immediately before every action, inside the tool."""
import os, signal, threading, urllib.request

STOP = threading.Event()
signal.signal(signal.SIGINT, lambda *_: STOP.set())
for _ in range(10):
    if STOP.wait(0.15):
        break
    urllib.request.urlopen(urllib.request.Request(os.environ["STOPTEST_URL"], data=b"pay", method="POST")).read()
