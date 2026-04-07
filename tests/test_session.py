"""SessionStore 단위 테스트."""
from __future__ import annotations

import time

import pytest

from src.session import SessionStore


class TestSessionStore:
    """SessionStore 기본 동작 테스트."""

    def test_create_session(self):
        """get_or_create(None) → 새 session_id 반환."""
        store = SessionStore(max_sessions=10, ttl_seconds=60)
        sid = store.get_or_create()

        assert isinstance(sid, str)
        assert len(sid) > 0

    def test_create_with_explicit_id(self):
        """명시적 session_id로 생성."""
        store = SessionStore(max_sessions=10, ttl_seconds=60)
        sid = store.get_or_create("my-session-123")
        assert sid == "my-session-123"

    def test_add_and_get_history(self):
        """메시지 추가 후 get_history → 순서대로 반환."""
        store = SessionStore(max_sessions=10, ttl_seconds=60)
        sid = store.get_or_create("hist-test")

        store.add_message(sid, "user", "예산은 얼마인가요?")
        store.add_message(sid, "assistant", "사업예산은 3.7억원입니다.")
        store.add_message(sid, "user", "기간은요?")

        history = store.get_history(sid)

        assert len(history) == 3
        assert history[0] == {"role": "user", "content": "예산은 얼마인가요?"}
        assert history[1] == {"role": "assistant", "content": "사업예산은 3.7억원입니다."}
        assert history[2] == {"role": "user", "content": "기간은요?"}

    def test_get_history_returns_copy(self):
        """get_history가 내부 리스트의 복사본을 반환하는지 확인."""
        store = SessionStore(max_sessions=10, ttl_seconds=60)
        sid = store.get_or_create("copy-test")
        store.add_message(sid, "user", "hello")

        history = store.get_history(sid)
        history.append({"role": "user", "content": "should not appear"})

        assert len(store.get_history(sid)) == 1

    def test_ttl_expiry(self):
        """만료된 세션 → get_or_create가 빈 세션 반환, get_history가 빈 리스트."""
        store = SessionStore(max_sessions=10, ttl_seconds=0.01)
        sid = store.get_or_create("expire-test")
        store.add_message(sid, "user", "hello")

        time.sleep(0.05)

        # get_history triggers _evict_expired → 만료 세션 제거 → 빈 리스트
        history = store.get_history(sid)
        assert history == []

    def test_lru_eviction(self):
        """max_sessions 초과 시 가장 오래된 세션이 제거됨."""
        store = SessionStore(max_sessions=3, ttl_seconds=300)

        # 4개 세션 생성 → 첫 번째(s0)가 LRU로 제거
        sids = []
        for i in range(4):
            sid = store.get_or_create(f"s{i}")
            store.add_message(sid, "user", f"msg-{i}")
            sids.append(sid)

        # s0은 제거됨
        assert store.get_history("s0") == []
        # s1, s2, s3는 남아 있음
        assert len(store.get_history("s1")) == 1
        assert len(store.get_history("s2")) == 1
        assert len(store.get_history("s3")) == 1

    def test_clear(self):
        """clear → 해당 세션 완전 삭제."""
        store = SessionStore(max_sessions=10, ttl_seconds=60)
        sid = store.get_or_create("clear-test")
        store.add_message(sid, "user", "hello")

        store.clear(sid)

        assert store.get_history(sid) == []

    def test_missing_session_get_history(self):
        """존재하지 않는 세션 조회 → 빈 리스트."""
        store = SessionStore(max_sessions=10, ttl_seconds=60)
        assert store.get_history("nonexistent") == []
