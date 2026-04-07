"""평가 지표 계산 모듈.

정확도, 비용, 레이턴시를 정량적으로 측정합니다.
"""
from __future__ import annotations

import numpy as np
from rouge_score import rouge_scorer


def calculate_rouge(prediction: str, reference: str) -> dict[str, float]:
    """ROUGE 점수를 계산합니다.

    Returns:
        {"rouge1": float, "rouge2": float, "rougeL": float}
    """
    scorer = rouge_scorer.RougeScorer(["rouge1", "rouge2", "rougeL"], use_stemmer=False)
    scores = scorer.score(reference, prediction)
    return {
        "rouge1": scores["rouge1"].fmeasure,
        "rouge2": scores["rouge2"].fmeasure,
        "rougeL": scores["rougeL"].fmeasure,
    }


def calculate_cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """두 벡터의 코사인 유사도를 계산합니다."""
    a = np.array(vec_a)
    b = np.array(vec_b)
    dot = np.dot(a, b)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(dot / (norm_a * norm_b))


def calculate_cost(input_tokens: int, output_tokens: int, input_cost_per_1m: float, output_cost_per_1m: float) -> dict:
    """비용을 계산합니다."""
    input_cost = (input_tokens / 1_000_000) * input_cost_per_1m
    output_cost = (output_tokens / 1_000_000) * output_cost_per_1m
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "input_cost_usd": input_cost,
        "output_cost_usd": output_cost,
        "total_cost_usd": input_cost + output_cost,
    }


def llm_as_judge_prompt(question: str, reference: str, prediction: str) -> str:
    """LLM-as-Judge 평가를 위한 프롬프트를 생성합니다.

    평가 LLM이 다른 LLM의 답변을 1~5점으로 채점합니다.
    """
    return f"""You are an expert evaluator. Rate the quality of the predicted answer compared to the reference answer.

Question: {question}

Reference Answer: {reference}

Predicted Answer: {prediction}

Evaluate on these criteria:
1. Accuracy: Does the prediction match the reference answer's key facts?
2. Completeness: Does it cover all important points from the reference?
3. Conciseness: Is it appropriately concise without losing important information?

Respond with ONLY a JSON object:
{{"score": <1-5>, "reasoning": "<brief explanation>"}}

Score guide:
5 = Perfect match or better
4 = Mostly correct, minor differences
3 = Partially correct, some key information missing
2 = Somewhat related but significantly inaccurate
1 = Incorrect or irrelevant"""


def aggregate_scores(results: list[dict]) -> dict:
    """여러 벤치마크 결과를 집계합니다.

    Args:
        results: [{"rouge1": float, "rouge2": float, "rougeL": float,
                   "judge_score": float, "cost": float, "latency_ms": float}, ...]
    """
    if not results:
        return {}

    metrics = {}
    keys = results[0].keys()
    for key in keys:
        values = [r[key] for r in results if isinstance(r.get(key), (int, float))]
        if values:
            metrics[f"{key}_mean"] = float(np.mean(values))
            metrics[f"{key}_std"] = float(np.std(values))
            metrics[f"{key}_min"] = float(np.min(values))
            metrics[f"{key}_max"] = float(np.max(values))

    metrics["sample_count"] = len(results)
    return metrics
