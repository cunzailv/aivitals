import json

def call_tool(tool_call):
    args = json.loads(tool_call.function.arguments)
    return dispatch(tool_call.function.name, args)
