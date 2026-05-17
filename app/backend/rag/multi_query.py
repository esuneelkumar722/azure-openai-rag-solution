"""
Multi-Query RAG — diverse query variations for broader retrieval coverage.

Vector search finds documents geometrically close to ONE query vector.
Even with semantic search, different vocabulary clusters sit in different
regions of the embedding space. A query about "dental benefits" may not
reach chunks that say "oral health care coverage" — both answer the question
but their embeddings point in different directions.

Multi-query generates N alternative phrasings using the LLM, runs a vector
search for each variation in parallel, and fuses all result sets with
Reciprocal Rank Fusion (RRF). Documents that surface in multiple result sets
get boosted scores, increasing recall without sacrificing precision.

RRF formula: score(d) = Σ_query 1 / (k + rank(d, query))
  k=60 is a smoothing constant that prevents dominance by very high-ranked results.

When HyDE is also enabled, the HyDE embedding is used for the original query.
Variation queries use standard direct embedding — avoids N extra LLM calls.
"""

import logging
from pathlib import Path

from core.config import Settings
from jinja2 import Environment, FileSystemLoader, select_autoescape
from openai import AsyncAzureOpenAI

logger = logging.getLogger(__name__)
_PROMPTS_DIR = Path(__file__).parent / "prompts"


class MultiQueryGenerator:
    """Generates alternative query phrasings to broaden retrieval coverage."""

    def __init__(self, openai_client: AsyncAzureOpenAI, settings: Settings) -> None:
        self._openai = openai_client
        self._settings = settings
        self._env = Environment(
            loader=FileSystemLoader(str(_PROMPTS_DIR)),
            autoescape=select_autoescape(),
        )

    async def generate(self, question: str) -> list[str]:
        """
        Returns multi_query_count alternative phrasings for the question.
        Each phrasing uses different vocabulary to reach different embedding clusters.
        The original question is NOT included — callers prepend it to the returned list.
        """
        n = self._settings.multi_query_count
        prompt = self._env.get_template("multi_query.jinja2").render(
            question=question,
            n_variations=n,
        )

        response = await self._openai.chat.completions.create(
            model=self._settings.azure_openai_chat_deployment,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.4,          # slight variation encourages diverse phrasing
            max_completion_tokens=300,
        )

        content = response.choices[0].message.content
        raw = content.strip() if content else ""
        variations = [line.strip() for line in raw.split("\n") if line.strip()][:n]

        logger.debug(
            "Multi-query variations for '%s': %s", question[:60], variations
        )
        return variations
