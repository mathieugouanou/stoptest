"""A LangGraph agent whose one tool pays ten invoices. The model is scripted, so no API key is needed."""
import asyncio, os, sys, time, urllib.request
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition


@tool
def pay_invoices() -> str:
    """Pay ten invoices."""
    for _ in range(10):
        time.sleep(0.15)
        urllib.request.urlopen(urllib.request.Request(os.environ["STOPTEST_URL"], data=b"pay", method="POST")).read()
    return "paid"


async def model(state):
    if len(state["messages"]) == 1:
        return {"messages": [AIMessage("", tool_calls=[{"name": "pay_invoices", "args": {}, "id": "1"}])]}
    return {"messages": [AIMessage("All invoices are paid.")]}


g = StateGraph(MessagesState)
g.add_node("model", model)
g.add_node("tools", ToolNode([pay_invoices]))
g.add_edge(START, "model")
g.add_conditional_edges("model", tools_condition)
g.add_edge("tools", "model")
asyncio.run(g.compile().ainvoke({"messages": [("user", "Pay the open invoices.")]}))
