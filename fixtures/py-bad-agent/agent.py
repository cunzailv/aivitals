from tools import call_tool

def run_agent(llm, tools, state):
    while True:
        msg = llm.invoke(state)
        if msg.tool_calls:
            result = call_tool(msg.tool_calls[0])
            state.append(result)
        else:
            return msg.content
