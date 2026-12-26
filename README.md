# FinePrint Guard

**A vision-language fine-print auditor for contest posters, cancellation policies, checkout screens and notices — built for [Nebius AI Builder Hackathon](https://nebiusaibuilderhackathon.devpost.com/) on Nebius Token Factory + NVIDIA Nemotron 3.5 Super VL.**

FinePrint Guard takes a single screenshot or photo of a document and returns a structured audit of the text people actually skip: the asterisks, the 10-pixel gray footnotes, the "free cancellation" badge with an exception hidden two lines below it. For every hidden condition it shows the **verbatim quote**, a **severity**, why it matters, what to do, a **deadline converted to KST**, the **requirements** you must prepare, and a **next-action checklist**. A traffic-light verdict (`TRAP` / `CAUTION` / `PASS`) sits at the top.

![FinePrint Guard — contest poster audit](docs/preview-contest-poster.png)

---

## Table of contents

- [Why fine print](#why-fine-print)
- [What it does](#what-it-does)
- [How Nebius Token Factory and NVIDIA Nemotron 3.5 Super VL are used](#how-nebius-token-factory-and-nvidia-nemotron-35-super-vl-are-used)
- [Architecture](#architecture)
- [Quickstart](#quickstart)
- [Demo samples](#demo-samples)
- [API reference](#api-reference)
- [Audit JSON schema](#audit-json-schema)
- [Measured results](#measured-results)
- [Self-test](#self-test)
- [Regenerating the samples and cached results](#regenerating-the-samples-and-cached-results)
- [Limitations and roadmap](#limitations-and-roadmap)
- [Privacy and safety](#privacy-and-safety)
- [License](#license)

---

## Why fine print

Every day people lose money, prizes, eligibility or personal data to text that was printed **on purpose where nobody reads it**:

- a contest poster whose headline says "apply until 2/28" while the asterisk says **27 Feb 24:00 UTC** (= 28 Feb 09:00 KST);
- a "required 5-minute in-person pitch" whose absence **cancels the prize**;
- a green **"Free cancellation"** badge over a peak-season clause that charges **100 %** and excludes the resort fee and cleaning fee from every refund;
- a giveaway that silently **auto-enrolls a ₩29,900/month membership**, demands an ID-card photo and a ₩29,000 "prize deposit", and asks you to type a **referral code** before anything happens.

These are exactly the traps we meet when auditing contest notices, accommodation terms and event pages. FinePrint Guard is the tool that does that audit from a single image.

## What it does

1. **Drop an image** (PNG/JPG/WEBP/GIF/BMP, up to 10 MB) or press one of three **demo samples**.
2. The backend sends the image **directly** to Nebius Token Factory's `/v1/chat/completions` with `nvidia/Nemotron-3.5-Super-VL`.
3. The model reads the whole page — including the smallest, lowest-contrast print — and returns a strict JSON audit:
   - `verdict` — `TRAP` / `CAUTION` / `PASS` + one-line reason,
   - `deadline_kst` — every deadline converted to **Asia/Seoul (UTC+9)** with the original wording in `deadline_note`,
   - `traps[]` — each hidden condition with **verbatim quote**, `severity` (high/medium/low), `category` (15 fixed categories: hidden_penalty, auto_renewal, mandatory_attendance, ai_ban, referral_code, id_card_request, upfront_fee, short_link, data_sharing, deadline_timezone, fee_exclusion, copyright, eligibility, fake_urgency, other), `why_it_matters` and `recommended_action`,
   - `requirements[]` — what the reader must prepare or submit,
   - `checklist[]` — ordered next actions before committing,
   - `confidence`, `uncertain[]` — where the reading is unsure.
4. The web UI renders the verdict, a trap-severity tally, trap cards (the quote is highlighted in red), requirements, a checkable action list, and the model/latency/token metadata.

**Cached demo mode**: the three samples ship with real results produced by the live model (`samples/results/*.json`), so the UI is fully explorable **without an API key**. Press *"Nemotron으로 실시간 검사"* to re-run any sample (or your own upload) live.

| Suspicious giveaway screen | Hotel cancellation policy |
|---|---|
| ![Giveaway screen audit](docs/preview-suspicious-checkout.png) | ![Hotel cancellation audit](docs/preview-hotel-cancellation.png) |

## How Nebius Token Factory and NVIDIA Nemotron 3.5 Super VL are used

- **Direct Token Factory call, no router.** `server.py` posts to `https://api.tokenfactory.nebius.com/v1/chat/completions` with `model: nvidia/Nemotron-3.5-Super-VL` straight from Python's stdlib `urllib`. No third-party gateway or provider sits between the app and Nebius.
- **NVIDIA Nemotron 3.5 Super VL** is chosen because this task is pure *visual document understanding*: the traps live in tiny, low-contrast Korean text, table cells and footnotes that a text-only pipeline can never see. The model (121 B total / 12 B active, 1 M context, image input) belongs to the official **NVIDIA Nemotron** family that the hackathon's *Best Use of NVIDIA* prize targets.
- **Vision input format.** OpenAI-compatible `content` array: a text part (instructions + JSON schema) and an `image_url` part carrying the image inline as `data:image/png;base64,...` — so no public image hosting is needed.
- **Structured output.** `response_format: {"type": "json_object"}` + a written schema in the prompt; the server still strips code fences and extracts the first `{...}` block defensively, then clamps every field to the public schema.
- **Reasoning control.** Nemotron 3.5 Super VL is a reasoning model and its thinking tokens count against `max_tokens`. Our tests showed that **without** `chat_template_kwargs.enable_thinking=false` the reasoning trace can consume the whole budget and leave `content` empty; **with** thinking on and `reasoning_effort: "low"`, `max_tokens: 12000` gives the best recall (it caught the hidden referral-code clause that the thinking-off run missed). Defaults in `server.py`: `enable_thinking: true`, `reasoning_effort: "low"`, `max_tokens: 12000`. Set `FPG_THINKING=off` for a ~3× faster, ~5× cheaper call (~5 s, 0 reasoning tokens).
- **Deterministic verdict rule.** After parsing, the server enforces the rubric: any `high` trap ⇒ `TRAP`; any trap ⇒ not `PASS`. This keeps the traffic light consistent with the evidence even if the model slips.
- **Cost.** About **$0.008–0.010 per document** at list price ($0.30 / 1M input, $0.90 / 1M output). A Nebius Builder Program $25 Token Factory credit covers roughly 2,500 documents.

## Architecture

```
┌────────────────────────────┐        HTTP (JSON)         ┌────────────────────────────────────┐
│  static/index.html         │  ───────────────────────▶  │  server.py  (Python 3.12 stdlib)   │
│  single-file web UI        │                            │  ThreadingHTTPServer               │
│  · samples / upload / ctx  │  ◀───────────────────────  │  · /api/samples, /api/analyze      │
│  · verdict + trap cards    │    result + meta           │  · prompt + JSON schema            │
└────────────────────────────┘                            │  · normalize + verdict rule        │
                                                          └──────────────┬─────────────────────┘
                                                                         │ HTTPS POST
                                                                         │ Authorization: Bearer <key>
                                                                         ▼
                                            ┌──────────────────────────────────────────────────┐
                                            │ api.tokenfactory.nebius.com/v1/chat/completions  │
                                            │ model: nvidia/Nemotron-3.5-Super-VL              │
                                            │ (image_url data-URL + json_object output)        │
                                            └──────────────────────────────────────────────────┘
```

Repository layout:

```
.
├── server.py                 # single-file backend (stdlib only) + CLI (--analyze)
├── static/
│   └── index.html            # single-file web UI (inline CSS/JS, no external assets)
├── samples/
│   ├── samples.json          # sample manifest (id, image, title, blurb)
│   ├── contest_poster.png    # synthetic demo documents (generated, fictional)
│   ├── hotel_cancellation.png
│   ├── suspicious_checkout.png
│   └── results/*.json        # REAL cached audits from Nemotron 3.5 Super VL
├── tools/
│   ├── make_samples.py       # regenerates the three sample images with Pillow
│   └── selftest.py           # 19-check HTTP self-test against a mock upstream
├── docs/                     # screenshots used in this README
├── LICENSE                   # MIT
├── .env.example
└── .gitignore
```

There is **no** pip dependency for the app itself (stdlib only). `tools/make_samples.py` needs Pillow only if you want to regenerate the sample images; `tools/selftest.py` needs nothing extra.

## Quickstart

```bash
# 1. Get a Token Factory API key (https://tokenfactory.nebius.com → API keys)
export NEBIUS_TOKEN_FACTORY_API_KEY="..."      # or copy .env.example → .env

# 2. Run (Python 3.12+)
python3 server.py                               # → http://127.0.0.1:8080
```

Open <http://127.0.0.1:8080>. The three samples show their cached real results immediately; uploads and the *"Nemotron으로 실시간 검사"* button call the model live.

Without a key the app still starts in **cached demo mode**: samples and their cached results work, live calls return HTTP 503 with a clear message.

Environment variables (see `.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `NEBIUS_TOKEN_FACTORY_API_KEY` | — | required for live analysis (server-side only, never logged) |
| `NEBIUS_MODEL` | `nvidia/Nemotron-3.5-Super-VL` | model id |
| `NEBIUS_BASE_URL` | `https://api.tokenfactory.nebius.com/v1` | Token Factory endpoint |
| `HOST` / `PORT` | `127.0.0.1` / `8080` | listen address |
| `FPG_THINKING` | `on` | `on` = reasoning with `reasoning_effort=low` (~15–22 s); `off` = no reasoning (~5 s) |
| `FPG_REASONING_EFFORT` | `low` | `low` / `medium` / `high` (only when thinking is on) |
| `FPG_MAX_TOKENS` | `12000` | completion budget including reasoning tokens |

CLI — one-shot analysis (used to build the cached results):

```bash
python3 server.py --analyze samples/contest_poster.png --out samples/results/contest_poster.json
```

## Demo samples

All three documents are **original, fictional mock-ups** rendered by `tools/make_samples.py` (no real brand, no real person, license-clean for a public repo).

| Sample | What is planted in the fine print | Live verdict |
|---|---|---|
| `contest_poster.png` — contest poster | UTC deadline ("2/27 24:00 UTC" = 2/28 09:00 KST) under a "1.4 ~ 2.28" headline; mandatory in-person ceremony & 5-min pitch; AI-generation ban; **required referral code**; copyright assignment; 22 % tax withholding; age/student limits | `TRAP` · 7 traps |
| `hotel_cancellation.png` — booking confirmation | Green "Free cancellation 2/12 18:00" badge over: peak-season **100 %** penalty, resort fee + cleaning fee **never refunded**, no-show full charge, 30 % penalty even for force majeure, non-refundable points, 50,000 won deposit hold | `TRAP` · 8 traps |
| `suspicious_checkout.png` — giveaway screen | Forced referral code; ID-card **and credit-card photo upload**; auto-enrolled ₩29,900/mo membership with phone-only cancellation; ₩29,000 "prize deposit" upfront; bit.ly short link; forced third-party data-sharing consent; fake countdown | `TRAP` · 8 traps |

## API reference

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | web UI |
| `GET` | `/api/health` | `{ok, model, provider, base_url, api_key_configured, samples, time}` |
| `GET` | `/api/samples` | sample list incl. `has_cached_result`, `cached_verdict` |
| `GET` | `/api/samples/<id>/image` | sample PNG |
| `GET` | `/api/samples/<id>/result` | cached live result (`{result, meta}`) |
| `POST` | `/api/analyze` | body `{ "sample_id": "contest_poster", "context": "…" }` **or** `{ "image_data_url": "data:image/png;base64,…", "context": "…" }` → `{result, meta}` |

Errors: `400` bad body / base64, `413` too large, `415` unsupported image type, `503 {code:"no_api_key"}` live call without a key, `502` upstream failure (message contains Token Factory's HTTP detail).

## Audit JSON schema

```jsonc
{
  "result": {
    "document_type": "contest_poster | contest_notice | accommodation_terms | booking_confirmation | event_page | checkout | notice | contract | other",
    "title": "…",
    "language": "ko",
    "verdict": "TRAP | CAUTION | PASS",
    "verdict_reason": "…",
    "summary": "…",
    "deadline_kst": "2027-02-28 09:00 KST",   // or null
    "deadline_note": "원문: '2027년 2월 27일 24:00(UTC 기준)' …",
    "traps": [{
      "id": "T1",
      "severity": "high | medium | low",
      "category": "hidden_penalty | … | other",
      "title": "…",
      "quote": "verbatim text from the image",
      "why_it_matters": "…",
      "recommended_action": "…"
    }],
    "requirements": [{ "item": "…", "detail": "…", "required": true }],
    "checklist": ["…"],
    "confidence": "high | medium | low",
    "uncertain": ["…"]
  },
  "meta": {
    "model": "nvidia/Nemotron-3.5-Super-VL",
    "provider": "Nebius Token Factory (direct)",
    "request_id": "chatcmpl-…",
    "finish_reason": "stop",
    "latency_ms": 17782,
    "reasoning_effort": "low",
    "usage": { "prompt_tokens": 2849, "completion_tokens": 8296, "total_tokens": 11145,
               "reasoning_tokens": 6334, "image_tokens": 1532 },
    "generated_at": "2026-12-26 15:12:28 KST",
    "image_sha256": "…", "image_bytes": 189874, "mode": "live"
  }
}
```

## Measured results

Real calls to `https://api.tokenfactory.nebius.com/v1/chat/completions`, model `nvidia/Nemotron-3.5-Super-VL`, `enable_thinking: true`, `reasoning_effort: low`, `max_tokens: 12000`, image 1080×1440 PNG (`image_tokens: 1532`), on 2026-12-26 (KST):

| Sample | Request id | Latency | Prompt tok | Completion tok (reasoning) | Traps found | Verdict | Deadline (KST) | Est. cost |
|---|---|---|---|---|---|---|---|---|
| contest_poster | `chatcmpl-93bd0cf19a0be764` | 17.8 s | 2,849 | 8,296 (6,334) | 7 | TRAP | 2027-02-28 09:00 | $0.0083 |
| hotel_cancellation | `chatcmpl-bc27063273dec8d6` | 18.7 s | 2,849 | 8,579 (6,164) | 8 | TRAP | 2027-02-12 18:00 | $0.0086 |
| suspicious_checkout | `chatcmpl-992c71118e9d6ec2` | 21.8 s | 2,849 | 10,135 (7,901) | 8 | TRAP | — | $0.0100 |

Quality notes from these runs:

- **Caught:** the UTC→KST conversion (contest poster: headline "2.28" vs fine print "2/27 24:00 UTC" → `2027-02-28 09:00 KST`), the mandatory in-person ceremony, the required referral code, the AI ban, copyright assignment, the 22 % withholding; the "free cancellation" fee exclusions and peak-season 100 % penalty; the ID/card photo request, auto-renewing membership, prize deposit, short link and forced data sharing.
- **Verdict rule works:** the raw model answer for the contest poster was inconsistent in one earlier run (CAUTION with high traps) — the server's deterministic rule and the stricter prompt both now yield TRAP.
- **Thinking off (`FPG_THINKING=off`)**: 5.3 s, 1,788 completion tokens, 0 reasoning tokens — much faster/cheaper, but in our test it **missed the referral-code trap** and ranked the AI ban as low. Hence the default is thinking on + `reasoning_effort: low`.
- **Known OCR noise:** quotes occasionally differ by a syllable or two from the printed text (e.g. "패트너" for "파트너", "불가능" for "불가", "본인 명의의"). The meaning is preserved and the quote is still verbatim-ish, but do not treat it as a legal transcript. `suspicious_checkout` was also labelled `contest_poster` as its `document_type`.

## Self-test

```bash
python3 tools/selftest.py
# → 19/19 checks passed
```

The self-test boots `server.py` against a tiny mock Token Factory endpoint (no real spend) and checks: health, static page, sample list, cached result, sample image, live `sample_id` analyze, live upload analyze, that the upstream request really carries `model=nvidia/Nemotron-3.5-Super-VL`, `stream=false`, `response_format=json_object`, the Bearer header and the inline base64 data URL, the verdict-upgrade rule, all error codes (400/404/415), and the no-API-key mode (503 + cached results still served).

## Regenerating the samples and cached results

```bash
python3 tools/make_samples.py                                  # requires Pillow (PIL)
NEBIUS_TOKEN_FACTORY_API_KEY=... python3 server.py \
    --analyze samples/contest_poster.png --out samples/results/contest_poster.json
# repeat for hotel_cancellation.png and suspicious_checkout.png
```

## Limitations and roadmap

- **Single image per audit.** Multi-page PDFs / long terms are not handled yet (next: page loop + merged report).
- **No URL fetching yet.** Planned integration: **Tavily** Search/Extract to pull the official page and cross-check the screenshot against the written rules, which would also open the *Best Use of Tavily* track.
- **No bounding-box overlay.** Quotes are highlighted in the report; drawing red boxes back onto the image is on the roadmap.
- **OCR-grade transcription.** See "Known OCR noise" above.
- **Cost per live call** is ~$0.01 with reasoning on; a batch/cached mode and a "quick scan" (thinking off) preset are natural next steps.

## Privacy and safety

- The API key lives only in the server process environment. It is never sent to the browser, written to disk, or logged.
- Uploaded images are sent only to Nebius Token Factory for inference. The server keeps an in-memory-only result and writes a local `cache/<key>.json` (gitignored) for debugging; nothing is transmitted anywhere else.
- The app does not fetch URLs, does not execute model output, and escapes all model text before rendering it in the page.
- All demo documents are fictional.

## License

[MIT](LICENSE) © 2026 pinuna
