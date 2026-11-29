import json
import re
import unicodedata
import urllib.parse
import urllib.request

# A short offline list for setup. The app can still accept any VietQR bank BIN.
COMMON_BANKS = [
    ("Vietcombank", "970436"),
    ("VietinBank", "970415"),
    ("BIDV", "970418"),
    ("Agribank", "970405"),
    ("MBBank", "970422"),
    ("Techcombank", "970407"),
    ("ACB", "970416"),
    ("VPBank", "970432"),
    ("TPBank", "970423"),
    ("Sacombank", "970403"),
    ("HDBank", "970437"),
    ("VIB", "970441"),
    ("SHB", "970443"),
    ("MSB", "970426"),
    ("OCB", "970448"),
    ("Eximbank", "970431"),
    ("LPBank", "970449"),
    ("PVcomBank", "970412"),
]


def _ascii_text(value):
    text = unicodedata.normalize("NFD", str(value or ""))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.replace("Đ", "D").replace("đ", "d")
    return text


def clean_transfer_note(prefix, room_code, month):
    month_clean = str(month or "").replace("-", "")
    raw = f"{prefix or 'TIEN TRO'} {room_code or ''} {month_clean}".strip()
    raw = _ascii_text(raw).upper()
    raw = re.sub(r"[^A-Z0-9 ]+", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    return raw[:50]


def build_vietqr_url(bank_bin, account_no, amount, note, account_name="", template="qr_only"):
    bank_bin = str(bank_bin or "").strip()
    account_no = re.sub(r"\s+", "", str(account_no or ""))
    if not bank_bin or not account_no:
        return ""
    try:
        amount_int = max(0, int(round(float(amount or 0))))
    except Exception:
        amount_int = 0
    params = {"amount": str(amount_int), "addInfo": clean_transfer_note(note, "", "")}
    if account_name:
        params["accountName"] = str(account_name).strip()
    query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    return f"https://img.vietqr.io/image/{urllib.parse.quote(bank_bin)}-{urllib.parse.quote(account_no)}-{template}.png?{query}"


def payment_url_from_payload(payment, amount):
    if not payment:
        return ""
    return build_vietqr_url(
        payment.get("bank_bin"),
        payment.get("account_no"),
        amount,
        payment.get("note", ""),
        payment.get("account_name", ""),
        payment.get("template", "qr_only"),
    )


def download_vietqr_png(payment, amount, timeout=8):
    url = payment_url_from_payload(payment, amount)
    if not url:
        return None
    req = urllib.request.Request(url, headers={"User-Agent": "NhaTroManager/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    if not data or len(data) < 100:
        return None
    return data


def fetch_vietqr_banks(timeout=5):
    """Fetch supported bank list. Falls back to COMMON_BANKS when offline."""
    try:
        req = urllib.request.Request(
            "https://api.vietqr.io/v2/banks",
            headers={"User-Agent": "NhaTroManager/5.0"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        rows = []
        for item in payload.get("data") or []:
            if not item.get("transferSupported"):
                continue
            name = str(item.get("shortName") or item.get("code") or "").strip()
            bank_bin = str(item.get("bin") or "").strip()
            if name and bank_bin:
                rows.append((name, bank_bin))
        if rows:
            return sorted(rows, key=lambda x: x[0].lower())
    except Exception:
        pass
    return list(COMMON_BANKS)
