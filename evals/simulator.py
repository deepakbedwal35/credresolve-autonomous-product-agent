"""A simulated requester for live evaluations.

The simulator knows a hidden persona and answers the agent's latest question using only that
persona, revealing only what is asked. This tests whether the agent asks the RIGHT questions,
because facts it never asks for never reach it.
"""
from opspilot.config import settings

SIM_SYSTEM = """You are role-playing a business user talking to an internal support assistant.
Answer the assistant's latest message in one to three short sentences, in plain language, using ONLY the
facts in your persona. Reveal only what is asked. If the persona doesn't cover the question, say you
don't know. Never mention that you are role-playing. If the assistant asks you to confirm something
that matches your persona, confirm it."""


class Simulator:
    def __init__(self, persona: str, name: str):
        import anthropic
        self.client = anthropic.Anthropic(max_retries=3)
        self.persona = persona
        self.name = name

    def answer(self, transcript: list[dict]) -> str:
        convo = "\n".join(f"{'You' if m['author'] == self.name else m['author']}: {m['text']}" for m in transcript)
        resp = self.client.beta.messages.create(
            model=settings.model,
            max_tokens=1000,
            system=SIM_SYSTEM + "\n\nPERSONA:\n" + self.persona,
            messages=[{"role": "user", "content": f"Conversation so far:\n{convo}\n\nWrite your reply."}],
            output_config={"effort": settings.effort_light},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            return "I don't know."
        return "".join(b.text for b in resp.content if b.type == "text").strip() or "I don't know."
