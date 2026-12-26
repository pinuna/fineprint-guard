#!/usr/bin/env python3
"""Generate the three synthetic demo documents for FinePrint Guard.

Every sample is an original, fictional mock (no real brand, no real person)
rendered with Pillow so the demo stays license-clean for a public repo.

    python3 tools/make_samples.py            # writes samples/*.png
"""
from __future__ import annotations

import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.abspath(os.path.join(HERE, "..", "samples"))

FONT_KR = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"
FONT_KR_SERIF = "/usr/share/fonts/pickle-hwp/NotoSerifCJKkr-Regular.ttf"

W, H = 1080, 1440


def font(size: int, serif: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_KR_SERIF if serif and os.path.exists(FONT_KR_SERIF) else FONT_KR
    return ImageFont.truetype(path, size)


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    """Greedy wrap that works for Korean (character-level) and Latin words."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        cur = ""
        for ch in paragraph:
            if draw.textlength(cur + ch, font=fnt) <= max_w:
                cur += ch
            else:
                # keep trailing spaces with previous line
                lines.append(cur.rstrip())
                cur = ch.lstrip()
        lines.append(cur)
    return lines


def draw_block(draw, x, y, text, fnt, fill, max_w, line_h, stroke=0, stroke_fill=None) -> int:
    for line in wrap(draw, text, fnt, max_w):
        draw.text((x, y), line, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
        y += line_h
    return y


# --------------------------------------------------------------------------
# Sample 1 — contest poster with fine-print traps (verdict: TRAP)
# --------------------------------------------------------------------------
def make_contest_poster(path: str) -> None:
    img = Image.new("RGB", (W, H), "#0d1b3f")
    d = ImageDraw.Draw(img)

    # decorative bands
    d.rectangle([0, 0, W, 20], fill="#ff4d3d")
    d.rectangle([0, 340, W, 344], fill="#2b4390")
    d.rectangle([0, 772, W, 776], fill="#2b4390")

    d.text((70, 64), "2027 전국 대학생 숏폼 영상 공모전", font=font(40), fill="#9db4ff",
           stroke_width=1, stroke_fill="#9db4ff")
    d.text((70, 138), "내일의 일상을\n한 컷에 담아라", font=font(86), fill="#ffffff",
           stroke_width=2, stroke_fill="#ffffff", spacing=8)

    d.text((70, 376), "총 상금 1,000만 원", font=font(64), fill="#ffd447", stroke_width=2, stroke_fill="#ffd447")
    d.text((70, 470), "대상 500만 원 · 최우수상 200만 원 · 우수상 3편 각 100만 원", font=font(28), fill="#d7defa")

    d.text((70, 548), "접수 2027.1.4 ~ 2.28", font=font(42), fill="#ffffff", stroke_width=1, stroke_fill="#ffffff")
    d.text((70, 614), "주제  「내가 꿈꾸는 2027년의 일상」   |   분량  60~90초 세로형 숏폼 (9:16)", font=font(27), fill="#d7defa")
    d.text((70, 664), "주최  한국청년영상재단     후원  미래콘텐츠진흥원", font=font(27), fill="#d7defa")
    d.text((70, 714), "문의  contest@kyvf.example.kr  (평일 10:00~17:00, 점심시간 12:00~13:00 제외)", font=font(24), fill="#9db4ff")

    # fine print
    fy = 796
    d.text((70, fy), "※ 유의사항 (반드시 확인)", font=font(28), fill="#ffffff", stroke_width=1, stroke_fill="#ffffff")
    fy += 48
    f_small = font(21)
    fine = [
        "※ 참가 자격: 공고일 기준 만 19세~29세 대학(원)생에 한하며, 휴학생·졸업유예자도 포함됩니다. 재학증명서는 본선 진출 시 제출합니다.",
        "※ 접수 마감: 2027년 2월 27일 24:00(UTC 기준). 서버 시간 기준이며 마감 후에는 접수 및 수정이 불가합니다.",
        "※ 수상자는 2027년 3월 21일(일) 오후 2시 서울 종로구에서 열리는 오프라인 시상식 및 5분 대면 발표에 반드시 참석해야 하며, 불참 시 수상이 취소됩니다.",
        "※ AI 생성 이미지·음성·자막 및 AI 편집 도구의 사용은 금지됩니다. (자동 자막 기능에 한해 예외)",
        "※ 응모 폼의 '추천인 코드'란은 필수 입력이며, 추천인 코드를 입력하지 않거나 타인의 코드를 입력하면 심사 대상에서 제외됩니다.",
        "※ 입상작의 영상·스토리보드 저작권은 주최 측에 귀속되며, 상금 지급 시 제세공과금 22%를 공제한 금액을 지급합니다.",
        "※ 본선 진출자는 3월 7일까지 개인 포트폴리오와 SNS 공개 계정 링크를 추가 제출해야 합니다.",
    ]
    for line in fine:
        fy = draw_block(d, 70, fy, line, f_small, "#b9c4e4", W - 140, 31)
        fy += 10

    d.rectangle([0, H - 14, W, H], fill="#ff4d3d")
    img.save(path, "PNG", optimize=True)


# --------------------------------------------------------------------------
# Sample 2 — accommodation booking confirmation (verdict: CAUTION/TRAP)
# --------------------------------------------------------------------------
def make_hotel_cancellation(path: str) -> None:
    img = Image.new("RGB", (W, H), "#ffffff")
    d = ImageDraw.Draw(img)

    # top bar
    d.rectangle([0, 0, W, 96], fill="#12266b")
    d.text((56, 28), "STAYNEST  ·  예약 확인", font=font(34), fill="#ffffff", stroke_width=1, stroke_fill="#ffffff")
    d.text((W - 250, 36), "예약번호 SN-77041288", font=font(22), fill="#c3d0ff")

    d.text((56, 130), "오션브리즈 리조트  ·  디럭스 오션뷰 스위트", font=font(42), fill="#111827",
           stroke_width=1, stroke_fill="#111827")
    d.text((56, 196), "체크인  2027. 2. 13.(토) 15:00   |   체크아웃  2027. 2. 15.(월) 11:00   |   성인 2명 · 2박",
           font=font(25), fill="#4b5563")

    # big green pill
    d.rounded_rectangle([56, 256, 640, 322], radius=33, fill="#16a34a")
    d.text((84, 269), "무료 취소  2027. 2. 12.(금) 18:00까지", font=font(31), fill="#ffffff",
           stroke_width=1, stroke_fill="#ffffff")

    # payment summary box
    d.rounded_rectangle([56, 356, W - 56, 684], radius=18, outline="#d1d5db", width=2, fill="#f9fafb")
    d.text((84, 376), "결제 금액", font=font(28), fill="#374151", stroke_width=1, stroke_fill="#374151")
    rows = [
        ("객실 요금 (2박)", "520,000원"),
        ("리조트 피 (2인 × 2박 × 35,000원)", "140,000원"),
        ("청소비 (1회)", "180,000원"),
        ("쿠폰 할인", "-0원"),
    ]
    ry = 430
    for a, b in rows:
        d.text((84, ry), a, font=font(24), fill="#4b5563")
        d.text((W - 84 - d.textlength(b, font=font(24)), ry), b, font=font(24), fill="#111827")
        ry += 40
    d.line([84, ry + 4, W - 84, ry + 4], fill="#d1d5db", width=2)
    d.text((84, ry + 18), "최종 결제 금액", font=font(30), fill="#111827", stroke_width=1, stroke_fill="#111827")
    total = "840,000원"
    d.text((W - 84 - d.textlength(total, font=font(38)), ry + 10), total, font=font(38), fill="#d97706",
           stroke_width=1, stroke_fill="#d97706")

    # fine print
    fy = 726
    d.text((56, fy), "취소 및 환불 규정 (예약 약관)", font=font(30), fill="#111827", stroke_width=1, stroke_fill="#111827")
    fy += 50
    f_small = font(22)
    fine = [
        "1. '무료 취소' 표시는 객실 요금(520,000원)에만 적용되며, 리조트 피 140,000원과 청소비 180,000원은 취소 시에도 환불되지 않습니다.",
        "2. 성수기(2/13~2/15) 예약은 체크인 14일 전부터 취소·변경 시 총 숙박요금의 100%가 위약금으로 청구됩니다. 화면의 '무료 취소' 표시와 무관하게 적용됩니다.",
        "3. 체크인 당일 취소 또는 노쇼(No-show) 시 객실 요금 전액과 리조트 피 100%가 청구됩니다.",
        "4. 천재지변, 항공기 결항, 질병 등의 사유로 취소하더라도 위약금은 최대 30%가 부과되며, 증빙을 제출해도 면제되지 않습니다.",
        "5. 취소 수수료는 영업일 기준 7~14일 이내에 카드사 정책에 따라 환급되며, 예약 시 사용한 포인트는 환불되지 않습니다.",
        "6. 체크인 24시간 경과 후에는 예약 변경이 불가하며, 조기 체크아웃 시 잔여 숙박 요금은 환불되지 않습니다.",
        "7. 체크인 시 1인당 보증금 50,000원이 별도로 카드에 사전 승인되며, 퇴실 후 7일 이내에 해제됩니다.",
        "8. 본 예약에는 취소 불가 특가 요금이 적용되었을 수 있으며, 요금 유형은 결제 완료 후 이메일로만 안내됩니다.",
    ]
    for line in fine:
        fy = draw_block(d, 56, fy, line, f_small, "#374151", W - 112, 34)
        fy += 12

    d.line([0, H - 60, W, H - 60], fill="#e5e7eb", width=2)
    d.text((56, H - 46), "STAYNEST 고객센터 1588-0000  ·  본 화면은 데모용 가상 예약입니다.", font=font(19), fill="#9ca3af")
    img.save(path, "PNG", optimize=True)


# --------------------------------------------------------------------------
# Sample 3 — suspicious giveaway / checkout screen (verdict: TRAP)
# --------------------------------------------------------------------------
def make_suspicious_checkout(path: str) -> None:
    img = Image.new("RGB", (W, H), "#fff7fb")
    d = ImageDraw.Draw(img)

    d.rectangle([0, 0, W, 150], fill="#ff2d75")
    d.text((56, 30), "★ 2027 신년 감사 이벤트", font=font(46), fill="#ffffff", stroke_width=2, stroke_fill="#ffffff")
    d.text((56, 96), "맥북 프로 M5 + 에어팟 3세트 증정!", font=font(30), fill="#ffe3ec")

    d.text((56, 190), "3초 만에 응모 완료하기", font=font(52), fill="#111827", stroke_width=2, stroke_fill="#111827")
    d.text((56, 262), "남은 시간  00 : 02 : 41  (이 화면을 닫으면 응모가 취소됩니다)", font=font(26), fill="#e11d48")

    # fake progress steps
    steps = ["1  추천코드 입력", "2  카카오톡 연동", "3  휴대폰 본인인증", "4  신분증 · 카드 등록"]
    sx = 56
    for s in steps:
        w = d.textlength(s, font=font(24)) + 40
        d.rounded_rectangle([sx, 320, sx + w, 378], radius=29, fill="#ffffff", outline="#ff8ab0", width=2)
        d.text((sx + 20, 333), s, font=font(24), fill="#9d174d")
        sx += w + 14

    # fake buttons
    d.rounded_rectangle([56, 420, W - 56, 506], radius=16, fill="#ff2d75")
    d.text((300, 443), "지금 바로 응모하기  →", font=font(38), fill="#ffffff", stroke_width=1, stroke_fill="#ffffff")
    d.rounded_rectangle([56, 526, W - 56, 596], radius=16, fill="#ffe3ec", outline="#ff8ab0", width=2)
    d.text((220, 544), "친구 3명 초대하고 추가 응모권 5장 받기", font=font(30), fill="#be123c")

    # input mock
    d.rounded_rectangle([56, 632, W - 56, 704], radius=12, outline="#9ca3af", width=2, fill="#ffffff")
    d.text((80, 652), "추천인 코드  [ FRIEND-92K ]", font=font(32), fill="#111827")

    # fine print
    fy = 744
    d.text((56, fy), "※ 이벤트 유의사항", font=font(28), fill="#374151", stroke_width=1, stroke_fill="#374151")
    fy += 46
    f_small = font(21)
    fine = [
        "※ 응모 완료를 위해 아래 [추천인 코드]란에 'FRIEND-92K'를 반드시 입력해 주세요. 친구가 이 코드를 입력하면 추천인에게 1,000원이 적립됩니다.",
        "※ 이벤트 참여 시 신분증 사본(앞·뒷면)과 본인 명의 신용카드 앞면 사진을 필수로 업로드해 주세요. 미제출 시 당첨이 취소됩니다.",
        "※ 응모 완료 시 파트너 쇼핑몰 '몰리(Molly+)' 유료 멤버십(월 29,900원, 자동 갱신)에 자동 가입되며, 해지는 고객센터(평일 10:00~17:00) 유선 전화로만 가능합니다.",
        "※ 당첨자에게는 별도 공지 없이 안내된 계좌로 '수상 확정 보증금 29,000원'을 먼저 납부하도록 안내드리며, 미납부 시 당첨이 무효 처리됩니다.",
        "※ 단축링크 bit.ly/win-2027 로 친구를 초대할 수 있으며, 초대한 친구가 유료 멤버십에 가입하면 추천 수수료 5%가 다음 달 카드 대금에 함께 청구됩니다.",
        "※ 본 이벤트는 (주)미래컴퍼니가 주최하며, 응모 시 개인정보의 제3자 제공(제휴 마케팅사 12곳)에 동의한 것으로 간주합니다.",
        "※ 이벤트 내용은 예고 없이 변경될 수 있으며, 최종 해석 권한은 주최 측에 있습니다.",
    ]
    for line in fine:
        fy = draw_block(d, 56, fy, line, f_small, "#4b5563", W - 112, 33)
        fy += 12

    d.rectangle([56, H - 120, W - 56, H - 44], outline="#d1d5db", width=2)
    d.text((76, H - 108), "개인정보 수집·이용 동의  ■ 전체 동의   |   제3자 제공 동의  ■   |   자동 결제 동의  ■",
           font=font(21), fill="#6b7280")
    img.save(path, "PNG", optimize=True)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    jobs = {
        "contest_poster.png": make_contest_poster,
        "hotel_cancellation.png": make_hotel_cancellation,
        "suspicious_checkout.png": make_suspicious_checkout,
    }
    for name, fn in jobs.items():
        path = os.path.join(OUT_DIR, name)
        fn(path)
        print(f"wrote {path} ({os.path.getsize(path):,} bytes)")


if __name__ == "__main__":
    main()
