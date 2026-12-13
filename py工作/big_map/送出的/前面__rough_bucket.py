def _bucket_a(labels, domain):
    if "SPAM" in labels:
        return "SpamFolder"
    if re.search(r'\.gov($|\.)', domain):
        return "FinanceImportant(Gov)"
    if "CATEGORY_SOCIAL" in labels or domain in SOCIAL_DOMAINS:
        return "Social"
    if domain in HR_DOMAINS:
        return "HR"
    return ""


def _bucket_b(labels, domain, has_unsub, subject):
    if re.search(r'bank|cathay|fubon|esunbank|sinopac|yuanta|bok\.com\.tw', domain):
        return "FinanceRelated"
    if domain in DEV_DOMAINS:
        return "SystemDevNotice"
    if has_unsub or "CATEGORY_PROMOTIONS" in labels:
        if re.search(r'優惠|折扣|特賣|sale|% off|promo|deal', subject.lower()):
            return "PromoNewsletter"
        return "ContentNewsletter"
    return ""
