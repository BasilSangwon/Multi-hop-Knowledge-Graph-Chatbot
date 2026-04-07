"""쿼리 분석: 엔티티 추출 및 그래프 검색 라우팅 결정."""

_ENTITY_STOPWORDS = frozenset([
    "시스템", "기능", "내용", "항목", "방법", "범위", "일정", "효과",
    "구성", "관리", "요구", "사항", "목적", "개요", "대상", "기간",
    "조건", "절차", "결과", "현황", "계획", "정보", "사업", "서비스",
    "환경", "운영", "지원", "처리", "구축", "개발", "설계", "분석",
])


def extract_query_entities(query: str) -> list[str]:
    """사용자 쿼리에서 엔티티를 추출합니다 (kiwipiepy NNP + 기본 규칙).

    Graph 검색의 입력으로 사용. 정확도보다 recall 우선.
    인접 명사 토큰을 병합하여 복합명사 복원 (예: "빌링"+"시스템" → "빌링시스템").
    일반명사 stopword는 개별 토큰에서 제거 (병합어는 유지).
    """
    entities = []
    try:
        from kiwipiepy import Kiwi
        kiwi = Kiwi()
        tokens = kiwi.tokenize(query)

        noun_tags = {"NNP", "NNG"}
        # 길이 필터 없이 명사 토큰 전체 수집 (merge 후 필터링)
        noun_tokens = [t for t in tokens if t.tag in noun_tags]

        # 인접 명사 토큰 병합: 원문에서 공백 없이 붙어있으면 합치기
        # 예) "빌"(start=0,len=1) + "링"(start=1) + "시스템"(start=2) → "빌링시스템"
        i = 0
        while i < len(noun_tokens):
            merged = noun_tokens[i].form
            j = i + 1
            while j < len(noun_tokens):
                prev = noun_tokens[j - 1]
                nxt = noun_tokens[j]
                if prev.start + len(prev.form) == nxt.start:
                    merged += nxt.form
                    j += 1
                else:
                    break
            # 병합어가 있으면 추가 (2글자 이상, stopword 미적용)
            if j > i + 1 and len(merged) >= 2:
                entities.append(merged)
            # 개별 토큰 추가 (2글자 이상 + stopword 제외)
            for k in range(i, j):
                form = noun_tokens[k].form
                if len(form) >= 2 and form not in _ENTITY_STOPWORDS:
                    entities.append(form)
            i = j

    except ImportError:
        # kiwipiepy 없으면 공백 기반 fallback
        for word in query.split():
            if len(word) >= 2:
                entities.append(word)
    except Exception:
        pass

    return list(dict.fromkeys(entities))  # 중복 제거, 순서 유지


# 관계 탐색이 필요한 질문을 나타내는 키워드
_GRAPH_RELATION_KEYWORDS = frozenset([
    "관계", "연결", "통해", "영향", "원인", "결과", "비교", "차이",
    "경로", "어떻게", "왜", "연계", "종속", "의존", "포함", "구성",
    "어디", "누가", "무엇", "연관", "관련",
])


def should_use_graph(query: str, entities: list[str], use_cypher: bool) -> bool:
    """그래프 검색 필요 여부를 규칙 기반으로 판단합니다 (추가 LLM 호출 없음).

    조건 (하나라도 해당 시 True):
    - use_cypher=True: 명시적 Cypher 요청
    - 엔티티 2개 이상: 두 엔티티 간 관계 질문 가능성 高
    - 엔티티 1개 + 관계 키워드: 단일 엔티티의 관계망 탐색 요청
    """
    if use_cypher:
        return True
    if not entities:
        return False
    if len(entities) >= 2:
        return True
    return any(kw in query for kw in _GRAPH_RELATION_KEYWORDS)
