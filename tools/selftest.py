#!/usr/bin/env python3
"""Self-test for FinePrint Guard — no real API spend.

Starts a tiny mock Token Factory /chat/completions server, points server.py at it
via NEBIUS_BASE_URL, and exercises every HTTP route (samples, cached results,
live analyze for sample & upload, error paths, and the no-API-key mode).

    python3 tools/selftest.py
"""
from __future__ import annotations

import base64
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

CANNED = {
    "document_type": "contest_poster",
    "title": "테스트 포스터",
    "language": "ko",
    "verdict": "CAUTION",  # high trap present -> server must upgrade to TRAP
    "verdict_reason": "위약금 조항이 숨어 있습니다.",
    "summary": "테스트 문서 요약.",
    "deadline_kst": "2027-02-28 09:00 KST",
    "deadline_note": "원문 UTC 마감 + 9시간",
    "traps": [{
        "id": "T1", "severity": "high", "category": "hidden_penalty", "title": "숨은 위약금",
        "quote": "취소 시 100% 위약금", "why_it_matters": "돈이 나갑니다", "recommended_action": "확인하세요",
    }],
    "requirements": [{"item": "재학증명서", "detail": "본선 시 제출", "required": True}],
    "checklist": ["자격 확인", "마감 확인"],
    "confidence": "high",
    "uncertain": [],
}

seen = {"requests": []}


class MockTF(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        seen["requests"].append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        resp = {
            "id": "chatcmpl-mock-1",
            "model": body.get("model"),
            "choices": [{"finish_reason": "stop", "index": 0,
                         "message": {"role": "assistant", "content": json.dumps(CANNED, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 123, "completion_tokens": 45, "total_tokens": 168,
                      "completion_tokens_details": {"reasoning_tokens": 0},
                      "prompt_tokens_details": {"multimodal_tokens": {"image": 100}}},
        }
        data = json.dumps(resp).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_port(port: int, timeout: float = 8.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            socket.create_connection(("127.0.0.1", port), 0.3).close()
            return True
        except OSError:
            time.sleep(0.1)
    return False


def req(url: str, data: dict | None = None):
    body = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"} if body else {})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            return resp.status, (json.loads(raw) if "json" in ctype else raw), ctype
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw), e.headers.get("Content-Type", "")
        except Exception:
            return e.code, raw, e.headers.get("Content-Type", "")


def start_app(mock_port: int, key: str | None) -> tuple[subprocess.Popen, int]:
    port = free_port()
    env = dict(os.environ)
    env["PORT"] = str(port)
    env["HOST"] = "127.0.0.1"
    env["NEBIUS_BASE_URL"] = f"http://127.0.0.1:{mock_port}/v1"
    env["FPG_THINKING"] = "off"
    if key is None:
        env.pop("NEBIUS_TOKEN_FACTORY_API_KEY", None)
    else:
        env["NEBIUS_TOKEN_FACTORY_API_KEY"] = key
    proc = subprocess.Popen([sys.executable, str(APP / "server.py")], cwd=str(APP), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert wait_port(port), "server did not start"
    return proc, port


def check(results: list, name: str, cond: bool, detail: str = ""):
    results.append((name, cond, detail))
    print(("  PASS " if cond else "  FAIL ") + name + (f" — {detail}" if detail and not cond else ""))


def main() -> int:
    mock_port = free_port()
    mock = HTTPServer(("127.0.0.1", mock_port), MockTF)
    threading.Thread(target=mock.serve_forever, daemon=True).start()

    results: list = []
    proc, port = start_app(mock_port, "test-key-123")
    base = f"http://127.0.0.1:{port}"
    try:
        # --- health & static
        st, h, _ = req(base + "/api/health")
        check(results, "GET /api/health 200 + model", st == 200 and h["model"] == "nvidia/Nemotron-3.5-Super-VL" and h["api_key_configured"])
        st, raw, ctype = req(base + "/")
        check(results, "GET / serves HTML", st == 200 and b"FinePrint Guard" in raw and "text/html" in ctype)

        # --- samples
        st, s, _ = req(base + "/api/samples")
        check(results, "GET /api/samples returns 3 with cached results",
              st == 200 and len(s["samples"]) == 3 and all(x["has_cached_result"] for x in s["samples"]))
        st, c, _ = req(base + "/api/samples/contest_poster/result")
        check(results, "cached contest_poster result verdict=TRAP", st == 200 and c["result"]["verdict"] == "TRAP" and c["meta"]["mode"] == "live")
        st, img, ctype = req(base + "/api/samples/hotel_cancellation/image")
        check(results, "sample image is PNG", st == 200 and img[:4] == b"\x89PNG" and ctype == "image/png")
        st, _, _ = req(base + "/api/samples/nope/result")
        check(results, "unknown sample -> 404", st == 404)

        # --- live analyze via sample_id
        seen["requests"].clear()
        st, out, _ = req(base + "/api/analyze", {"sample_id": "contest_poster", "context": "대학생"})
        ok = st == 200 and out["result"]["verdict"] == "TRAP" and out["meta"]["mode"] == "live" \
            and out["meta"]["request_id"] == "chatcmpl-mock-1" and out["meta"]["usage"]["total_tokens"] == 168
        check(results, "POST /api/analyze (sample_id) -> 200 + verdict upgraded to TRAP", ok, json.dumps(out)[:200])
        up = seen["requests"][0] if seen["requests"] else {}
        body = up.get("body", {})
        check(results, "upstream called directly with Nemotron model + stream=False + json_object",
              up.get("path") == "/v1/chat/completions" and body.get("model") == "nvidia/Nemotron-3.5-Super-VL"
              and body.get("stream") is False and body.get("response_format") == {"type": "json_object"}
              and body.get("chat_template_kwargs") == {"enable_thinking": False})
        check(results, "api key sent as Bearer header", up.get("auth") == "Bearer test-key-123")
        content = body.get("messages", [{}, {}])[1].get("content", [])
        has_img = any(p.get("type") == "image_url" and p["image_url"]["url"].startswith("data:image/png;base64,") for p in content)
        check(results, "image sent inline as base64 data URL", has_img)
        check(results, "user context reaches the prompt", "대학생" in json.dumps(body, ensure_ascii=False))

        # --- live analyze via uploaded data URL
        b64 = base64.b64encode((APP / "samples" / "suspicious_checkout.png").read_bytes()).decode()
        st, out2, _ = req(base + "/api/analyze", {"image_data_url": "data:image/png;base64," + b64})
        check(results, "POST /api/analyze (image_data_url) -> 200", st == 200 and out2["result"]["verdict"] == "TRAP")

        # --- error paths
        st, e, _ = req(base + "/api/analyze", {"foo": 1})
        check(results, "missing image -> 400", st == 400)
        st, e, _ = req(base + "/api/analyze", {"image_data_url": "data:text/plain;base64,aGk="})
        check(results, "unsupported mime -> 415", st == 415)
        st, e, _ = req(base + "/api/analyze", {"image_data_url": "data:image/png;base64,@@@not-base64@@@"})
        check(results, "bad base64 -> 400", st == 400)
        st, e, _ = req(base + "/api/nope")
        check(results, "unknown route -> 404", st == 404)
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    # --- no API key mode
    proc2, port2 = start_app(mock_port, None)
    try:
        base2 = f"http://127.0.0.1:{port2}"
        st, h2, _ = req(base2 + "/api/health")
        check(results, "no-key mode: health reports api_key_configured=false", st == 200 and h2["api_key_configured"] is False)
        st, c2, _ = req(base2 + "/api/samples/hotel_cancellation/result")
        check(results, "no-key mode: cached results still served", st == 200 and c2["result"]["verdict"] == "TRAP")
        st, e2, _ = req(base2 + "/api/analyze", {"sample_id": "hotel_cancellation"})
        check(results, "no-key mode: live analyze -> 503 no_api_key", st == 503 and e2.get("code") == "no_api_key")
    finally:
        proc2.terminate()
        proc2.wait(timeout=5)
        mock.shutdown()

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
