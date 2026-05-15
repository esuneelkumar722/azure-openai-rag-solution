"""
RAG Evaluation using Azure AI Evaluation SDK.

Measures answer quality against ground truth Q&A pairs using two evaluators:
  - Groundedness: does the answer stick to what the retrieved sources say?
  - Relevance:    does the answer actually address the question?

Usage:
    pip install "azure-ai-evaluation>=1.0.0"
    python evals/evaluate.py --endpoint http://localhost:8000

CI usage (evaluation gate — fails pipeline when scores drop below thresholds):
    python evals/evaluate.py \
      --endpoint https://app-url.azurecontainerapps.io \
      --groundedness-threshold 0.70 \
      --relevance-threshold 0.70

The script calls the live /v1/chat/stream endpoint, collects responses,
then scores them with the configured Azure OpenAI model acting as the evaluator judge.
Exit code 0 = all thresholds met. Exit code 1 = threshold not met or error.
"""

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("evaluate")

_GROUND_TRUTH_FILE = Path(__file__).parent / "ground_truth.jsonl"
_RESULTS_FILE = Path(__file__).parent / "eval_results.jsonl"


# ---------------------------------------------------------------------------
# Hub-based endpoint resolution
# ---------------------------------------------------------------------------
# Prefers the AI Foundry Hub's conn-openai connection as the source of truth
# for the judge model's endpoint. Falls back to AZURE_OPENAI_ENDPOINT when
# use_ai_project=false (no Hub deployed) so the script remains usable in
# minimal setups without AI Foundry.

def resolve_judge_endpoint() -> str:
    """
    Returns the Azure OpenAI endpoint for the judge model.

    Resolution order:
      1. AI Foundry Hub conn-openai connection — when sub/RG/project env vars
         are set (the case in CI). Single source of truth.
      2. AZURE_OPENAI_ENDPOINT env var — fallback for setups without a Hub.

    Note: only the endpoint is resolved here. The deployment name (which
    specific model on that account) is a separate decision controlled by
    AZURE_OPENAI_EVAL_DEPLOYMENT and is intentionally not Hub-managed.
    """
    sub_id = os.environ.get("AZURE_SUBSCRIPTION_ID")
    rg = os.environ.get("AZURE_RESOURCE_GROUP")
    project_name = os.environ.get("AZURE_AI_PROJECT_NAME")

    if sub_id and rg and project_name:
        try:
            from azure.ai.projects import AIProjectClient
            from azure.identity import DefaultAzureCredential

            client = AIProjectClient(
                subscription_id=sub_id,
                resource_group_name=rg,
                project_name=project_name,
                credential=DefaultAzureCredential(),
            )
            conn = client.connections.get(
                connection_name="conn-openai",
                include_credentials=False,
            )
            endpoint = getattr(conn, "target", "") or getattr(conn, "endpoint_url", "")
            if endpoint:
                logger.info("Resolved judge endpoint via Hub 'conn-openai': %s", endpoint)
                return endpoint
        except Exception as exc:
            logger.warning(
                "Hub lookup failed (%s) — falling back to AZURE_OPENAI_ENDPOINT.",
                exc,
            )

    return os.environ.get("AZURE_OPENAI_ENDPOINT", "")


# ---------------------------------------------------------------------------
# Step 1 — Collect live answers from the RAG endpoint
# ---------------------------------------------------------------------------

async def _collect_answer(client: httpx.AsyncClient, endpoint: str, question: str) -> dict:
    """Calls /v1/chat/stream and accumulates the full answer + citations."""
    full_text = ""
    citations = []

    async with client.stream(
        "POST",
        f"{endpoint}/v1/chat/stream",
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
            GroundednessEvaluator,
            RelevanceEvaluator,
            evaluate,
        )
    except ImportError:
        logger.error(
            "azure-ai-evaluation not installed. Run: pip install 'azure-ai-evaluation>=1.0.0'"
        )
        sys.exit(1)

    # Use the same chat deployment the app serves with as the judge model so
    # evaluation tracks the model under test. Overridable for cases where a
    # cheaper or stronger judge is preferred (e.g. running the gate on a
    # smaller deployment). GPT-4o was retired 2026-03-31 and must not be the
    # default.
    judge_deployment = os.environ.get(
        "AZURE_OPENAI_EVAL_DEPLOYMENT",
        os.environ.get("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-5.1"),
    )

    model_config = AzureOpenAIModelConfiguration(
        azure_endpoint=azure_openai_endpoint,
        azure_deployment=judge_deployment,
    )

    groundedness = GroundednessEvaluator(model_config)
    relevance = RelevanceEvaluator(model_config)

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
# Threshold check
# ---------------------------------------------------------------------------

def check_thresholds(
    metrics: dict,
    groundedness_threshold: float,
    relevance_threshold: float,
) -> bool:
    """
    Returns True if all enabled thresholds are met.
    Logs a clear PASS/FAIL line per metric so CI output is easy to read.
    """
    passed = True

    groundedness = metrics.get("groundedness.groundedness", 0.0)
    relevance = metrics.get("relevance.relevance", 0.0)

    groundedness_ok = groundedness >= groundedness_threshold
    relevance_ok = relevance >= relevance_threshold

    status_g = "PASS" if groundedness_ok else "FAIL"
    status_r = "PASS" if relevance_ok else "FAIL"

    logger.info("[%s] Groundedness: %.2f (threshold %.2f)", status_g, groundedness, groundedness_threshold)
    logger.info("[%s] Relevance:    %.2f (threshold %.2f)", status_r, relevance, relevance_threshold)

    if not groundedness_ok:
        logger.error(
            "Groundedness %.2f is below threshold %.2f — answers are not grounded in sources.",
            groundedness, groundedness_threshold,
        )
        passed = False

    if not relevance_ok:
        logger.error(
            "Relevance %.2f is below threshold %.2f — answers do not address the questions.",
            relevance, relevance_threshold,
        )
        passed = False

    return passed


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def load_ground_truth() -> list[dict]:
    if not _GROUND_TRUTH_FILE.exists():
        logger.warning(
            "Ground truth file not found: %s — skipping evaluation.", _GROUND_TRUTH_FILE
        )
        return []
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
        help="Azure OpenAI endpoint for the judge model. Resolved automatically from the AI Foundry Hub 'conn-openai' connection when AZURE_AI_PROJECT_NAME is set; falls back to the AZURE_OPENAI_ENDPOINT env var.",
    )
    parser.add_argument(
        "--groundedness-threshold",
        type=float,
        default=0.70,
        help="Minimum acceptable groundedness score (0–1). Exit 1 in CI if below this.",
    )
    parser.add_argument(
        "--relevance-threshold",
        type=float,
        default=0.70,
        help="Minimum acceptable relevance score (0–1). Exit 1 in CI if below this.",
    )
    args = parser.parse_args()

    if not args.azure_openai_endpoint:
        args.azure_openai_endpoint = resolve_judge_endpoint()
    if not args.azure_openai_endpoint:
        logger.error(
            "Could not resolve the judge endpoint. Provide --azure-openai-endpoint, "
            "set AZURE_OPENAI_ENDPOINT, or set AZURE_SUBSCRIPTION_ID, "
            "AZURE_RESOURCE_GROUP, and AZURE_AI_PROJECT_NAME so Hub discovery can run."
        )
        sys.exit(1)

    ground_truth = load_ground_truth()
    if not ground_truth:
        logger.warning("No ground truth data — evaluation skipped. Exit 0.")
        sys.exit(0)

    logger.info("Loaded %d ground truth Q&A pairs.", len(ground_truth))
    logger.info("Collecting answers from %s ...", args.endpoint)
    answers = asyncio.run(collect_all_answers(args.endpoint, ground_truth))

    if not answers:
        logger.error("No answers collected — all requests failed.")
        sys.exit(1)

    logger.info("Collected %d answers.", len(answers))
    logger.info("Running evaluation with Azure AI Evaluation SDK ...")
    results = run_evaluation(answers, args.azure_openai_endpoint)

    print("\n=== Evaluation Results ===")
    metrics = results.get("metrics", {})
    for metric, value in metrics.items():
        print(f"  {metric}: {value:.2f}" if isinstance(value, float) else f"  {metric}: {value}")
    print(f"\nDetailed results saved to: {_RESULTS_FILE}")

    all_passed = check_thresholds(
        metrics,
        groundedness_threshold=args.groundedness_threshold,
        relevance_threshold=args.relevance_threshold,
    )

    if not all_passed:
        print("\nEvaluation gate FAILED -- scores below threshold. Check the results above.")
        sys.exit(1)

    print("\nEvaluation gate PASSED -- all scores meet thresholds.")


if __name__ == "__main__":
    main()
