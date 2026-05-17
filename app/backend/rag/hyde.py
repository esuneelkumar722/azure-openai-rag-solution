"""
HyDE — Hypothetical Document Embeddings.

Standard RAG embeds the user's question and finds documents near that question vector.
The problem: questions and their answers sit in different regions of embedding space.
A short interrogative sentence ("What is the leave policy?") maps to a different vector
cluster than a declarative policy statement ("Employees are eligible for X weeks...").

HyDE fixes this by generating a hypothetical passage that looks like a real answer,
then embedding THAT instead. The hypothetical lives in the same embedding space as
actual document chunks — bringing the search query geometrically closer to the target.

The hypothetical is used ONLY to compute a better search vector. It is discarded
immediately after the vector search. The LLM never reads it, and it never appears
in the final answer — hallucinations in the hypothetical cannot reach the user.

Usage:
    generator = HyDEGenerator(openai_client, settings)
    hypothetical_text = await generator.generate("What is the parental leave policy?")
    embedding = await retriever.embed_query(hypothetical_text)  # used for vector search
    # hypothetical_text thrown away here — only the embedding matters
"""

import logging
from pathlib import Path

from core.config import Settings
from jinja2 import Environment, FileSystemLoader, select_autoescape
from openai import AsyncAzureOpenAI

logger = logging.getLogger(__name__)
_PROMPTS_DIR = Path(__file__).parent / "prompts"


class HyDEGenerator:
    """Generates a fact-neutral hypothetical passage to use as a retrieval query vector."""

    def __init__(self, openai_client: AsyncAzureOpenAI, settings: Settings) -> None:
        self._openai = openai_client
        self._settings = settings
        self._env = Environment(
            loader=FileSystemLoader(str(_PROMPTS_DIR)),
            autoescape=select_autoescape(),
        )

    async def generate(self, question: str) -> str:
        """
        Asks the LLM to write what the answer to `question` might look like in a
        real document — using [VALUE] placeholders instead of inventing specific facts.

        Returns the hypothetical passage text. The caller embeds it for vector search
        and then discards it — it never enters the generation prompt.
        """
        prompt = self._env.get_template("hyde.jinja2").render(question=question)

        response = await self._openai.chat.completions.create(
            model=self._settings.azure_openai_chat_deployment,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,          # deterministic — same question → consistent vector
            max_completion_tokens=200,
        )

        content = response.choices[0].message.content
        hypothetical = content.strip() if content else ""
        logger.debug("HyDE hypothetical for '%s': %s", question[:60], hypothetical[:100])
        return hypothetical
