"""评测接口客户端。按请求尝试次数统计成功率，只对成功请求统计耗时。"""

from __future__ import annotations

import json
import time
from contextlib import contextmanager

import httpx

from .common import API, DEFAULT_PASS, DEFAULT_USER, RESULTS, write_json


class Client:
    def __init__(self, base: str, token: str):
        self.http = httpx.Client(
            base_url=base.rstrip("/") + API, timeout=120.0,
            headers={"Authorization": f"Bearer {token}"},
        )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.http.close()

    def get(self, path: str):
        return self.http.get(path).raise_for_status().json()

    def post(self, path: str, **kwargs):
        return self.http.post(path, **kwargs).raise_for_status().json()

    def timed_post(self, path: str, section: str, **kwargs):
        with measure(section):
            return self.post(path, **kwargs)

    def answer(self, question: str, kb_id: int | None, track: str) -> str:
        """开放问答、选择题和盲评都保留失败占位，避免漏掉失败样本。"""
        payload = {"question": question}
        if kb_id is not None:
            payload["kb_id"] = kb_id
        body, error = timed_post_retry(self, "/qa", f"{track}./qa", json=payload)
        return (body or {}).get("answer") or error


def login(base: str, username: str = DEFAULT_USER, password: str = DEFAULT_PASS) -> Client:
    """登录评测账号，账号不存在时沿用自动注册流程。"""
    credentials = {"username": username, "password": password}
    with httpx.Client(base_url=base.rstrip("/") + API, timeout=30.0) as http:
        response = http.post("/auth/login", json=credentials)
        if response.status_code in (401, 403, 404):
            response = http.post("/auth/register", json={**credentials, "display_name": "医疗评测"})
        token = response.raise_for_status().json()["access_token"]
    return Client(base, token)


def timed_post_retry(client: Client, path: str, section: str, attempts: int = 3, **kwargs):
    """仅重试网络错误和 5xx。4xx 保留原始错误，避免整批被误判为模型答错。"""
    error = ""
    for attempt in range(attempts):
        try:
            return client.timed_post(path, section, **kwargs), ""
        except httpx.HTTPStatusError as exc:
            if not exc.response.is_server_error:
                raise
            error = f"<HTTP {exc.response.status_code}>"
        except httpx.RequestError as exc:
            error = f"<{type(exc).__name__}>"
        if attempt + 1 < attempts:
            time.sleep(3)
    return None, error


_perf_times: dict[str, list[float]] = {}
_perf_fails: dict[str, int] = {}


@contextmanager
def measure(section: str):
    """一次操作只记一次。失败时保留原异常，不把失败耗时算进均值。"""
    times = _perf_times.setdefault(section, [])
    start = time.perf_counter()
    try:
        yield
    except Exception:
        _perf_fails[section] = _perf_fails.get(section, 0) + 1
        raise
    else:
        times.append((time.perf_counter() - start) * 1000)


def flush_perf() -> None:
    """更新本轮运行过的指标，保留其他评测的统计。"""
    if not _perf_times:
        return
    path = RESULTS / "system_perf.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for section, times in _perf_times.items():
        n_ok, n_fail = len(times), _perf_fails.get(section, 0)
        data[section] = {
            "n_ok": n_ok, "n_fail": n_fail,
            "success_rate": round(n_ok / (n_ok + n_fail), 4),
            "avg_ms": round(sum(times) / n_ok, 1) if times else None,
            "min_ms": round(min(times), 1) if times else None,
            "max_ms": round(max(times), 1) if times else None,
        }
    write_json(path, data)
    _perf_times.clear()
    _perf_fails.clear()
    print("工程指标写入", path)
