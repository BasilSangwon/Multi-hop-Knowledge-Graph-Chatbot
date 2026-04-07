"""검색 결과 신뢰도 점수 계산 및 관련 섹션 추출."""


def calculate_confidence(search_results: list, search_mode: str = "basic") -> dict:
    """검색 결과 품질 기반 신뢰도 점수 계산.

    RRF 이론적 최댓값 기반 임계값:
      2-way 최대 ≈ (0.7+0.3)/61 * 1.5 ≈ 0.025
      3-way 최대 ≈ (0.7+0.3+0.2)/61 * 1.5 ≈ 0.030
    임계값을 실제 달성 가능한 범위로 설정.

    Returns:
        {"score": 0.0~1.0, "level": "high|medium|low", "label": "확실함|보통|불확실함"}
    """
    if not search_results:
        return {"score": 0.0, "level": "low", "label": "불확실함"}

    # 모드별 임계값 (이론적 최댓값의 ~70%, ~90%)
    if search_mode in ("3way", "3way_escalated"):
        threshold_high, threshold_low = 0.026, 0.018
    else:  # basic, enhanced
        threshold_high, threshold_low = 0.022, 0.015

    top_score = search_results[0].score if search_results else 0

    # 점수 차이 (1등 vs 2등)
    score_gap = 0
    if len(search_results) >= 2:
        score_gap = search_results[0].score - search_results[1].score

    if top_score >= threshold_high and score_gap >= 0.001:
        return {"score": min(0.9, top_score * 30), "level": "high", "label": "확실함"}
    elif top_score >= threshold_low:
        return {"score": min(0.7, top_score * 30), "level": "medium", "label": "보통"}
    else:
        return {"score": max(0.2, top_score * 30), "level": "low", "label": "불확실함"}


def get_related_sections(search_results: list, top_n: int = 3) -> list[dict]:
    """검색 결과에서 관련 섹션 목록 추출."""
    seen_headers = set()
    related = []

    for res in search_results:
        header = res.metadata.get("header_path", "")
        if header and header not in seen_headers:
            seen_headers.add(header)
            related.append({
                "header": header,
                "source_file": res.metadata.get("source_file", ""),
                "page_range": res.metadata.get("page_range", ""),
                "score": round(res.score, 4),
            })
            if len(related) >= top_n:
                break

    return related
