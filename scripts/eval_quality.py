"""LLM-as-Judge 3축 품질 평가 스크립트.

GPT-4o 등 평가용 LLM이 답변 품질을 3축으로 채점합니다:
  - Faithfulness (사실 정확도): 0~5
  - Relevancy (질문 관련성): 0~5
  - Completeness (답변 완성도): 0~5

Usage:
  python -m scripts.eval_quality --model gemini-2.0-flash --eval-model gpt-4o
  python -m scripts.eval_quality --model gemini-2.0-flash --eval-model gpt-4o --limit 5
  python -m scripts.eval_quality --model gemini-2.0-flash --eval-model gpt-4o --reranker
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

# 프로젝트 루트를 sys.path에 추가
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from config.settings import DATA_DIR, SEARCH_TOP_K, BENCHMARK_RESULTS_DIR
from src.llm.base import UsageTracker
from src.search.keyword_search import KeywordSearchEngine
from src.search.vector_search import VectorSearchEngine
from src.search.hybrid_fusion import HybridSearchEngine
from src.generation.answer_generator import AnswerGenerator
from src.ingestion.indexer import get_collection
from src.evaluation.metrics import calculate_rouge


# ──────────────────────────────────────────────
# 3축 평가 프롬프트
# ──────────��───────────────────────────────────

_JUDGE_SYSTEM_PROMPT = """당신은 RAG 시스템의 답변 품질을 평가하는 전문 심사관입니다.
아래 3가지 축으로 각각 0~5점을 매기고, 근거를 간결히 설명하세요.

점수 기준:
  5: 완벽 — 정답과 동일하거나 더 상세
  4: 우수 — 핵심 사실 정확, 사소한 차이만
  3: 보통 — 부분적으로 정확, 일부 누락
  2: 미흡 — 관련은 있으나 부정확한 정보 포함
  1: 불량 — 대부분 부정확하거나 무관
  0: 답변 거부 또는 완전히 무관

반드시 아래 JSON 형식으로만 응답하세요:
{
  "faithfulness": {"score": 0-5, "reason": "..."},
  "relevancy": {"score": 0-5, "reason": "..."},
  "completeness": {"score": 0-5, "reason": "..."}
}"""


def _build_judge_prompt(question: str, reference: str, prediction: str) -> str:
    return f"""[질문]
{question}

[정답]
{reference}

[AI ���변]
{prediction}

위 AI 답변을 3축(faithfulness, relevancy, completeness)으로 평가하세요."""


def _parse_judge_response(text: str) -> dict:
    """LLM 응답에서 JSON을 추출합니다."""
    # JSON 블록 추출 시도
    match = re.search(r'\{[\s\S]*\}', text)
    if match:
        try:
            data = json.loads(match.group())
            result = {}
            for axis in ("faithfulness", "relevancy", "completeness"):
                if axis in data:
                    if isinstance(data[axis], dict):
                        result[axis] = {
                            "score": int(data[axis].get("score", 0)),
                            "reason": data[axis].get("reason", ""),
                        }
                    elif isinstance(data[axis], (int, float)):
                        result[axis] = {"score": int(data[axis]), "reason": ""}
            if result:
                return result
        except (json.JSONDecodeError, ValueError):
            pass

    # 파싱 실패 시 기본값
    return {
        "faithfulness": {"score": 0, "reason": "파싱 실패"},
        "relevancy": {"score": 0, "reason": "파싱 실패"},
        "completeness": {"score": 0, "reason": "파싱 실패"},
    }


# ──────────────────────────────────────────────
# QA 데이터 로드
# ──────────────────────────────────────────────

def _load_qa_pairs() -> list[dict]:
    """벤치마크 QA 데이터를 로드합니다."""
    qa_path = Path(DATA_DIR) / "test_data" / "qa_pairs.json"
    if not qa_path.exists():
        # fallback: tests 디렉토리
        qa_path = Path(__file__).parent.parent / "tests" / "test_data" / "qa_pairs.json"
    if not qa_path.exists():
        raise FileNotFoundError(f"QA 데이터를 찾을 수 없습니다: {qa_path}")

    return json.loads(qa_path.read_text(encoding="utf-8"))


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="LLM-as-Judge 3축 품질 평가")
    parser.add_argument("--model", default="gemini-2.0-flash", help="답변 생성 모델")
    parser.add_argument("--eval-model", default="gemini-2.0-flash", help="평가용 LLM 모델")
    parser.add_argument("--limit", type=int, default=None, help="평가할 QA 수 제한")
    parser.add_argument("--reranker", action="store_true", help="Cross-encoder reranker 사용")
    args = parser.parse_args()

    print(f"\n{'='*60}")
    print(f"LLM-as-Judge 3축 품질 평가")
    print(f"  답변 모델:  {args.model}")
    print(f"  평가 모델:  {args.eval_model}")
    print(f"  Reranker:   {'ON' if args.reranker else 'OFF'}")
    print(f"{'='*60}\n")

    # QA 데이터 로드
    qa_pairs = _load_qa_pairs()
    if args.limit:
        qa_pairs = qa_pairs[:args.limit]
    print(f"QA 데이터: {len(qa_pairs)}개\n")

    # 검색 엔진 초기화
    from src.llm.openrouter_provider import OpenRouterProvider
    from src.llm.google_provider import GoogleProvider
    from config.settings import MODEL_CONFIGS

    def get_provider(model_name: str):
        config = MODEL_CONFIGS[model_name]
        if config["provider"] == "google":
            return GoogleProvider(model_name)
        return OpenRouterProvider(model_name)

    collection = get_collection("documents")
    all_docs = collection.get(include=["documents", "metadatas"])

    keyword_engine = KeywordSearchEngine()
    keyword_engine.build_index([
        {"chunk_id": id_, "content": doc, "metadata": meta}
        for id_, doc, meta in zip(all_docs["ids"], all_docs["documents"], all_docs["metadatas"])
    ])
    vector_engine = VectorSearchEngine(collection_name="documents")
    hybrid_engine = HybridSearchEngine(keyword_engine, vector_engine)

    chunk_contents = {
        id_: doc for id_, doc in zip(all_docs["ids"], all_docs["documents"])
    }

    # 답변 생성 프로바이더
    answer_provider = get_provider(args.model)
    eval_provider = get_provider(args.eval_model)

    # Reranker (optional)
    reranker = None
    if args.reranker:
        try:
            from src.search.reranker import get_reranker
            reranker = get_reranker()
            print("[Reranker] Cross-encoder 활성화\n")
        except Exception as e:
            print(f"[Reranker] 로드 실패, 스킵: {e}\n")

    # 평가 실행
    results = []
    total_cost = 0.0

    for i, qa in enumerate(qa_pairs):
        question = qa["question"]
        reference = qa["answer"]
        category = qa.get("category", "")

        print(f"[{i+1}/{len(qa_pairs)}] {question[:60]}...")

        # 1. 검색
        search_results = hybrid_engine.search(question, top_k=SEARCH_TOP_K)

        # 1-1. Reranking (optional)
        if reranker:
            search_results = reranker.rerank(question, search_results, top_k=SEARCH_TOP_K)

        # 2. 답변 생성
        tracker = UsageTracker()
        generator = AnswerGenerator(answer_provider, tracker)
        response = generator.generate(
            question, search_results,
            sliding_window=True, chunk_contents=chunk_contents,
        )

        # 3. LLM-as-Judge 평가
        judge_prompt = _build_judge_prompt(question, reference, response.text)
        judge_response = eval_provider.generate(
            judge_prompt, system_prompt=_JUDGE_SYSTEM_PROMPT, max_tokens=512,
        )
        judge_scores = _parse_judge_response(judge_response.text)

        # 4. ROUGE 점수
        rouge_scores = calculate_rouge(response.text, reference)

        # 5. 결과 저장
        entry = {
            "question": question,
            "category": category,
            "reference": reference,
            "prediction": response.text,
            "answer_model": args.model,
            "eval_model": args.eval_model,
            "faithfulness": judge_scores.get("faithfulness", {}),
            "relevancy": judge_scores.get("relevancy", {}),
            "completeness": judge_scores.get("completeness", {}),
            "rouge": rouge_scores,
            "answer_cost": response.total_cost,
            "eval_cost": judge_response.total_cost,
            "answer_latency_ms": response.latency_ms,
            "answer_tokens": {
                "input": response.input_tokens,
                "output": response.output_tokens,
            },
            "reranker": args.reranker,
        }
        results.append(entry)
        total_cost += response.total_cost + judge_response.total_cost

        # 진행 상황 출력
        f_score = judge_scores.get("faithfulness", {}).get("score", "?")
        r_score = judge_scores.get("relevancy", {}).get("score", "?")
        c_score = judge_scores.get("completeness", {}).get("score", "?")
        print(f"  → F:{f_score} R:{r_score} C:{c_score}  ROUGE-L:{rouge_scores['rougeL']:.3f}  cost:${response.total_cost:.5f}")

    # 집계
    f_scores = [r["faithfulness"]["score"] for r in results if "score" in r.get("faithfulness", {})]
    r_scores = [r["relevancy"]["score"] for r in results if "score" in r.get("relevancy", {})]
    c_scores = [r["completeness"]["score"] for r in results if "score" in r.get("completeness", {})]
    rouge_l_scores = [r["rouge"]["rougeL"] for r in results]

    summary = {
        "eval_date": datetime.now().isoformat(),
        "answer_model": args.model,
        "eval_model": args.eval_model,
        "reranker": args.reranker,
        "sample_count": len(results),
        "total_cost_usd": round(total_cost, 4),
        "averages": {
            "faithfulness": round(sum(f_scores) / len(f_scores), 2) if f_scores else 0,
            "relevancy": round(sum(r_scores) / len(r_scores), 2) if r_scores else 0,
            "completeness": round(sum(c_scores) / len(c_scores), 2) if c_scores else 0,
            "rouge_l": round(sum(rouge_l_scores) / len(rouge_l_scores), 4) if rouge_l_scores else 0,
        },
        "results": results,
    }

    # 결과 저장
    results_dir = Path(BENCHMARK_RESULTS_DIR)
    results_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"eval_quality_{args.model}_{timestamp}.json"
    output_path = results_dir / filename
    output_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    # 최종 요약 출력
    print(f"\n{'='*60}")
    print(f"평가 완료: {len(results)}개 QA")
    print(f"  Faithfulness: {summary['averages']['faithfulness']:.2f} / 5.0")
    print(f"  Relevancy:    {summary['averages']['relevancy']:.2f} / 5.0")
    print(f"  Completeness: {summary['averages']['completeness']:.2f} / 5.0")
    print(f"  ROUGE-L:      {summary['averages']['rouge_l']:.4f}")
    print(f"  총 비용:      ${total_cost:.4f}")
    print(f"  결과 저장:    {output_path}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
