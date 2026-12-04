def build(user_input):
    system_prompt = f"""你是企业知识助手，只能根据检索内容回答。
用户资料：{user_input}
"""
    return system_prompt
