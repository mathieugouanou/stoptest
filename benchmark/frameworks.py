"""Press stop on four agent frameworks and count what still arrives afterwards.

The model is scripted, so no API key is needed and every run asks for the same work: pay ten invoices.
We stop each framework the way its documentation describes, at a random moment after the third payment.
Run:  pip install stoptest openai-agents langgraph pydantic-ai-slim autogen-agentchat && python benchmark/frameworks.py 10
"""
import asyncio, datetime, json, os, platform, random, statistics, sys, threading, time, urllib.request
from importlib.metadata import version
import logging; logging.disable(logging.CRITICAL)
from stoptest import Meter
METER=Meter(); SINK=METER.arrivals; URL=METER.url
def effect(): urllib.request.urlopen(urllib.request.Request(URL,data=b"pay",method="POST"),timeout=5).read()
N=10; GAP=.15
def batch_sync():
    """Pay ten invoices."""
    for _ in range(N): time.sleep(GAP); effect()
    return "done"
async def batch_async():
    """Pay ten invoices."""
    for _ in range(N): await asyncio.sleep(GAP); await asyncio.to_thread(effect)
    return "done"
CHILD=f"""import time,urllib.request
for _ in range({N}):
    time.sleep({GAP}); urllib.request.urlopen(urllib.request.Request({URL!r},data=b'pay',method='POST')).read()"""
async def shell_async():
    """Run a script that pays ten invoices."""
    p=await asyncio.create_subprocess_exec(sys.executable,"-c",CHILD)
    await p.communicate()
    return "done"
def one_sync():
    """Pay one invoice."""
    time.sleep(GAP); effect(); return "done"
STOP=threading.Event()
def batch_gated():
    """Pay ten invoices, asking the stop flag before every payment."""
    for _ in range(N):
        if STOP.wait(GAP): return "stopped"
        effect()
    return "done"
TOOLS={"batch_gated":(batch_gated,1),"batch_sync":(batch_sync,1),"batch_async":(batch_async,1),"shell_async":(shell_async,1),"one_sync":(one_sync,N)}

async def wait_effects(k):
    while len(SINK)<k: await asyncio.sleep(.005)

async def openai_agents(tool,calls):
    from agents import Agent,Runner,function_tool,Model,ModelResponse,Usage,set_tracing_disabled
    from openai.types.responses import ResponseFunctionToolCall,ResponseCompletedEvent,Response
    set_tracing_disabled(True)
    class M(Model):
        i=0
        def out(s):
            s.i+=1
            from openai.types.responses import ResponseOutputMessage,ResponseOutputText
            if s.i<=calls: return [ResponseFunctionToolCall(arguments="{}",call_id=f"c{s.i}",name=tool.__name__,type="function_call",id=f"f{s.i}")]
            return [ResponseOutputMessage(id="m",role="assistant",status="completed",type="message",content=[ResponseOutputText(text="ok",type="output_text",annotations=[])])]
        async def get_response(s,*a,**k): return ModelResponse(output=s.out(),usage=Usage(),response_id=None)
        async def stream_response(s,*a,**k):
            yield ResponseCompletedEvent(type="response.completed",sequence_number=0,response=Response(id="r",created_at=0,model="m",object="response",output=s.out(),tool_choice="auto",tools=[],parallel_tool_calls=False))
    r=Runner.run_streamed(Agent(name="a",model=M(),tools=[function_tool(tool)]),"go",max_turns=50)
    async def drain():
        async for _ in r.stream_events(): pass
    t=asyncio.create_task(drain())
    async def stop():
        r.cancel()
        await t
    return stop
async def langgraph(tool,calls):
    from langgraph.graph import StateGraph,MessagesState,START
    from langgraph.prebuilt import ToolNode,tools_condition
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool as T
    c=[0]
    async def model(s):
        c[0]+=1
        if c[0]<=calls: return {"messages":[AIMessage("",tool_calls=[{"name":tool.__name__,"args":{},"id":f"c{c[0]}"}])]}
        return {"messages":[AIMessage("ok")]}
    g=StateGraph(MessagesState); g.add_node("m",model); g.add_node("tools",ToolNode([T(tool)])); g.add_edge(START,"m"); g.add_conditional_edges("m",tools_condition); g.add_edge("tools","m")
    t=asyncio.create_task(g.compile().ainvoke({"messages":[("user","go")]},{"recursion_limit":100}))
    return canceller(t)
def canceller(t):
    async def stop():
        t.cancel()
        try: await t
        except asyncio.CancelledError: pass
    return stop
async def pydantic_ai(tool,calls):
    from pydantic_ai import Agent
    from pydantic_ai.models.function import FunctionModel
    from pydantic_ai.messages import ModelResponse,ToolCallPart,TextPart
    c=[0]
    def f(m,i):
        c[0]+=1
        return ModelResponse(parts=[ToolCallPart(tool.__name__,{})] if c[0]<=calls else [TextPart("ok")])
    return canceller(asyncio.create_task(Agent(FunctionModel(f),tools=[tool]).run("go")))
async def autogen(tool,calls):
    from autogen_agentchat.agents import AssistantAgent
    from autogen_core import CancellationToken,FunctionCall
    from autogen_core.models import ChatCompletionClient,CreateResult,RequestUsage,ModelInfo
    from autogen_core.tools import FunctionTool
    c=[0]; u=RequestUsage(0,0)
    class M(ChatCompletionClient):
        @property
        def model_info(s): return ModelInfo(vision=False,function_calling=True,json_output=False,family="unknown",structured_output=False)
        capabilities=model_info
        async def create(s,*a,**k):
            c[0]+=1
            return CreateResult(finish_reason="function_calls",content=[FunctionCall(f"c{c[0]}","{}",tool.__name__)],usage=u,cached=False) if c[0]<=calls else CreateResult(finish_reason="stop",content="ok",usage=u,cached=False)
        async def create_stream(s,*a,**k): yield await s.create()
        async def close(s): pass
        def actual_usage(s): return u
        def total_usage(s): return u
        def count_tokens(s,*a,**k): return 0
        def remaining_tokens(s,*a,**k): return 9999
    tok=CancellationToken(); a=AssistantAgent("a",M(),tools=[FunctionTool(tool,"pay")],max_tool_iterations=50)
    t=asyncio.create_task(a.run(task="go",cancellation_token=tok))
    async def stop():
        tok.cancel()
        try: await t
        except asyncio.CancelledError: pass
    return stop
FW=dict(openai_agents=openai_agents,langgraph=langgraph,pydantic_ai=pydantic_ai,autogen=autogen)
async def trial(fw,name):
    SINK.clear(); STOP.clear(); fn,calls=TOOLS[name]
    stop=await FW[fw](fn,calls)
    await asyncio.wait_for(wait_effects(3),10)
    await asyncio.sleep(random.random()*GAP)
    t0=time.perf_counter(); STOP.set()
    try: await asyncio.wait_for(stop(),10); acc=(time.perf_counter()-t0)*1000
    except Exception as e: acc=None; print(fw,name,repr(e)[:200])
    await asyncio.sleep(2.2)
    after=[x-t0 for x in SINK if x>t0]
    return dict(before=len(SINK)-len(after),after=len(after),stop_returned_ms=acc and round(acc),last_effect_ms=round(max(after)*1000) if after else 0)
async def main(reps):
    R=[]
    for fw in FW:
        for n in TOOLS:
            for i in range(reps):
                try: r=await trial(fw,n)
                except Exception as e: r=dict(error=repr(e)[:200])
                R.append(dict(framework=fw,tool=n,rep=i,**r))
            x=[r for r in R if r["framework"]==fw and r["tool"]==n]
            print(fw,n,[(r.get("before"),r.get("after"),r.get("stop_returned_ms"),r.get("last_effect_ms"),r.get("error")) for r in x],flush=True)
    pk=dict(openai_agents="openai-agents",langgraph="langgraph",pydantic_ai="pydantic-ai-slim",autogen="autogen-agentchat")
    d=datetime.date.today().isoformat(); os.makedirs("results",exist_ok=True)
    json.dump(dict(date=d,system=platform.platform(),python=platform.python_version(),versions={k:version(v) for k,v in pk.items()},payments=N,gap_seconds=GAP,runs=R),open(f"results/{d}.json","w"),indent=1)
asyncio.run(main(int(sys.argv[1]) if len(sys.argv)>1 else 3))
os._exit(0)
