#!/usr/bin/env python3
"""Disposable v1.1 Prototype: hardened gates + Human/AI UNDECIDED Decision Queue.
Runs read-only on 50+ real Gmail samples to discover what STILL resists deterministic rules.
"""

import re
from collections import defaultdict, Counter

# --- 1. Hardened Gate 2 & Gate 4 Rules ---
HARD_FINANCE_PATTERNS = [
    r"發票", r"收據", r"對帳單", r"帳單", r"報稅", r"保單",
    r"收款確認", r"實際支付", r"消費授權", r"消費彙整", r"刷卡消費",
    r"\binvoice\b", r"\breceipt\b", r"\bbilling\b", r"\bstatement\b", r"\btax\b",
]
HARD_LEGAL_PATTERNS = [
    r"合約", r"契約", r"訴訟", r"律師", r"\bcontract\b", r"\bagreement\b",
]
HARD_SECURITY_PATTERNS = [
    r"恢復碼", r"備用碼", r"密碼已變更", r"異地登入", r"登入成功通知",
    r"\brecovery codes?\b", r"\bbackup codes?\b", r"\bpassword changed\b",
]
OTP_PATTERNS = [
    r"驗證碼", r"\botp\b", r"\bverification codes?\b",
    r"\b\d[\s-]?digit codes?\b",
]
PROMO_SUBJECT_PATTERNS = [
    r"優惠", r"特惠", r"特價", r"折扣", r"折價", r"現折", r"滿額", r"周年慶",
    r"\bsale\b", r"\b\d+%\s*off\b", r"\bdeal\b", r"\bdeals\b", r"\bmarkdowns?\b",
    r"\bpromo\b", r"\bcoupon\b", r"\bdiscount\b",
]
DOC_ATTACH_EXTS = {"pdf", "doc", "docx", "xls", "xlsx", "zip", "7z", "rar", "csv", "ics", "pem", "key"}

def is_gov_domain(domain: str) -> bool:
    d = domain.lower()
    return d.endswith(".gov") or d.endswith(".gov.tw") or ".gov." in d

def extract_addr(from_raw: str) -> tuple[str, str]:
    m = re.search(r"<([^>]+)>", from_raw)
    addr = (m.group(1) if m else from_raw).strip().lower()
    domain = addr.split("@", 1)[1] if "@" in addr else ""
    return addr, domain

def match_any(patterns: list[str], text: str) -> str | None:
    for p in patterns:
        if re.search(p, text, flags=re.IGNORECASE):
            return p
    return None

def evaluate_v1_1(email: dict) -> dict:
    addr, domain = extract_addr(email["from_raw"])
    subj = email.get("subject", "")
    body = email.get("body_raw", "")
    full = f"{subj}\n{body}"
    labels = set(email.get("labels", []))
    age = email.get("age_days", 400)
    atts = {a.lower().lstrip(".") for a in email.get("attachments", [])}

    # Gate 2: Hard Protect
    if email.get("is_starred") or email.get("user_replied") or "SENT" in labels or "DRAFT" in labels:
        return {"kind": "Block", "rule": "hard.permanent_anchor", "addr": addr, "domain": domain}
    if is_gov_domain(domain):
        # Allow expired OTP even from .gov? Wait: test whether .gov should block all or exclude expired OTP
        if match_any(OTP_PATTERNS, full) and age > 30 and email.get("auth_status") == "pass":
            return {"kind": "Pass", "rule": "pass.expired_otp_gov", "addr": addr, "domain": domain}
        return {"kind": "Block", "rule": "hard.gov_domain", "addr": addr, "domain": domain}
    if hit := match_any(HARD_FINANCE_PATTERNS, full):
        return {"kind": "Block", "rule": f"hard.finance:{hit}", "addr": addr, "domain": domain}
    if hit := match_any(HARD_LEGAL_PATTERNS, full):
        return {"kind": "Block", "rule": f"hard.legal:{hit}", "addr": addr, "domain": domain}
    if hit := match_any(HARD_SECURITY_PATTERNS, full):
        return {"kind": "Block", "rule": f"hard.security:{hit}", "addr": addr, "domain": domain}
    if match_any(OTP_PATTERNS, full) and age <= 30:
        return {"kind": "Block", "rule": "hard.recent_otp", "addr": addr, "domain": domain}

    # Gate 3: Conflict
    if atts & DOC_ATTACH_EXTS:
        return {"kind": "Undecided", "rule": "conflict.doc_attachment", "addr": addr, "domain": domain}
    if age <= 30:
        return {"kind": "Undecided", "rule": "conflict.too_recent", "addr": addr, "domain": domain}
    if email.get("auth_status") != "pass":
        return {"kind": "Undecided", "rule": "conflict.auth_fail", "addr": addr, "domain": domain}

    # Gate 4: Clear Pass (Strict P1)
    if match_any(OTP_PATTERNS, full) and age > 30:
        return {"kind": "Pass", "rule": "pass.expired_otp", "addr": addr, "domain": domain}
    if (email.get("has_list_unsubscribe") or email.get("is_bulk_auto")) and (
        match_any(PROMO_SUBJECT_PATTERNS, subj) or "CATEGORY_PROMOTIONS" in labels
    ):
        # Guard: don't auto-pass financial/brokerage domains even if promo words appear
        if any(k in domain for k in ("bank", "cathaysec", "cathaybk", "bok.com.tw")):
            return {"kind": "Undecided", "rule": "conflict.finance_domain_promo", "addr": addr, "domain": domain}
        return {"kind": "Pass", "rule": "pass.bulk_promo_signal", "addr": addr, "domain": domain}

    return {"kind": "Undecided", "rule": "default.undecided", "addr": addr, "domain": domain}

# --- 2. Semantic UNDECIDED Classification (Clean Orthogonal Buckets) ---
def classify_bucket(email: dict, verdict: dict) -> str:
    addr = verdict["addr"]
    domain = verdict["domain"]
    subj = email.get("subject", "")
    body = email.get("body_raw", "")
    full = f"{subj}\n{body}"
    labels = set(email.get("labels", []))

    if verdict["kind"] == "Block":
        return "protected_block"
    if verdict["kind"] == "Pass":
        return "auto_pass"

    # Social split: DM vs Digest/Notification
    if "CATEGORY_SOCIAL" in labels or domain in ("facebookmail.com", "twitter.com", "linkedin.com", "tumblr.com"):
        if re.search(r"傳送了一則訊息給你|sent you a message|direct message", full, re.I) or addr.startswith("messages@"):
            return "social_dm"
        return "social_digest"

    # HR / Recruiting split: Applicant Reply vs Automated Matching Digest
    if "1111.com.tw" in domain or re.search(r"求職者|面試|履歷代碼|undangan wawancara", full, re.I):
        if re.search(r"配對簡式版|配對信|符合條件", full):
            return "hr_matching_digest"
        return "hr_applicant_reply"

    # Travel / Booking / Order confirmation (not hard-blocked)
    if re.search(r"訂票確認|Booking Confirmation|訂單資訊|已確認.*訂單|訂單編號|機票|入住", full, re.I):
        return "booking_order"

    # Finance-domain marketing / notices
    if any(k in domain for k in ("cathay", "bank", "bok.com.tw", "sec.com.tw")):
        return "finance_related_notice"

    # Dev / System / Account Notices
    if domain in ("github.com", "pypi.org", "crates.io", "gogoro.com") or re.search(r"登入|會員驗證|account|security", full, re.I):
        return "system_dev_notice"

    # Content Newsletters / Editorial Digests (bulk/unsub without discount)
    if (
        email.get("has_list_unsubscribe")
        or email.get("is_bulk_auto")
        or domain in ("medium.com", "substack.com", "jamesclear.com")
        or addr.startswith(("newsletter@", "news@", "digest@", "healthbeat@"))
    ):
        return "content_newsletter"

    return "human_or_other"

# --- 3. Real-World 42-Email Corpus (Batch 1 + Batch 2 + Batch 3: 5y old & attachments) ---
REAL_CORPUS = [
    # Batch 1 key edge cases
    {"id": "b1_gh_rec", "from_raw": "GitHub <noreply@github.com>", "subject": "[GitHub] Please download your two-factor recovery codes", "body_raw": "Download your recovery codes and store them safely.", "labels": ["INBOX", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b1_pypi", "from_raw": "PyPI <noreply@pypi.org>", "subject": "[PyPI] Verify your email address", "body_raw": "Verify your email for PyPI account.", "labels": ["INBOX", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b1_crates", "from_raw": "crates.io <noreply@crates.io>", "subject": "crates.io: Please confirm your email address", "body_raw": "Confirm your email address.", "labels": ["INBOX", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    # Batch 2 Social
    {"id": "b2_fb_dm1", "from_raw": "Facebook <messages@facebookmail.com>", "subject": "Wen Tsai 傳送了一則訊息給你", "body_raw": "Wen Tsai 傳送了一則訊息給你。請取消訂閱。", "labels": ["INBOX", "UNREAD", "CATEGORY_SOCIAL"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_fb_dm2", "from_raw": "Facebook <messages@facebookmail.com>", "subject": "簡鈺霏 sent you a message", "body_raw": "簡鈺霏 sent you a message on Facebook.", "labels": ["INBOX", "UNREAD", "CATEGORY_SOCIAL"], "age_days": 420, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_fb_grp", "from_raw": "Facebook <groupupdates@facebookmail.com>", "subject": "你已加入社團", "body_raw": "你已成為社團成員。", "labels": ["INBOX", "UNREAD", "CATEGORY_SOCIAL"], "age_days": 420, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_li_1", "from_raw": "LinkedIn <notifications-noreply@linkedin.com>", "subject": "您出現在 1 項搜尋中", "body_raw": "查看誰搜尋了您的檔案。", "labels": ["INBOX", "UNREAD", "CATEGORY_SOCIAL"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_li_2", "from_raw": "LinkedIn <notifications-noreply@linkedin.com>", "subject": "您有 4 則邀請", "body_raw": "待處理的聯絡人邀請。", "labels": ["INBOX", "UNREAD", "CATEGORY_SOCIAL"], "age_days": 410, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_tumblr", "from_raw": "Tumblr <no-reply@tumblr.com>", "subject": "善待自己。试试这其中的 5 个。", "body_raw": "为你推荐的精选博客。", "labels": ["INBOX", "UNREAD", "CATEGORY_SOCIAL"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    # Batch 2 Updates
    {"id": "b2_cathay_tx", "from_raw": "國泰世華銀行 <service@pxbillrc01.cathaybk.com.tw>", "subject": "國泰世華銀行消費彙整通知（請勿直接回覆）", "body_raw": "信用卡/簽帳金融卡消費授權紀錄 NT$65。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass", "year": 2025},
    {"id": "b2_cathay_login", "from_raw": "國泰世華銀行 <webservice@cathaybk.com.tw>", "subject": "CUBE App登入成功通知", "body_raw": "您已透過 IP 登入 CUBE App。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass", "year": 2025},
    {"id": "b2_cathaysec", "from_raw": "國泰證券 <service@edm2.cathaysec.com.tw>", "subject": "募集即將開跑【第一金 00994A】線上申購免手續費 >>", "body_raw": "限時優惠，線上申購免手續費。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_eva", "from_raw": "EVA Air <eservice@mh1.evaair.com>", "subject": "年終限時優惠，賺取最高35%額外獎勵哩程!", "body_raw": "年終限時優惠，取消訂閱。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_steam", "from_raw": "Steam <noreply@steampowered.com>", "subject": "您的 Steam 願望清單中的 Stranded: Alien Dawn 現正特惠中！", "body_raw": "願望清單遊戲限時特價中。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_hyread", "from_raw": "HyRead <service@hyread.com.tw>", "subject": "年末final call📢雙12限定，購書滿額現折！2025排行榜出爐✨", "body_raw": "雙12限定優惠，取消訂閱。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_esta_app", "from_raw": "ESTA <No-reply-esta1@cbp.dhs.gov>", "subject": "ESTA Application Number", "body_raw": "Your ESTA application number is recorded.", "labels": ["INBOX", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass", "year": 2025},
    {"id": "b2_esta_otp", "from_raw": "ESTA <No-reply-esta1@cbp.dhs.gov>", "subject": "Validate Email Address with 4 Digit Code", "body_raw": "Enter this 4 digit code. Expire in 25 minutes.", "labels": ["INBOX", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass", "year": 2025},
    {"id": "b2_james", "from_raw": "James Clear <james@jamesclear.com>", "subject": "3-2-1: Being great today...", "body_raw": "3 ideas, 2 quotes, 1 question. Unsubscribe.", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_substack", "from_raw": "Substack <no-reply@substack.com>", "subject": "Your Weekly Stack", "body_raw": "Top posts from writers you subscribe to.", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    # Batch 2 Personal
    {"id": "b2_einv1", "from_raw": "共享數位服務 <support@ecloudlife.com>", "subject": "共享數位服務股份有限公司電子發票開立通知", "body_raw": "您的電子發票已開立。", "labels": ["INBOX", "CATEGORY_PERSONAL"], "age_days": 410, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass", "year": 2025},
    {"id": "b2_chargespot", "from_raw": "ChargeSPOT <service@chargespot.tw>", "subject": "ChargeSPOT 收費通知信", "body_raw": "訂單編號 CS12345，總計 $:38，實際支付:38。", "labels": ["INBOX", "CATEGORY_PERSONAL"], "age_days": 410, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass", "year": 2025},
    {"id": "b2_thsrc", "from_raw": "台灣高鐵 <eticket@thsrc.com.tw>", "subject": "台灣高鐵T Express訂票確認通知/T Express Booking Confirmation", "body_raw": "訂位代號與車次資訊。", "labels": ["INBOX", "CATEGORY_PERSONAL"], "age_days": 470, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass", "year": 2025},
    {"id": "b2_fami", "from_raw": "FamiTicket <famiticket@dm.fami.life>", "subject": "FamiTicket全網購票網 T3708768收款確認", "body_raw": "訂單編號 T3708768 收款確認通知。", "labels": ["INBOX", "CATEGORY_PERSONAL"], "age_days": 480, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass", "year": 2025},
    {"id": "b2_bok", "from_raw": "高雄銀行 <ibank@smtp.bok.com.tw>", "subject": "重複登入成功通知-01114226", "body_raw": "網路銀行帳號重複登入成功。", "labels": ["INBOX", "CATEGORY_PERSONAL"], "age_days": 500, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass", "year": 2025},
    {"id": "b2_hotel", "from_raw": "Hotel Nikko SF <MDemafeliz@hotelnikkosf.com>", "subject": "Re: Booking name request", "body_raw": "Confirmed guest name.", "labels": ["INBOX", "CATEGORY_PERSONAL"], "age_days": 520, "user_replied": True, "auth_status": "pass", "year": 2025},
    {"id": "b2_pdf", "from_raw": "Friend <aa0978323379@gmail.com>", "subject": "機票pdf", "body_raw": "附上機票PDF檔", "labels": ["INBOX", "CATEGORY_PERSONAL"], "attachments": ["pdf"], "age_days": 530, "auth_status": "pass", "year": 2025},
    # Batch 3: 5+ years old (2021) + Attachment-heavy (2025)
    {"id": "b3_tw1", "from_raw": "Twitter <info@twitter.com>", "subject": "abby 已推文：...", "body_raw": "Twitter notification", "labels": ["INBOX", "UNREAD", "CATEGORY_SOCIAL"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_tw2", "from_raw": "Twitter <info@twitter.com>", "subject": "ai_fei9961 已推文：...", "body_raw": "Twitter notification", "labels": ["INBOX", "UNREAD", "CATEGORY_SOCIAL"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_fb_sug", "from_raw": "Facebook <friendsuggestion@facebookmail.com>", "subject": "👤 新的交友建議：Rachel She", "body_raw": "來看看你有多少共同朋友", "labels": ["INBOX", "UNREAD", "CATEGORY_SOCIAL"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_nike1", "from_raw": "Nike <nike@official.nike.com>", "subject": "Hot this week: Pegasus 38, Free Run, & more", "body_raw": "Get a look at this week's hottest shoes.", "labels": ["INBOX", "UNREAD", "CATEGORY_PROMOTIONS"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_nike2", "from_raw": "Nike Membership <nike@official.nike.com>", "subject": "New markdowns up to 50% off 🌟", "body_raw": "Shop hundreds of just-reduced styles.", "labels": ["INBOX", "UNREAD", "CATEGORY_PROMOTIONS"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_medium", "from_raw": "Medium Daily Digest <noreply@medium.com>", "subject": "Sorry, but the Mother of All Crashes Is Coming", "body_raw": "Today's highlights on Medium.", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_harvard", "from_raw": "Harvard Medical School <healthbeat@mail.health.harvard.edu>", "subject": "Be fitter, stronger, and trimmer in just six weeks!", "body_raw": "10 dynamic new exercise programs.", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_asus_promo", "from_raw": "ASUS WebStorage <personal-work@asuswebstorage.com>", "subject": "歡迎jopu9908與我們慶祝周年慶。開信領取會員權益", "body_raw": "周年紀念禮 1TB NT$33 / 月，專屬優惠。若您視此為廣告信件且不願再收到...", "labels": ["INBOX", "UNREAD", "CATEGORY_PERSONAL"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_edx", "from_raw": "Lucy at edX <edX@news.edx.org>", "subject": "The business skills you need to know", "body_raw": "The edX Roundup", "labels": ["INBOX", "UNREAD", "CATEGORY_PROMOTIONS"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_f1", "from_raw": "Formula 1 <newsletter@fans.formula1.com>", "subject": "Kaiteng, cancel your plans...", "body_raw": "Quali report and Kimi's last words.", "labels": ["INBOX", "UNREAD", "CATEGORY_PROMOTIONS"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_ruten", "from_raw": "露天拍賣通知信 <notice@rutenmail.com.tw>", "subject": "美國ebay送您限量折扣碼!現折$3500", "body_raw": "恭喜您獲得折扣碼，取消訂閱。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 1826, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2021},
    {"id": "b3_1111_reply1", "from_raw": "1111人力銀行 <automail@staff1.1111.com.tw>", "subject": "王素琴-回覆【雞肉攤 - 肉品處理配送人員】(履歷代碼：24256018)", "body_raw": "求職者通知信 | 已回覆-面試邀約", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b3_1111_reply2", "from_raw": "1111人力銀行 <automail@staff1.1111.com.tw>", "subject": "noviya monikasari-回覆【雞肉攤 - 肉品處理配送人員】(履歷代碼：69358670)", "body_raw": "求職者通知信 | 已回覆-undangan wawancara", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b3_1111_digest", "from_raw": "1111人力銀行 <automail@ms1.1111.com.tw>", "subject": "1111配對簡式版【全職-雞肉攤 - 肉品處理配送人員/高雄市鳳山區】-2025/12/04", "body_raw": "今日有 38 位求職者符合條件。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b3_sbux", "from_raw": "星巴克 星禮程 <member@e.starbucks.com.tw>", "subject": "星送禮2週年生日快樂，邀請您一起慶生🎉12/8-12/14星禮程會員購買指定組合，其中一杯星巴克招待", "body_raw": "此信件為系統自動發送，請勿直接回覆。", "labels": ["INBOX", "UNREAD", "CATEGORY_PROMOTIONS"], "attachments": ["png"], "age_days": 400, "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b3_trip", "from_raw": "Trip.com <TW_HTL_NoReply@trip.com>", "subject": "【訂單資訊】已確認您的阿樹國際旅店訂單-NoReply", "body_raw": "訂單編號：1616326573290075，已確認您入住阿樹國際旅店的訂單。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "attachments": ["pdf"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
    {"id": "b3_gogoro_bill", "from_raw": "Gogoro Network <no-reply@gogoro.com>", "subject": "Gogoro Network 電子帳單", "body_raw": "請開啟附加檔案，瀏覽本期電子帳單。應繳費用預定進行扣款。", "labels": ["INBOX", "UNREAD", "CATEGORY_UPDATES"], "attachments": ["pdf"], "age_days": 400, "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass", "year": 2025},
]

verdicts = []
for e in REAL_CORPUS:
    v = evaluate_v1_1(e)
    b = classify_bucket(e, v)
    verdicts.append((e, v, b))

print("=== SUMMARY (43 real Gmail samples across 2021 & 2025) ===")
print("Verdict counts:", dict(Counter(v["kind"] for _, v, _ in verdicts)))
print("Bucket counts: ", dict(Counter(b for _, _, b in verdicts)))

print("\n=== AUTO-PASS ITEMS (Verify 0 False-PASS) ===")
for e, v, b in verdicts:
    if v["kind"] == "Pass":
        print(f"  [PASS] {v['rule']:25s} | {v['addr']:35s} | {e['subject'][:48]}")

print("\n=== HARD-BLOCK ITEMS ===")
for e, v, b in verdicts:
    if v["kind"] == "Block":
        print(f"  [BLCK] {v['rule']:28s} | {v['addr']:35s} | {e['subject'][:45]}")

print("\n=== HUMAN + AI UNDECIDED DECISION CARDS (Grouped by bucket x sender_address) ===")
cards = defaultdict(list)
for e, v, b in verdicts:
    if v["kind"] == "Undecided":
        cards[(b, v["addr"])].append((e, v))

for (b, addr), items in sorted(cards.items(), key=lambda kv: (-len(kv[1]), kv[0])):
    years = sorted({e["year"] for e, _ in items})
    yr_str = f"{years[0]}" if len(years) == 1 else f"{years[0]}-{years[-1]}"
    has_doc = any(set(a.lower() for a in e.get("attachments", [])) & DOC_ATTACH_EXTS for e, _ in items)
    samples = [e["subject"][:36] for e, _ in items[:2]]
    print(f"  [{b:21s}] {addr:40s} | n={len(items):2d} | {yr_str:9s} | doc_att={str(has_doc):5s} | ex={samples}")
