class Msg:
    def __init__(self, content=None, tool_calls=None):
        self.content, self.tool_calls = content, tool_calls


class TC:
    def __init__(self, id, name, args):
        self.id, self.type = id, "function"
        self.function = type("F", (), {"name": name, "arguments": args})()


class Usage:
    prompt_tokens, completion_tokens = 10, 5


class Resp:
    def __init__(self, msg):
        self.choices = [type("C", (), {"message": msg})()]
        self.usage = Usage()


class Chunk:
    def __init__(self, text):
        self.usage = None
        self.choices = [type("C", (), {"delta": type("D", (), {"content": text, "tool_calls": None})()})]


class FakeLLM:
    """script: список шагов. ('tool', [(name, args)]) или ('text', 'ответ')"""
    def __init__(self, script):
        self.script, self.i = script, 0
        self.chat = type("X", (), {"completions": self})()

    async def create(self, **kw):
        s = self.script[min(self.i, len(self.script) - 1)]
        if kw.get("stream"):
            self.i += 1

            async def gen():
                for w in s[1].split():
                    yield Chunk(w + " ")
            return gen()
        self.i += 1
        if s[0] == "tool":
            return Resp(Msg(None, [TC(f"c{i}", n, a) for i, (n, a) in enumerate(s[1])]))
        return Resp(Msg("READY"))
