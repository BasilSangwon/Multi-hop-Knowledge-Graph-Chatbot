"""벤치마크 실행기.

테스트셋(Q&A pairs)으로 다양한 답변 모델을 비교합니다.
검색은 2-way RRF (BM25 + 벡터)로 통일.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from config.settings import BENCHMARK_RESULTS_DIR
from src.llm import get_provider
from src.llm.base import UsageTracker
from src.search.keyword_search import KeywordSearchEngine
from src.search.vector_search import VectorSearchEngine
from src.search.hybrid_fusion import HybridSearchEngine
from src.generation.answer_generator import AnswerGenerator
from src.evaluation.metrics import calculate_rouge, llm_as_judge_prompt
from src.ingestion.indexer import get_collection


@dataclass
class BenchmarkConfig:
    """벤치마크 구성."""
    name: str                       # 시나리오 이름
    answer_model: str               # 답변 생성에 사용할 모델
    collection_name: str = "documents"
    judge_model: str = "gpt-4o-mini"


@dataclass
class BenchmarkResult:
    """단일 질문에 대한 벤치마크 결과."""
    question: str
    reference_answer: str
    predicted_answer: str
    config_name: str
    answer_model: str
    category: str = ""              # factual / comprehension / synthesis

    # 정확도
    rouge_scores: dict = field(default_factory=dict)
    judge_score: float = 0.0
    judge_reasoning: str = ""

    # 비용
    answer_cost: float = 0.0
    answer_input_tokens: int = 0
    answer_output_tokens: int = 0

    # 레이턴시
    answer_latency_ms: float = 0.0
    search_latency_ms: float = 0.0

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "reference_answer": self.reference_answer,
            "predicted_answer": self.predicted_answer,
            "config_name": self.config_name,
            "answer_model": self.answer_model,
            "category": self.category,
            "rouge1": self.rouge_scores.get("rouge1", 0),
            "rouge2": self.rouge_scores.get("rouge2", 0),
            "rougeL": self.rouge_scores.get("rougeL", 0),
            "judge_score": self.judge_score,
            "judge_reasoning": self.judge_reasoning,
            "answer_cost_usd": self.answer_cost,
            "answer_input_tokens": self.answer_input_tokens,
            "answer_output_tokens": self.answer_output_tokens,
            "answer_latency_ms": self.answer_latency_ms,
            "search_latency_ms": self.search_latency_ms,
        }


class BenchmarkRunner:
    """벤치마크 실행기."""

    def __init__(self, keyword_engine: KeywordSearchEngine, sliding_window: bool = True):
        self.keyword_engine = keyword_engine
        self.sliding_window = sliding_window
        self._chunk_contents: dict[str, str] | None = None

    def _load_chunk_contents(self, collection_name: str) -> dict[str, str]:
        """Sliding Window용 청크 콘텐츠 로드."""
        if self._chunk_contents is None:
            collection = get_collection(collection_name)
            all_docs = collection.get(include=["documents"])
            self._chunk_contents = {
                chunk_id: doc
                for chunk_id, doc in zip(all_docs["ids"], all_docs["documents"])
            }
        return self._chunk_contents

    def run(
        self,
        configs: list[BenchmarkConfig],
        qa_pairs: list[dict],
        run_judge: bool = True,
    ) -> dict[str, list[BenchmarkResult]]:
        """모든 벤치마크 구성에 대해 테스트를 실행합니다.

        Args:
            configs: 벤치마크 구성 리스트
            qa_pairs: [{"question": str, "answer": str, "category": str}, ...]
            run_judge: LLM-as-Judge 평가 실행 여부

        Returns:
            {config_name: [BenchmarkResult, ...]}
        """
        all_results: dict[str, list[BenchmarkResult]] = {}

        for config in configs:
            print(f"\n{'='*60}")
            print(f"Running benchmark: {config.name}")
            print(f"  Answer Model: {config.answer_model}")
            print(f"{'='*60}")

            results = self._run_single_config(config, qa_pairs, run_judge)
            all_results[config.name] = results

        # 결과 저장
        self._save_results(all_results)
        return all_results

    def _run_single_config(
        self,
        config: BenchmarkConfig,
        qa_pairs: list[dict],
        run_judge: bool,
    ) -> list[BenchmarkResult]:
        """단일 벤치마크 구성 실행."""
        # 검색 엔진 초기화
        vector_engine = VectorSearchEngine(collection_name=config.collection_name)
        hybrid_engine = HybridSearchEngine(self.keyword_engine, vector_engine)

        # 답변 생성기 초기화
        answer_provider = get_provider(config.answer_model)
        tracker = UsageTracker()
        generator = AnswerGenerator(answer_provider, tracker)

        # Judge 초기화
        judge_provider = None
        if run_judge:
            judge_provider = get_provider(config.judge_model)

        results: list[BenchmarkResult] = []

        for i, qa in enumerate(qa_pairs):
            question = qa["question"]
            reference = qa["answer"]
            category = qa.get("category", "")
            print(f"  [{i+1}/{len(qa_pairs)}] {question[:50]}...")

            # 검색 (2-way RRF)
            search_start = time.perf_counter()
            search_results = hybrid_engine.search(question)
            search_latency = (time.perf_counter() - search_start) * 1000

            # 답변 생성 (Sliding Window 포함)
            chunk_contents = None
            if self.sliding_window:
                chunk_contents = self._load_chunk_contents(config.collection_name)
            response = generator.generate(
                question,
                search_results,
                sliding_window=self.sliding_window,
                chunk_contents=chunk_contents,
            )

            # ROUGE 점수
            rouge_scores = calculate_rouge(response.text, reference)

            # 결과 생성
            result = BenchmarkResult(
                question=question,
                reference_answer=reference,
                predicted_answer=response.text,
                config_name=config.name,
                answer_model=config.answer_model,
                category=category,
                rouge_scores=rouge_scores,
                answer_cost=response.total_cost,
                answer_input_tokens=response.input_tokens,
                answer_output_tokens=response.output_tokens,
                answer_latency_ms=response.latency_ms,
                search_latency_ms=search_latency,
            )

            # LLM-as-Judge
            if judge_provider:
                try:
                    judge_prompt = llm_as_judge_prompt(question, reference, response.text)
                    judge_response = judge_provider.generate(judge_prompt, max_tokens=256)
                    judge_data = json.loads(judge_response.text.strip())
                    result.judge_score = judge_data.get("score", 0)
                    result.judge_reasoning = judge_data.get("reasoning", "")
                except (json.JSONDecodeError, Exception) as e:
                    print(f"    Judge error: {e}")
                    result.judge_score = 0
                    result.judge_reasoning = str(e)

            results.append(result)
            print(f"    ROUGE-L: {rouge_scores['rougeL']:.3f} | "
                  f"Judge: {result.judge_score}/5 | "
                  f"Cost: ${result.answer_cost:.6f} | "
                  f"Latency: {result.answer_latency_ms:.0f}ms")

        return results

    @staticmethod
    def _save_results(all_results: dict[str, list[BenchmarkResult]]) -> None:
        """벤치마크 결과를 JSON 파일로 저장합니다."""
        os.makedirs(BENCHMARK_RESULTS_DIR, exist_ok=True)

        timestamp = time.strftime("%Y%m%d_%H%M%S")
        output_path = Path(BENCHMARK_RESULTS_DIR) / f"benchmark_{timestamp}.json"

        data = {}
        for config_name, results in all_results.items():
            data[config_name] = [r.to_dict() for r in results]

        output_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nResults saved to: {output_path}")
