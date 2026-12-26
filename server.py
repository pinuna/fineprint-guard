#!/usr/bin/env python3
"""FinePrint Guard — single-file backend (Python 3.12 standard library only).

What it does
------------
Serves the static web UI and exposes a small JSON API that sends a document image
(contest poster, booking/cancellation screen, checkout page, notice ...) directly to
Nebius Token Factory's OpenAI-compatible endpoint, runs NVIDIA Nemotron 3.5 Super VL
on it, and returns a structured "fine-print audit":

    verdict (TRAP / CAUTION / PASS), deadline in KST, hidden traps with verbatim
    quotes + severity, requirements, and a next-action checklist.

No third-party router or provider sits in the path: the HTTP request goes straight to
https://api.tokenfactory.nebius.com/v1/chat/completions.

Environment
-----------
    NEBIUS_TOKEN_FACTORY_API_KEY   required for live analysis (never logged/printed)
    NEBIUS_MODEL                   default: nvidia/Nemotron-3.5-Super-VL
    NEBIUS_BASE_URL                default: https://api.tokenfactory.nebius.com/v1
    PORT                           default: 8080
    HOST                           default: 127.0.0.1

CLI
---
    python3 server.py                              # start the web app
    python3 server.py --analyze IMAGE [--out J]    # one live analysis -> JSON
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import mimetypes
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
SAMPLES_DIR = ROOT / "samples"
SAMPLE_RESULTS_DIR = SAMPLES_DIR / "results"
CACHE_DIR = ROOT / "cache"

MODEL = os.environ.get("NEBIUS_MODEL", "nvidia/Nemotron-3.5-Super-VL").strip()
BASE_URL = os.environ.get("NEBIUS_BASE_URL", "https://api.tokenfactory.nebius.com/v1").rstrip("/")
API_KEY = os.environ.get("NEBIUS_TOKEN_FACTORY_API_KEY", "").strip()
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8080"))

MAX_UPLOAD_BYTES = 10 * 1024 * 1024          # 10 MB of decoded image
MAX_REQUEST_BYTES = 16 * 1024 * 1024         # base64 overhead
ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp"}
UPSTREAM_TIMEOUT = 180
MAX_TOKENS = int(os.environ.get("FPG_MAX_TOKENS", "12000"))
# Nemotron 3.5 Super VL is a reasoning model: its thinking tokens count against
# max_tokens, so the budget must be generous (12k) and reasoning_effort=low keeps
# the trace short (~4-5k tokens) while still catching every fine-print clause.
# Set FPG_THINKING=off for a faster, cheaper call (~5 s, 0 reasoning tokens),
# or FPG_THINKING=on / FPG_REASONING_EFFORT=medium for deeper review.
ENABLE_THINKING = os.environ.get("FPG_THINKING", "on").lower() not in ("0", "off", "false")
REASONING_EFFORT = os.environ.get("FPG_REASONING_EFFORT", "low").strip().lower()

KST = dt.timezone(dt.timedelta(hours=9))
_LOCK = threading.Lock()

# ---------------------------------------------------------------------------
# Prompt — the audit rubric the model fills in
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are FinePrint Guard, a forensic document auditor. You receive ONE image: a contest poster, event page screenshot, accommodation booking or cancellation-policy screen, checkout screen, notice, or contract excerpt (Korean or English).

Your job: read the WHOLE image — including the smallest, lowest-contrast fine print, footnotes, asterisks (※), parentheses and table cells — and extract the terms that can cost the reader money, their eligibility, their data, or their prize.

Non-negotiable rules:
1. Quote evidence VERBATIM from the image in its original language in every "quote" field. Never paraphrase inside "quote". Never invent text that is not visible; if you are unsure a quote is legible, lower "confidence" and explain in "uncertain".
2. Report only what the image shows. Do not assume external facts about the organizer.
3. Convert every stated deadline to Asia/Seoul (KST, UTC+9) in "deadline_kst" with format "YYYY-MM-DD HH:MM KST". Do the arithmetic carefully: KST = source time + 9 hours for UTC; a "24:00" deadline means 00:00 of the next day. Example: "2027년 2월 27일 24:00(UTC)" → "2027-02-28 09:00 KST". Never echo a UTC/server time as KST. Put the original wording and the conversion in "deadline_note". If no deadline is stated, set "deadline_kst" to null.
4. Be adversarial toward the fine print. Scan the small text line by line, top to bottom, and report EVERY hidden condition — do not drop any; if one sentence contains two conditions, split them into two traps. Use only these trap categories:
   hidden_penalty (cancellation/penalty clauses, non-refundable fees, fees excluded from "free cancellation", deposits),
   auto_renewal (auto-enrolling paid subscriptions, hard-to-cancel channels),
   mandatory_attendance (required in-person events, presentations or ceremonies),
   ai_ban (ban or restriction on AI-generated or AI-edited content),
   referral_code (required/forced referrer or invite codes, commission charged to the user),
   id_card_request (requests for ID card photos, card photos, or other sensitive documents),
   upfront_fee (deposit or fee demanded before receiving a prize/benefit),
   short_link (shortened or obfuscated links such as bit.ly, t.co),
   data_sharing (forced consent to third-party personal-data sharing),
   deadline_timezone (UTC/server-time deadline, conflict between headline date and fine print),
   fee_exclusion (add-on fees excluded from refund; tax withheld),
   copyright (copyright assignment to the organizer),
   eligibility (hidden eligibility limits: age, student status, residency),
   fake_urgency (countdowns, "closing this page cancels your entry" dark patterns),
   other.
5. severity: "high" = direct money loss, identity/data risk, or makes the headline claim misleading; "medium" = materially changes the terms or effort; "low" = worth knowing.
6. verdict: "TRAP" if any high-severity trap exists or the screen is designed to mislead; "CAUTION" if only medium/low traps exist; "PASS" if the terms are clear and fair. The verdict must be consistent with the traps list.
7. Transcribe Korean words exactly as printed (e.g. "숏폼" not "출판", "불가합니다" not "불가능"). Write EVERY free-text explanation (title, verdict_reason, summary, traps[].title, why_it_matters, recommended_action, requirements[].item/detail, checklist[]) in the SAME language as the document (Korean for Korean documents). "quote" stays exactly as printed.
8. Output ONLY one JSON object matching the schema. No markdown fences, no commentary."""

USER_PROMPT_TEMPLATE = """Analyze the attached document image and return a JSON object with exactly these keys:

{
  "document_type": one of "contest_poster" | "contest_notice" | "accommodation_terms" | "booking_confirmation" | "event_page" | "checkout" | "notice" | "contract" | "other",
  "title": string,                      // document title as printed
  "language": ISO code such as "ko" or "en",
  "verdict": "TRAP" | "CAUTION" | "PASS",
  "verdict_reason": string,             // 1-2 sentences
  "summary": string,                    // 2-3 sentences: what the document is and what the reader must know
  "deadline_kst": string | null,        // "YYYY-MM-DD HH:MM KST" or null
  "deadline_note": string | null,       // original deadline wording + conversion note
  "traps": [                            // every hidden condition or risk, most severe first; [] if none
    {
      "id": "T1",
      "severity": "high" | "medium" | "low",
      "category": one of the categories from the system instructions,
      "title": string,                  // short label
      "quote": string,                  // verbatim original text from the image
      "why_it_matters": string,
      "recommended_action": string
    }
  ],
  "requirements": [                     // concrete things the reader must prepare or submit; [] if none
    {"item": string, "detail": string, "required": true | false}
  ],
  "checklist": [string],                // 3-6 ordered next actions for the reader before committing
  "confidence": "high" | "medium" | "low",
  "uncertain": [string]                 // text you could not read clearly; [] if none
}

Additional context from the user (may be empty): {extra}"""

VERDICTS = {"TRAP", "CAUTION", "PASS"}
SEVERITIES = {"high", "medium", "low"}


# ---------------------------------------------------------------------------
# Upstream call — Nebius Token Factory / NVIDIA Nemotron 3.5 Super VL
# ---------------------------------------------------------------------------

def _post_chat(payload: dict) -> dict:
    """POST /chat/completions to Token Factory. Never logs the API key."""
    if not API_KEY:
        raise RuntimeError(
            "NEBIUS_TOKEN_FACTORY_API_KEY is not set on the server. "
            "Export it (see .env.example) and restart, or use the cached demo results."
        )
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "FinePrintGuard/1.0 (+Nebius Token Factory direct)",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=UPSTREAM_TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:600]
        except Exception:
            pass
        raise RuntimeError(f"Token Factory HTTP {e.code}: {detail}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Token Factory connection error: {e.reason}") from None


def _extract_json(text: str) -> dict:
    """Tolerate code fences or stray prose around the JSON object."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty model output")
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    try:
        obj = json.loads(s)
    except json.JSONDecodeError:
        i, j = s.find("{"), s.rfind("}")
        if i < 0 or j <= i:
            raise ValueError(f"no JSON object in model output: {s[:200]!r}")
        obj = json.loads(s[i:j + 1])
    if not isinstance(obj, dict):
        raise ValueError("model output is not a JSON object")
    return obj


def _normalize(obj: dict) -> dict:
    """Clamp the model's JSON to the public schema and drop junk."""
    out: dict = {}
    out["document_type"] = str(obj.get("document_type") or "other").strip()
    out["title"] = str(obj.get("title") or "").strip()
    out["language"] = str(obj.get("language") or "ko").strip().lower()[:8]

    verdict = str(obj.get("verdict") or "CAUTION").strip().upper()
    out["verdict"] = verdict if verdict in VERDICTS else "CAUTION"
    out["verdict_reason"] = str(obj.get("verdict_reason") or "").strip()
    out["summary"] = str(obj.get("summary") or "").strip()

    dl = obj.get("deadline_kst")
    out["deadline_kst"] = str(dl).strip() if dl else None
    dn = obj.get("deadline_note")
    out["deadline_note"] = str(dn).strip() if dn else None

    traps = []
    for i, t in enumerate(obj.get("traps") or [], start=1):
        if not isinstance(t, dict):
            continue
        sev = str(t.get("severity") or "medium").strip().lower()
        traps.append({
            "id": str(t.get("id") or f"T{i}").strip(),
            "severity": sev if sev in SEVERITIES else "medium",
            "category": str(t.get("category") or "other").strip(),
            "title": str(t.get("title") or "").strip(),
            "quote": str(t.get("quote") or "").strip(),
            "why_it_matters": str(t.get("why_it_matters") or "").strip(),
            "recommended_action": str(t.get("recommended_action") or "").strip(),
        })
    order = {"high": 0, "medium": 1, "low": 2}
    traps.sort(key=lambda x: order[x["severity"]])
    out["traps"] = traps

    # Enforce the rubric deterministically: high trap => TRAP, any trap => at least CAUTION.
    sevs = {t["severity"] for t in traps}
    if "high" in sevs:
        out["verdict"] = "TRAP"
    elif traps and out["verdict"] == "PASS":
        out["verdict"] = "CAUTION"
    elif not traps and out["verdict"] == "TRAP":
        out["verdict"] = "PASS"

    reqs = []
    for r in obj.get("requirements") or []:
        if isinstance(r, dict):
            reqs.append({
                "item": str(r.get("item") or "").strip(),
                "detail": str(r.get("detail") or "").strip(),
                "required": bool(r.get("required", True)),
            })
        elif isinstance(r, str) and r.strip():
            reqs.append({"item": r.strip(), "detail": "", "required": True})
    out["requirements"] = reqs

    out["checklist"] = [str(c).strip() for c in (obj.get("checklist") or []) if str(c).strip()]

    conf = str(obj.get("confidence") or "medium").strip().lower()
    out["confidence"] = conf if conf in SEVERITIES else "medium"
    out["uncertain"] = [str(u).strip() for u in (obj.get("uncertain") or []) if str(u).strip()]
    return out


def analyze_image(image_bytes: bytes, mime: str, *, extra_context: str = "") -> dict:
    """Run one live audit. Returns {"result": {...}, "meta": {...}}."""
    if mime not in ALLOWED_MIME:
        raise ValueError(f"unsupported image type: {mime}")
    if len(image_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("image is larger than 10 MB")

    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{mime};base64,{b64}"
    extra = extra_context.strip()[:800] or "(none)"
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": USER_PROMPT_TEMPLATE.replace("{extra}", extra)},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": ENABLE_THINKING},
        "max_tokens": MAX_TOKENS,
        "stream": False,
    }
    if ENABLE_THINKING and REASONING_EFFORT:
        payload["reasoning_effort"] = REASONING_EFFORT

    t0 = time.monotonic()
    try:
        resp = _post_chat(payload)
    except RuntimeError as e:
        # Some deployments reject response_format for a given model; retry once without it.
        if "response_format" in str(e):
            payload.pop("response_format", None)
            resp = _post_chat(payload)
        else:
            raise
    latency_ms = round((time.monotonic() - t0) * 1000)

    choice = (resp.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = message.get("content")
    if isinstance(content, list):  # content parts
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    if not (content or "").strip():
        reason = choice.get("finish_reason")
        rt = ((resp.get("usage") or {}).get("completion_tokens_details") or {}).get("reasoning_tokens")
        raise RuntimeError(
            f"model returned empty content (finish_reason={reason}, reasoning_tokens={rt}). "
            "Raise FPG_MAX_TOKENS or lower FPG_REASONING_EFFORT / disable thinking (FPG_THINKING=off)."
        )

    result = _normalize(_extract_json(content or ""))
    usage = resp.get("usage") or {}
    meta = {
        "model": resp.get("model") or MODEL,
        "requested_model": MODEL,
        "provider": "Nebius Token Factory (direct)",
        "base_url": BASE_URL,
        "request_id": resp.get("id"),
        "finish_reason": choice.get("finish_reason"),
        "latency_ms": latency_ms,
        "reasoning_effort": REASONING_EFFORT if ENABLE_THINKING else "off",
        "usage": {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
            "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
            "image_tokens": ((usage.get("prompt_tokens_details") or {}).get("multimodal_tokens") or {}).get("image"),
        },
        "generated_at": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"),
        "image_sha256": hashlib.sha256(image_bytes).hexdigest()[:16],
        "image_bytes": len(image_bytes),
        "mode": "live",
    }
    return {"result": result, "meta": meta}


# ---------------------------------------------------------------------------
# Samples (demo documents + cached live results)
# ---------------------------------------------------------------------------

DEFAULT_SAMPLES = [
    {
        "id": "contest_poster",
        "image": "contest_poster.png",
        "title": {"ko": "공모전 포스터 — 깨알 유의사항", "en": "Contest poster — fine-print rules"},
        "blurb": {
            "ko": "1,000만 원 상금 포스터. 작은 글씨 속 UTC 마감·대면 발표·AI 금지·추천인 코드를 찾아낸다.",
            "en": "A ₩10M prize poster. Under the small print: UTC deadline, in-person pitch, AI ban, referral code.",
        },
    },
    {
        "id": "hotel_cancellation",
        "image": "hotel_cancellation.png",
        "title": {"ko": "숙소 예약 — '무료 취소'의 함정", "en": "Hotel booking — the 'free cancellation' trap"},
        "blurb": {
            "ko": "초록색 '무료 취소' 배지 아래 숨은 성수기 100% 위약금과 환불 제외 항목.",
            "en": "Behind the green 'free cancellation' badge: peak-season 100% penalty and non-refundable fees.",
        },
    },
    {
        "id": "suspicious_checkout",
        "image": "suspicious_checkout.png",
        "title": {"ko": "경품 이벤트 — 추천코드·자동결제 의심 화면", "en": "Giveaway screen — referral code & auto-billing"},
        "blurb": {
            "ko": "신분증·카드 사진 요구, 자동 가입 유료 멤버십, 보증금, 단축링크가 깔린 응모 화면.",
            "en": "ID/card photo uploads, an auto-enrolled paid membership, an upfront deposit and a short link.",
        },
    },
]


def load_samples() -> list[dict]:
    manifest = SAMPLES_DIR / "samples.json"
    if manifest.exists():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
        except Exception:
            pass
    return DEFAULT_SAMPLES


def sample_by_id(sample_id: str) -> dict | None:
    for s in load_samples():
        if s["id"] == sample_id:
            return s
    return None


def sample_image_path(sample: dict) -> Path:
    name = os.path.basename(sample["image"])
    p = (SAMPLES_DIR / name).resolve()
    if p.parent != SAMPLES_DIR.resolve() or not p.is_file():
        raise FileNotFoundError(f"sample image missing: {name}")
    return p


def sample_cached_result(sample_id: str) -> dict | None:
    p = SAMPLE_RESULTS_DIR / f"{os.path.basename(sample_id)}.json"
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


# ---------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "FinePrintGuard/1.0"

    # -- helpers ------------------------------------------------------------
    def _send_json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, cache: str = "no-store") -> None:
        data = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):  # keep the console quiet about query strings
        sys.stderr.write("[%s] %s - %s\n" % (dt.datetime.now(KST).strftime("%H:%M:%S"), self.address_string(), fmt % args))

    # -- GET ----------------------------------------------------------------
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        try:
            if path in ("/", "/index.html"):
                return self._send_file(STATIC_DIR / "index.html")
            if path.startswith("/static/"):
                rel = os.path.basename(path)
                p = (STATIC_DIR / rel).resolve()
                if p.is_file() and p.parent == STATIC_DIR.resolve():
                    return self._send_file(p)
                return self._send_json(404, {"error": "not found"})
            if path == "/api/health":
                return self._send_json(200, {
                    "ok": True,
                    "app": "FinePrint Guard",
                    "model": MODEL,
                    "provider": "Nebius Token Factory (direct)",
                    "base_url": BASE_URL,
                    "api_key_configured": bool(API_KEY),
                    "samples": len(load_samples()),
                    "time": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"),
                })
            if path == "/api/samples":
                out = []
                for s in load_samples():
                    cached = sample_cached_result(s["id"])
                    out.append({
                        "id": s["id"],
                        "title": s["title"],
                        "blurb": s["blurb"],
                        "image_url": f"/api/samples/{s['id']}/image",
                        "has_cached_result": bool(cached),
                        "cached_verdict": (cached or {}).get("result", {}).get("verdict"),
                    })
                return self._send_json(200, {"samples": out})
            m = re.fullmatch(r"/api/samples/([a-z0-9_]+)/image", path)
            if m:
                s = sample_by_id(m.group(1))
                if not s:
                    return self._send_json(404, {"error": "unknown sample"})
                return self._send_file(sample_image_path(s), cache="public, max-age=3600")
            m = re.fullmatch(r"/api/samples/([a-z0-9_]+)/result", path)
            if m:
                cached = sample_cached_result(m.group(1))
                if not cached:
                    return self._send_json(404, {"error": "no cached result for this sample"})
                return self._send_json(200, cached)
            return self._send_json(404, {"error": "not found"})
        except BrokenPipeError:
            pass
        except Exception as e:  # noqa: BLE001
            self._send_json(500, {"error": str(e)})

    # -- POST ---------------------------------------------------------------
    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/analyze":
            return self._send_json(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_REQUEST_BYTES:
                return self._send_json(413, {"error": "request body missing or too large (max ~12 MB image)"})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return self._send_json(400, {"error": "body must be JSON"})
            if not isinstance(body, dict):
                return self._send_json(400, {"error": "body must be a JSON object"})

            extra_context = str(body.get("context") or "")
            sample_id = body.get("sample_id")

            if sample_id:
                s = sample_by_id(str(sample_id))
                if not s:
                    return self._send_json(404, {"error": "unknown sample"})
                img_path = sample_image_path(s)
                image_bytes = img_path.read_bytes()
                mime = mimetypes.guess_type(img_path.name)[0] or "image/png"
                cache_key = "sample-" + str(sample_id)
            else:
                data_url = body.get("image_data_url") or ""
                mm = re.match(r"^data:([a-z0-9.+/-]+);base64,(.+)$", str(data_url), re.DOTALL | re.IGNORECASE)
                if not mm:
                    return self._send_json(400, {"error": "send either sample_id or image_data_url (data:image/...;base64,...)"})
                mime = mm.group(1).lower()
                if mime not in ALLOWED_MIME:
                    return self._send_json(415, {"error": f"unsupported image type {mime}; use PNG/JPEG/WEBP/GIF/BMP"})
                try:
                    image_bytes = base64.b64decode(mm.group(2), validate=True)
                except Exception:
                    return self._send_json(400, {"error": "image_data_url is not valid base64"})
                cache_key = "upload-" + hashlib.sha256(image_bytes + extra_context.encode()).hexdigest()[:16]

            if not API_KEY:
                return self._send_json(503, {
                    "error": "NEBIUS_TOKEN_FACTORY_API_KEY is not configured on the server. "
                             "Cached demo results still work; set the key and restart for live analysis.",
                    "code": "no_api_key",
                })

            with _LOCK:  # one upstream call at a time — keeps demo costs predictable
                out = analyze_image(image_bytes, mime, extra_context=extra_context)
                out["meta"]["cache_key"] = cache_key
                out["meta"]["mode"] = "live"
                CACHE_DIR.mkdir(exist_ok=True)
                try:
                    (CACHE_DIR / f"{cache_key}.json").write_text(
                        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass
            return self._send_json(200, out)
        except ValueError as e:
            return self._send_json(400, {"error": str(e)})
        except RuntimeError as e:
            return self._send_json(502, {"error": str(e)})
        except BrokenPipeError:
            pass
        except Exception as e:  # noqa: BLE001
            return self._send_json(500, {"error": f"internal error: {e}"})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cli() -> int:
    ap = argparse.ArgumentParser(description="FinePrint Guard server / CLI")
    ap.add_argument("--analyze", metavar="IMAGE", help="run one live analysis on an image and print JSON")
    ap.add_argument("--out", metavar="FILE", help="write the analysis JSON to FILE (with --analyze)")
    ap.add_argument("--context", default="", help="optional extra context for the model")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default=HOST)
    args = ap.parse_args()

    if args.analyze:
        p = Path(args.analyze)
        mime = mimetypes.guess_type(p.name)[0] or "image/png"
        out = analyze_image(p.read_bytes(), mime, extra_context=args.context)
        text = json.dumps(out, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(text + "\n", encoding="utf-8")
            print(f"wrote {args.out}", file=sys.stderr)
        print(text)
        return 0

    if not (STATIC_DIR / "index.html").is_file():
        print("warning: static/index.html not found", file=sys.stderr)
    srv = Server((args.host, args.port), Handler)
    print(f"FinePrint Guard listening on http://{args.host}:{args.port}  (model={MODEL}, api_key={'set' if API_KEY else 'MISSING'})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
