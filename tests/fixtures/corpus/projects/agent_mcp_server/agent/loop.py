"""Agent loop: send the conversation to the model, run requested tools, repeat."""


def run(task, tools, model):
    messages = [{"role": "user", "content": task}]
    while True:
        reply = model(messages, tools)
        if not reply.get("tool_calls"):
            return reply["text"]
