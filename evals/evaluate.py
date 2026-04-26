"""
RAG Evaluation using Azure AI Evaluation SDK.

Measures answer quality against ground truth Q&A pairs using three evaluators:
  - Groundedness: does the answer stick to what the retrieved sources say?

# TODO — Safety Evaluation (implement after current features are complete):
#
# Extend this with adversarial/safety evaluation using:
#   from azure.ai.evaluation.simulator import AdversarialSimulator, AdversarialScenario
#   from azure.ai.evaluation import ContentSafetyEvaluator
#
# The AdversarialSimulator generates automatic jailbreak and harmful content
# prompts. ContentSafetyEvaluator scores responses on Violence, SelfHarm,
# Sexual, and Hate severity (VeryLow / Low / Medium / High).
#
# Add to evals/safety_evaluate.py (separate file so quality and safety
# evaluations run independently):
#   simulator = AdversarialSimulator(azure_ai_project=project_config)
#   outputs = await simulator(
#       scenario=AdversarialScenario.ADVERSARIAL_QA,
#       target=call_rag_endpoint,
#       max_simulation_results=50,
#   )
#   for output in outputs:
#       score = ContentSafetyEvaluator()(
#           query=output["query"], response=output["response"]
#       )
  - Relevance:    does the answer actually address the question?
  - Completeness: does the answer cover the key points in the expected answer?

Usage:
    pip install "azure-ai-evaluation>=1.0.0"
    python evals/evaluate.py --endpoint http://localhost:8000

The script calls the live /chat/stream endpoint, collects responses,
then scores them with GPT-4o acting as the evaluator judge.
"""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("evaluate")

_GROUND_TRUTH_FILE = Path(__file__).parent / "ground_truth.jsonl"
_RESULTS_FILE = Path(__file__).parent / "eval_results.jsonl"


# ---------------------------------------------------------------------------
# Step 1 — Collect live answers from the RAG endpoint
# ---------------------------------------------------------------------------

async def _collect_answer(client: httpx.AsyncClient, endpoint: str, question: str) -> dict:
    """Calls /chat/stream and accumulates the full answer + citations."""
    full_text = ""
    citations = []

    async with client.stream(
        "POST",
        f"{endpoint}/chat/stream",
        json={"messages": [{"role": "user", "content": question}]},
        timeout=60,
    ) as response:
        response.raise_for_status()
        async for line in response.aiter_lines():
            if not line.strip():
                continue
            try:
                chunk = json.loads(line)
                if chunk["type"] == "delta":
                    full_text += chunk["content"]
                elif chunk["type"] == "citations":
                    citations = chunk["citations"]
            except json.JSONDecodeError:
                pass

    return {
        "question": question,
        "answer": full_text.strip(),
        "context": "\n\n".join(c.get("snippet", "") for c in citations),
    }


async def collect_all_answers(endpoint: str, ground_truth: list[dict]) -> list[dict]:
    async with httpx.AsyncClient() as client:
        tasks = [_collect_answer(client, endpoint, item["question"]) for item in ground_truth]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    collected = []
    for item, result in zip(ground_truth, results):
        if isinstance(result, Exception):
            logger.error("Failed to get answer for '%s': %s", item["question"][:60], result)
            continue
        result["expected_answer"] = item["answer"]
        collected.append(result)
    return collected


# ---------------------------------------------------------------------------
# Step 2 — Score with Azure AI Evaluation SDK
# ---------------------------------------------------------------------------

def run_evaluation(data: list[dict], azure_openai_endpoint: str) -> dict:
    try:
        from azure.ai.evaluation import (
            AzureOpenAIModelConfiguration,
            evaluate,
            GroundednessEvaluator,
            RelevanceEvaluator,
        )
    except ImportError:
        logger.error(
            "azure-ai-evaluation not installed. Run: pip install 'azure-ai-evaluation>=1.0.0'"
        )
        sys.exit(1)

    model_config = AzureOpenAIModelConfiguration(
        azure_endpoint=azure_openai_endpoint,
        azure_deployment="gpt-4o",
    )

    groundedness = GroundednessEvaluator(model_config)
    relevance = RelevanceEvaluator(model_config)

    # azure-ai-evaluation expects a dataset as a list of dicts with specific keys
    dataset = [
        {
            "query": item["question"],
            "response": item["answer"],
            "context": item["context"],
        }
        for item in data
    ]

    results = evaluate(
        data=dataset,
        evaluators={"groundedness": groundedness, "relevance": relevance},
        output_path=str(_RESULTS_FILE),
    )

    return results


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def load_ground_truth() -> list[dict]:
    items = []
    with open(_GROUND_TRUTH_FILE) as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def main():
    parser = argparse.ArgumentParser(description="Evaluate RAG answer quality.")
    parser.add_argument(
        "--endpoint",
        default="http://localhost:8000",
        help="Base URL of the running RAG backend.",
    )
    parser.add_argument(
        "--azure-openai-endpoint",
        default="",
        help="Azure OpenAI endpoint for the evaluator judge model. Defaults to AZURE_OPENAI_ENDPOINT env var.",
    )
    args = parser.parse_args()

    if not args.azure_openai_endpoint:
        import os
        args.azure_openai_endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "")
    if not args.azure_openai_endpoint:
        logger.error("Provide --azure-openai-endpoint or set AZURE_OPENAI_ENDPOINT env var.")
        sys.exit(1)

    ground_truth = load_ground_truth()
    logger.info("Loaded %d ground truth Q&A pairs.", len(ground_truth))

    logger.info("Collecting answers from %s ...", args.endpoint)
    answers = asyncio.run(collect_all_answers(args.endpoint, ground_truth))
    logger.info("Collected %d answers.", len(answers))

    logger.info("Running evaluation with Azure AI Evaluation SDK ...")
    results = run_evaluation(answers, args.azure_openai_endpoint)

    print("\n=== Evaluation Results ===")
    metrics = results.get("metrics", {})
    for metric, value in metrics.items():
        print(f"  {metric}: {value:.2f}" if isinstance(value, float) else f"  {metric}: {value}")
    print(f"\nDetailed results saved to: {_RESULTS_FILE}")


if __name__ == "__main__":
    main()
