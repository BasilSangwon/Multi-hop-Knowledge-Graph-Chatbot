"""멀티홉 QA 벤치마크 스크립트.

data/multihop_qa.json의 25개 질문을 실행하고
홉 수별 정답률, 신뢰도, 레이턴시를 측정합니다.

Usage:
    python -m scripts.benchmark_multihop
    python -m scripts.benchmark_multihop --model gemini-2.0-flash
    python -m scripts.benchmark_multihop --model qwen3-vl-32b-dgx --hops 1 2 3
"""
import argparse
import json
import sys
import os
import time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests

SERVER_URL = "http://localhost:8090"
QA_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "multihop_qa.json")


def check_answer(predicted: str, expected: str) -> bool:
    """정답 포함 여부 확인 (핵심 키워드 매칭)."""
    import re
    # LLM이 Markdown bold(**텍스트**)로 답변하면 키워드가 끊기므로 제거
    predicted_clean = re.sub(r'\*+|_+', '', predicted)
    predicted_lower = predicted_clean.lower()
    # 예상 답변에서 핵심 명사 추출 (2글자 이상 한국어/숫자 토큰)
    keywords = re.findall(r'[가-힣A-Za-z0-9]{2,}', expected)
    # 핵심 키워드가 50% 이상 포함되면 정답으로 간주
    if not keywords:
        return False
    matched = sum(1 for kw in keywords if kw.lower() in predicted_lower)
    return matched / len(keywords) >= 0.5


def run_question(question: str, model: str, use_cache: bool = False) -> dict:
    """단일 질문 실행."""
    start = time.time()
    try:
        resp = requests.post(
            f"{SERVER_URL}/api/chat",
            json={"message": question, "model": model, "use_cache": use_cache},
            timeout=180,
        )
        latency = (time.time() - start) * 1000
        data = resp.json()
        return {
            "answer": data.get("answer", ""),
            "confidence_level": data.get("confidence", {}).get("level", "unknown"),
            "top_score": data.get("sources", [{}])[0].get("score", 0) if data.get("sources") else 0,
            "latency_ms": latency,
            "cost": data.get("stats", {}).get("cost", 0),
            "error": None,
        }
    except Exception as e:
        latency = (time.time() - start) * 1000
        return {"answer": "", "confidence_level": "error", "top_score": 0,
                "latency_ms": latency, "cost": 0, "error": str(e)}


def main():
    parser = argparse.ArgumentParser(description="멀티홉 QA 벤치마크")
    parser.add_argument("--model", default="gemini-2.0-flash", help="LLM 모델")
    parser.add_argument("--hops", nargs="*", type=int, default=[1, 2, 3, 4, 5], help="테스트할 홉 수")
    parser.add_argument("--no-cache", action="store_true", help="캐시 사용 안 함")
    args = parser.parse_args()

    # QA 데이터 로드
    with open(QA_PATH, encoding="utf-8") as f:
        qa_list = json.load(f)

    # 홉 필터
    qa_list = [q for q in qa_list if q["hops"] in args.hops]
    print(f"\n{'='*60}")
    print(f"멀티홉 벤치마크 | 모델: {args.model} | 총 {len(qa_list)}개 질문")
    print(f"홉 수: {args.hops}")
    print(f"{'='*60}\n")

    # 결과 집계
    results_by_hop = defaultdict(list)
    total_correct = 0
    total_cost = 0.0

    for i, qa in enumerate(qa_list, 1):
        hop = qa["hops"]
        question = qa["question"]
        expected = qa["answer"]

        print(f"[{i:02d}/{len(qa_list)}] {hop}홉 | {question[:40]}...")

        result = run_question(question, args.model, use_cache=not args.no_cache)

        if result["error"]:
            print(f"       ERROR: {result['error']}")
            results_by_hop[hop].append({"correct": False, **result})
            continue

        correct = check_answer(result["answer"], expected)
        total_correct += int(correct)
        total_cost += result["cost"]

        mark = "✅" if correct else "❌"
        print(f"       {mark} conf={result['confidence_level']} "
              f"score={result['top_score']:.4f} "
              f"latency={result['latency_ms']:.0f}ms")
        if not correct:
            print(f"       예상: {expected[:60]}")
            print(f"       실제: {result['answer'][:60]}")

        results_by_hop[hop].append({"correct": correct, **result})

    # 홉별 요약
    print(f"\n{'='*60}")
    print(f"{'홉':>4} | {'문제':>4} | {'정답률':>6} | {'평균신뢰도':>10} | {'평균레이턴시':>12} | {'high%':>6} | {'medium%':>8} | {'low%':>5}")
    print(f"{'-'*75}")

    for hop in sorted(results_by_hop.keys()):
        items = results_by_hop[hop]
        n = len(items)
        n_correct = sum(1 for r in items if r["correct"])
        acc = n_correct / n * 100 if n else 0
        avg_lat = sum(r["latency_ms"] for r in items) / n if n else 0
        high_pct = sum(1 for r in items if r["confidence_level"] == "high") / n * 100
        med_pct = sum(1 for r in items if r["confidence_level"] == "medium") / n * 100
        low_pct = sum(1 for r in items if r["confidence_level"] == "low") / n * 100

        print(f"{hop:>4}홉 | {n:>4} | {acc:>5.1f}% | {'':>10} | {avg_lat:>10.0f}ms | {high_pct:>5.1f}% | {med_pct:>7.1f}% | {low_pct:>4.1f}%")

    overall_acc = total_correct / len(qa_list) * 100 if qa_list else 0
    print(f"{'-'*75}")
    print(f"전체 정답률: {overall_acc:.1f}% ({total_correct}/{len(qa_list)})")
    print(f"총 비용: ${total_cost:.6f}")

    # 결과 저장
    out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "benchmark_results")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"multihop_{args.model.replace('-', '_')}_{int(time.time())}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "model": args.model,
            "total": len(qa_list),
            "correct": total_correct,
            "accuracy": overall_acc,
            "total_cost": total_cost,
            "by_hop": {
                str(hop): {
                    "n": len(items),
                    "correct": sum(1 for r in items if r["correct"]),
                    "accuracy": sum(1 for r in items if r["correct"]) / len(items) * 100,
                    "avg_latency_ms": sum(r["latency_ms"] for r in items) / len(items),
                }
                for hop, items in results_by_hop.items()
            },
            "details": [
                {
                    "id": qa["id"],
                    "hops": qa["hops"],
                    "question": qa["question"],
                    "expected": qa["answer"],
                    **result,
                }
                for qa, result in zip(qa_list, [r for items in results_by_hop.values() for r in items])
            ],
        }, f, ensure_ascii=False, indent=2)
    print(f"\n결과 저장: {out_path}")


if __name__ == "__main__":
    main()
