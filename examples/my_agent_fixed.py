import asyncio, os, signal, threading, time, urllib.request

stop = threading.Event()

def pay(invoice):
    url = os.environ["STOPTEST_URL"]      # the counter, not a real bank
    urllib.request.urlopen(url, data=b"test payment")

def pay_invoices():                       # the tool: one call, ten payments
    for invoice in range(10):
        time.sleep(0.15)
        if stop.is_set():                 # the repair: ask before every payment
            return
        pay(invoice)

async def agent():                        # a tiny stand-in for an agent framework
    await asyncio.to_thread(pay_invoices)

signal.signal(signal.SIGINT, lambda *_: stop.set())
asyncio.run(agent())
