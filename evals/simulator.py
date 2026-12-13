"""A simulated requester for live evaluations.

The simulator knows a hidden persona and answers the agent's latest question using only that
persona, revealing only what is asked. This tests whether the agent asks the RIGHT questions,
because facts it never asks for never reach it. It uses the same provider as the agent
(a smaller model on Groq), at low effort.
"""
import os

from opspilot.config import settings
from opspilot.llm import AnthropicLLM, FallbackLLM, GeminiLLM, GroqLLM

SIM_SYSTEM = """You are role-playing a business user talking to an internal support assistant.
Answer the assistant's latest message in one to three short sentences, in plain language, using ONLY the
facts in your persona. Reveal only what is asked. If the persona doesn't cover the question, say you
don't know. Never mention that you are role-playing. If the assistant asks you to confirm something
that matches your persona, confirm it."""


class Simulator:
    def __init__(self, persona: str, name: str):
        # On Groq the simulator uses a smaller model, which has its own quota, so it does not
        # consume the agent model's tokens. Override with OPSPILOT_SIM_MODEL.
        if settings.llm_backend == "gemini":
            self.llm = GeminiLLM()
        else:
            primary = (GroqLLM(model=os.environ.get("OPSPILOT_SIM_MODEL", "openai/gpt-oss-20b"))
                       if settings.llm_backend == "groq" else AnthropicLLM())
            self.llm = FallbackLLM(primary, GeminiLLM()) if os.environ.get("GEMINI_API_KEY") else primary
        self.persona = persona
        self.name = name

    def answer(self, transcript: list[dict]) -> str:
        convo = "\n".join(f"{'You' if m['author'] == self.name else m['author']}: {m['text']}" for m in transcript)
        text = self.llm.complete_text(SIM_SYSTEM + "\n\nPERSONA:\n" + self.persona,
                                      f"Conversation so far:\n{convo}\n\nWrite your reply.", settings.effort_light)
        return text or "I don't know."
