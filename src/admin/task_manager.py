"""Admin 백그라운드 태스크 관리자.

ingest.py 등 장시간 실행 스크립트를 subprocess로 실행하고,
실시간 로그 스트리밍 및 상태 관리를 제공합니다.

프로세스 생명주기:
- PID 파일(data/.task_pid)로 자식 프로세스 추적
- 서버 종료/재시작 시 cleanup()으로 확실히 정리
- 서버 시작 시 cleanup_orphans()로 고아 프로세스 제거
"""
from __future__ import annotations

import subprocess
import sys
import os
import time
import uuid
import json
import threading
import logging
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

PID_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data", ".task_pid",
)


@dataclass
class TaskInfo:
    """실행 중인 태스크 정보."""
    task_id: str
    command: str          # 실행 명령어 요약
    status: str           # "running" | "completed" | "failed" | "cancelled"
    started_at: float
    finished_at: Optional[float] = None
    exit_code: Optional[int] = None
    logs: list[str] = field(default_factory=list)


def _is_pid_alive(pid: int) -> bool:
    """PID가 살아있는지 확인 (Windows/Linux 호환)."""
    try:
        if sys.platform == "win32":
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if handle:
                kernel32.CloseHandle(handle)
                return True
            return False
        else:
            os.kill(pid, 0)
            return True
    except (OSError, PermissionError):
        return False


def _kill_pid(pid: int) -> bool:
    """PID를 강제 종료 (Windows: taskkill /T로 자식 트리 포함)."""
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True, timeout=10,
            )
        else:
            import signal
            os.kill(pid, signal.SIGTERM)
            time.sleep(0.5)
            if _is_pid_alive(pid):
                os.kill(pid, signal.SIGKILL)
        logger.info("Killed process PID=%d", pid)
        return True
    except Exception as e:
        logger.warning("Failed to kill PID=%d: %s", pid, e)
        return False


def _write_pid_file(pid: int, command: str):
    """PID 파일 생성."""
    try:
        os.makedirs(os.path.dirname(PID_FILE), exist_ok=True)
        with open(PID_FILE, "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "command": command, "started_at": time.time()}, f)
    except Exception as e:
        logger.warning("Failed to write PID file: %s", e)


def _read_pid_file() -> Optional[dict]:
    """PID 파일 읽기."""
    try:
        if os.path.exists(PID_FILE):
            with open(PID_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.warning("Failed to read PID file: %s", e)
    return None


def _remove_pid_file():
    """PID 파일 삭제."""
    try:
        if os.path.exists(PID_FILE):
            os.remove(PID_FILE)
    except Exception as e:
        logger.warning("Failed to remove PID file: %s", e)


class TaskManager:
    """싱글톤 태스크 매니저. 동시에 1개 태스크만 실행 가능."""

    def __init__(self):
        self._current: Optional[TaskInfo] = None
        self._process: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return self._current is not None and self._current.status == "running"

    def get_status(self) -> dict:
        """현재 태스크 상태 반환."""
        if self._current is None:
            return {"status": "idle"}

        return {
            "task_id": self._current.task_id,
            "command": self._current.command,
            "status": self._current.status,
            "started_at": self._current.started_at,
            "finished_at": self._current.finished_at,
            "exit_code": self._current.exit_code,
            "log_count": len(self._current.logs),
            "elapsed": round(
                (self._current.finished_at or time.time()) - self._current.started_at, 1
            ),
        }

    def get_logs(self, offset: int = 0) -> list[str]:
        """offset 이후의 로그 라인 반환."""
        if self._current is None:
            return []
        return self._current.logs[offset:]

    def start_task(self, args: list[str], command_label: str) -> dict:
        """ingest.py 등을 subprocess로 실행.

        Args:
            args: sys.executable 이후의 인자 리스트
            command_label: UI에 표시할 명령어 요약

        Returns:
            {"task_id": "...", "status": "started"} 또는 에러
        """
        with self._lock:
            if self.is_running:
                return {"error": "이미 실행 중인 태스크가 있습니다", "task_id": self._current.task_id}

            task_id = str(uuid.uuid4())[:8]
            self._current = TaskInfo(
                task_id=task_id,
                command=command_label,
                status="running",
                started_at=time.time(),
            )

            cmd = [sys.executable] + args
            cwd = self._get_project_root()
            logger.info("Starting task %s: %s (cwd=%s)", task_id, " ".join(cmd), cwd)

            try:
                self._process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    cwd=cwd,
                    bufsize=0,
                    env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
                )
                # PID 파일 저장
                _write_pid_file(self._process.pid, command_label)
            except Exception as e:
                import traceback
                self._current.status = "failed"
                self._current.finished_at = time.time()
                self._current.logs.append(f"[ERROR] Failed to start: {e}")
                self._current.logs.append(f"[ERROR] cmd: {cmd}")
                self._current.logs.append(traceback.format_exc())
                logger.error("Task start failed: %s", e)
                return {"error": str(e)}

            # 백그라운드 스레드에서 stdout 읽기
            thread = threading.Thread(
                target=self._read_output,
                args=(task_id,),
                daemon=True,
            )
            thread.start()

            return {"task_id": task_id, "status": "started"}

    def cancel(self) -> dict:
        """실행 중인 태스크 취소."""
        if not self.is_running or self._process is None:
            return {"error": "실행 중인 태스크가 없습니다"}

        try:
            _kill_pid(self._process.pid)
            self._current.status = "cancelled"
            self._current.finished_at = time.time()
            self._current.logs.append("[CANCELLED] 사용자에 의해 취소됨")
            _remove_pid_file()
            return {"status": "cancelled", "task_id": self._current.task_id}
        except Exception as e:
            return {"error": str(e)}

    def cleanup(self):
        """서버 종료 시 호출. 실행 중인 subprocess를 강제 종료."""
        if self._process and self.is_running:
            logger.info("Cleanup: killing running task (PID=%d)", self._process.pid)
            _kill_pid(self._process.pid)
            if self._current:
                self._current.status = "cancelled"
                self._current.finished_at = time.time()
                self._current.logs.append("[CLEANUP] 서버 종료로 인해 중단됨")
        _remove_pid_file()

    @staticmethod
    def cleanup_orphans():
        """서버 시작 시 호출. PID 파일에 남은 고아 프로세스 정리."""
        info = _read_pid_file()
        if info is None:
            return

        pid = info.get("pid")
        cmd = info.get("command", "unknown")

        if pid and _is_pid_alive(pid):
            logger.warning("Orphan process found: PID=%d (%s) — killing", pid, cmd)
            _kill_pid(pid)
        else:
            logger.info("Stale PID file found (PID=%d, not alive) — removing", pid)

        _remove_pid_file()

    def _read_output(self, task_id: str):
        """subprocess stdout을 실시간으로 읽어 logs에 추가 (스레드에서 실행)."""
        try:
            for raw_line in iter(self._process.stdout.readline, b""):
                decoded = raw_line.decode("utf-8", errors="replace").rstrip("\n\r")
                if self._current and self._current.task_id == task_id:
                    self._current.logs.append(decoded)

            # 프로세스 종료 대기
            self._process.wait()
            exit_code = self._process.returncode

            if self._current and self._current.task_id == task_id:
                if self._current.status == "running":
                    self._current.status = "completed" if exit_code == 0 else "failed"
                self._current.exit_code = exit_code
                self._current.finished_at = time.time()
                elapsed = round(self._current.finished_at - self._current.started_at, 1)
                self._current.logs.append(f"[DONE] exit_code={exit_code} ({elapsed}s)")
                _remove_pid_file()

        except Exception as e:
            if self._current and self._current.task_id == task_id:
                self._current.status = "failed"
                self._current.finished_at = time.time()
                self._current.logs.append(f"[ERROR] {e}")
                _remove_pid_file()

    @staticmethod
    def _get_project_root() -> str:
        """프로젝트 루트 디렉토리 반환."""
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# 싱글톤
_task_manager: Optional[TaskManager] = None


def get_task_manager() -> TaskManager:
    global _task_manager
    if _task_manager is None:
        _task_manager = TaskManager()
    return _task_manager
