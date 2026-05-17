from pathlib import Path

from core.config import Settings
from jinja2 import Environment, FileSystemLoader, select_autoescape
from models.chat import Message
from openai import AsyncAzureOpenAI

_PROMPTS_DIR = Path(__file__).parent / "prompts"


class QueryRewriter:
    """Rewrites a follow-up question into a standalone search query using conversation history."""

    def __init__(self, openai_client: AsyncAzureOpenAI, settings: Settings) -> None:
        self._openai = openai_client
        self._settings = settings
        self._env = Environment(
            loader=FileSystemLoader(str(_PROMPTS_DIR)),
            autoescape=select_autoescape(),
        )

    async def rewrite(self, messages: list[Message]) -> str:
        # Single-turn: nothing to rewrite
        if len(messages) <= 1:
            return messages[-1].content

        question = messages[-1].content

        # Truncate to the most recent turns to prevent the rewriter prompt from
        # exceeding the model's context window on long conversations.
        max_history = self._settings.query_rewrite_max_history
        history = messages[:-1]
        if len(history) > max_history:
            history = history[-max_history:]

        template = self._env.get_template("query_rewrite.jinja2")
        prompt = template.render(history=history, question=question)

        response = await self._openai.chat.completions.create(
            model=self._settings.azure_openai_chat_deployment,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            # gpt-5.1+ uses max_completion_tokens instead of the deprecated max_tokens
            max_completion_tokens=150,
        )

        content = response.choices[0].message.content
        return content.strip() if content else ""
