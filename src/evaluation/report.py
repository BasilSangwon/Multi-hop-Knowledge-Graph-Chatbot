"""비교 리포트 생성 모듈.

모델별 정확도/비용/레이턴시를 비교 테이블로 출력합니다.
카테고리별(factual/comprehension/synthesis) 분석을 포함합니다.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from tabulate import tabulate


def generate_report(results_path: str | Path) -> str:
    """벤치마크 결과 파일에서 비교 리포트를 생성합니다."""
    data = json.loads(Path(results_path).read_text(encoding="utf-8"))
    sections = []

    # ── 1. 모델별 요약 테이블 ──
    summary_rows = []
    for config_name, results in data.items():
        if not results:
            continue

        rouge1_scores = [r["rouge1"] for r in results]
        rougeL_scores = [r["rougeL"] for r in results]
        judge_scores = [r["judge_score"] for r in results if r["judge_score"] > 0]
        costs = [r["answer_cost_usd"] for r in results]
        latencies = [r["answer_latency_ms"] for r in results]

        summary_rows.append([
            config_name,
            results[0]["answer_model"],
            f"{np.mean(rouge1_scores):.3f}",
            f"{np.mean(rougeL_scores):.3f}",
            f"{np.mean(judge_scores):.2f}" if judge_scores else "N/A",
            f"${sum(costs):.4f}",
            f"${np.mean(costs):.6f}",
            f"{np.mean(latencies):.0f}ms",
            len(results),
        ])

    summary_table = tabulate(
        summary_rows,
        headers=["Config", "Answer Model",
                 "ROUGE-1", "ROUGE-L", "Judge (1-5)",
                 "Total Cost", "Avg Cost/Q", "Avg Latency", "N"],
        tablefmt="grid",
    )
    sections.append("=" * 80)
    sections.append("BENCHMARK REPORT: Model Comparison")
    sections.append("=" * 80)
    sections.append("\n[1] Summary by Model\n")
    sections.append(summary_table)

    # ── 2. 카테고리별 분석 ──
    sections.append("\n\n[2] Category Breakdown\n")
    category_rows = []

    for config_name, results in data.items():
        if not results:
            continue

        # 카테고리별 그룹화
        by_category: dict[str, list] = defaultdict(list)
        for r in results:
            cat = r.get("category", "unknown")
            by_category[cat].append(r)

        for cat in sorted(by_category.keys()):
            cat_results = by_category[cat]
            rougeL_scores = [r["rougeL"] for r in cat_results]
            judge_scores = [r["judge_score"] for r in cat_results if r["judge_score"] > 0]
            costs = [r["answer_cost_usd"] for r in cat_results]

            category_rows.append([
                config_name,
                cat,
                len(cat_results),
                f"{np.mean(rougeL_scores):.3f}",
                f"{np.mean(judge_scores):.2f}" if judge_scores else "N/A",
                f"${np.mean(costs):.6f}",
            ])

    if category_rows:
        category_table = tabulate(
            category_rows,
            headers=["Config", "Category", "N", "Avg ROUGE-L", "Avg Judge", "Avg Cost/Q"],
            tablefmt="grid",
        )
        sections.append(category_table)
    else:
        sections.append("  (No category data available)")

    # ── 3. 비용-정확도 매트릭스 ──
    sections.append("\n\n[3] Cost vs Accuracy Matrix\n")
    matrix_rows = []
    for config_name, results in data.items():
        if not results:
            continue
        avg_rougeL = np.mean([r["rougeL"] for r in results])
        total_cost = sum(r["answer_cost_usd"] for r in results)
        judge_scores = [r["judge_score"] for r in results if r["judge_score"] > 0]
        avg_judge = np.mean(judge_scores) if judge_scores else 0

        cost_efficiency = avg_rougeL / total_cost if total_cost > 0 else float("inf")

        matrix_rows.append([
            config_name,
            f"{avg_rougeL:.3f}",
            f"{avg_judge:.2f}" if judge_scores else "N/A",
            f"${total_cost:.4f}",
            f"{cost_efficiency:.1f}",
        ])

    matrix_rows.sort(key=lambda r: float(r[4]) if r[4] != "inf" else 999999, reverse=True)

    matrix_table = tabulate(
        matrix_rows,
        headers=["Config", "Avg ROUGE-L", "Avg Judge", "Total Cost", "Efficiency (Acc/$)"],
        tablefmt="grid",
    )
    sections.append(matrix_table)

    # ── 4. 최적 모델 추천 ──
    sections.append("\n\n[4] Recommendations\n")
    if matrix_rows:
        best_efficiency = matrix_rows[0]
        best_accuracy_row = max(
            [(name, results) for name, results in data.items() if results],
            key=lambda x: np.mean([r["rougeL"] for r in x[1]]),
        )
        cheapest_row = min(
            [(name, results) for name, results in data.items() if results],
            key=lambda x: sum(r["answer_cost_usd"] for r in x[1]),
        )

        sections.append(f"  Best Cost-Efficiency : {best_efficiency[0]}")
        sections.append(f"  Highest Accuracy     : {best_accuracy_row[0]}")
        sections.append(f"  Lowest Cost          : {cheapest_row[0]}")

    sections.append("\n" + "=" * 80)

    report = "\n".join(sections)
    return report


def print_report(results_path: str | Path) -> None:
    """벤치마크 리포트를 콘솔에 출력합니다."""
    report = generate_report(results_path)
    print(report)
