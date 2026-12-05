"""Generates synthetic, fully fictional demo data (CSV + mock SMS / payment-app screenshots + complaints).

Run:  python sample_data/generate_samples.py
All names, UPI IDs and account numbers are fictional and masked.
"""
import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

OUT = Path(__file__).resolve().parent
FONT_CANDIDATES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial Unicode.ttf", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
                   "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"]
BOLD_CANDIDATES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"]

def font(size, bold=False):
    for p in (BOLD_CANDIDATES if bold else []) + FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def inr(x):
    return f"₹{x:,.0f}"

HIST_PAYEES = [("swiggy@icici", "Swiggy"), ("zomato@hdfcbank", "Zomato"), ("bigbasket@axisbank", "BigBasket"), ("jio.prepaid@ybl", "Jio Prepaid"),
               ("pspcl.electricity@sbi", "PSPCL Electricity"), ("uber.india@axisbank", "Uber India"), ("ramesh.dairy@paytm", "Ramesh Dairy"),
               ("amazonpay@apl", "Amazon Pay"), ("citymetro.recharge@okaxis", "City Metro Recharge")]

def history(rng, end, days, salary_day_offset, pre_balance_target):
    rows, t = [], end - timedelta(days=days)
    seq = 0
    while t < end - timedelta(hours=2):
        t += timedelta(days=rng.choice([0.5, 1, 1, 1.5, 2]), hours=rng.randint(-2, 2))
        t = t.replace(hour=rng.randint(8, 21), minute=rng.randint(0, 59), second=rng.randint(0, 59))
        if t >= end - timedelta(hours=2):
            break
        seq += 1
        vpa, name = rng.choice(HIST_PAYEES)
        amt = rng.choice([80, 120, 150, 240, 310, 420, 560, 780, 960, 1250, 1800, 2200, 2500])
        rows.append({"ts": t, "amount": amt, "direction": "debit", "vpa": vpa, "name": name})
    # every regular payee is used at least once early on, so only the fraud payee looks "new"
    for k, (vpa, name) in enumerate(HIST_PAYEES):
        ts0 = (end - timedelta(days=days - 1) + timedelta(hours=9 + k * 3)).replace(minute=rng.randint(0, 59), second=rng.randint(0, 59))
        rows.append({"ts": ts0, "amount": rng.choice([120, 240, 310, 420, 560]), "direction": "debit", "vpa": vpa, "name": name})
    sal = end - timedelta(days=salary_day_offset)
    rows.append({"ts": sal.replace(hour=9, minute=2, second=11), "amount": 62000, "direction": "credit", "vpa": "acme.payroll@icici", "name": "ACME PAYROLL"})
    rows.sort(key=lambda r: r["ts"])
    delta = sum(r["amount"] if r["direction"] == "credit" else -r["amount"] for r in rows)
    bal = pre_balance_target - delta
    for i, r in enumerate(rows):
        bal += r["amount"] if r["direction"] == "credit" else -r["amount"]
        r["balance"] = bal
        r["txn_id"] = f"UPI{r['ts']:%y%m%d}{rng.randint(10000, 99999)}"
    return rows, bal

def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["txn_id", "timestamp", "amount", "direction", "payee_vpa", "payee_name", "channel", "status", "balance_after"])
        for r in rows:
            w.writerow([r["txn_id"], r["ts"].strftime("%Y-%m-%d %H:%M:%S"), f"{r['amount']:.2f}", r["direction"], r["vpa"], r["name"], "UPI", "success", f"{r['balance']:.2f}"])

def payment_screenshot(path, amount, payee_name, vpa, ts, ref, acct="XXXX4821", status="success", show_ref=True, truth_amount=None):
    W, H = 540, 960
    im = Image.new("RGB", (W, H), "#F4F6F8")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 70], fill="#5B2FA8")
    d.text((24, 22), "PayEasy", font=font(26, True), fill="white")
    d.text((W - 150, 28), "9:41", font=font(18), fill="white")
    d.ellipse([W // 2 - 48, 130, W // 2 + 48, 226], fill="#2E9E5B")
    d.line([W // 2 - 22, 180, W // 2 - 6, 198, W // 2 + 26, 156], fill="white", width=10)
    d.text((W // 2, 262), "Payment Successful" if status == "success" else "Payment Failed", font=font(28, True), fill="#1B1B1B", anchor="mm")
    d.text((W // 2, 330), inr(amount), font=font(60, True), fill="#111111", anchor="mm")
    d.text((W // 2, 392), f"Paid to {payee_name}", font=font(24), fill="#333", anchor="mm")
    d.text((W // 2, 426), vpa, font=font(20), fill="#666", anchor="mm")
    d.rounded_rectangle([24, 480, W - 24, 800], radius=18, fill="white", outline="#DDE1E6")
    lines = [("Date & time", ts.strftime("%d %b %Y, %I:%M:%S %p")), ("From account", acct), ("UPI Ref No.", ref if show_ref else "—"), ("Status", "Completed" if status == "success" else "Failed"), ("Mode", "UPI")]
    y = 505
    for k, v in lines:
        d.text((44, y), k, font=font(19), fill="#777")
        d.text((W - 44, y), v, font=font(19, True), fill="#222", anchor="ra")
        y += 58
    d.text((W // 2, 850), "Powered by UPI", font=font(17), fill="#999", anchor="mm")
    meta = PngInfo()
    truth = {"doc_type": "payment_app", "amount": truth_amount if truth_amount is not None else amount, "timestamp": ts.isoformat(), "payee_vpa": vpa, "payee_name": payee_name,
             "txn_ref": ref if show_ref else None, "status": status, "direction": "debit", "sender": None, "message_text": None, "mentions_otp": False,
             "notes": "" if show_ref else "Transaction reference not visible in screenshot"}
    meta.add_text("fraudcase_demo", json.dumps(truth))
    im.save(path, pnginfo=meta)

def sms_screenshot(path, sender, ts, text_visible, text_masked, vpa=None):
    W, H = 540, 960
    im = Image.new("RGB", (W, H), "#EDEDED")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 90], fill="#FFFFFF")
    d.text((24, 34), "←", font=font(26), fill="#222")
    d.text((70, 30), sender, font=font(24, True), fill="#111")
    d.text((W // 2, 130), ts.strftime("Today, %I:%M %p"), font=font(17), fill="#888", anchor="mm")
    words, lines, cur = text_visible.split(), [], ""
    for w in words:
        if d.textlength(cur + " " + w, font=font(21)) > 400:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    lines.append(cur)
    h = 40 + 30 * len(lines)
    d.rounded_rectangle([24, 160, 24 + 440, 160 + h], radius=20, fill="#FFFFFF", outline="#DDD")
    for i, ln in enumerate(lines):
        d.text((44, 180 + 30 * i), ln, font=font(21), fill="#222")
    meta = PngInfo()
    truth = {"doc_type": "sms", "amount": None, "timestamp": ts.isoformat(), "payee_vpa": vpa, "payee_name": None, "txn_ref": None, "status": None, "direction": None,
             "sender": sender, "message_text": text_masked, "mentions_otp": True, "notes": ""}
    meta.add_text("fraudcase_demo", json.dumps(truth))
    im.save(path, pnginfo=meta)

def build_case(n, rng, name, phone, end, incident, pre_balance, shots, complaint, sms=None, reference_extra=None, shot_overrides=None):
    folder = OUT / f"case{n}"
    folder.mkdir(exist_ok=True)
    rows, bal = history(rng, end, 28, 14, pre_balance)
    inc_rows = []
    for i, (ts, amt, vpa, pname) in enumerate(incident, 1):
        bal -= amt
        inc_rows.append({"ts": ts, "amount": amt, "direction": "debit", "vpa": vpa, "name": pname, "balance": bal, "txn_id": f"UPI{ts:%y%m%d}{rng.randint(10000, 99999)}"})
    rows += inc_rows
    write_csv(folder / "transactions.csv", rows)
    files = ["transactions.csv"]
    if sms:
        sms_screenshot(folder / "sms_otp.png", **sms)
        files.append("sms_otp.png")
    for i, spec in enumerate(shots, 1):
        idx = spec["idx"]
        r = inc_rows[idx]
        kwargs = dict(amount=r["amount"], payee_name=r["name"], vpa=r["vpa"], ts=r["ts"], ref=r["txn_id"], acct="XXXX" + phone[-4:])
        kwargs.update(spec.get("override", {}))
        kwargs["truth_amount"] = kwargs.get("amount")
        payment_screenshot(folder / f"payment_{i}.png", **kwargs)
        files.append(f"payment_{i}.png")
    (folder / "complaint.txt").write_text(complaint, encoding="utf-8")
    files.append("complaint.txt")
    ref = {"ordered_txn_ids": [r["txn_id"] for r in inc_rows], "times": {r["txn_id"]: r["ts"].replace(microsecond=0).isoformat() for r in inc_rows}}
    ref.update(reference_extra or {})
    manifest = {"customer_name": name, "phone": phone, "lang": "en", "incident_date": incident[0][0].date().isoformat(), "files": files, "reference": ref}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    # convenience copy at top-level for easy upload from the UI
    return folder

def main():
    # ---------------- Case 1: the brief's scenario, evidence is consistent ----------------
    d1 = datetime(2026, 11, 14, 14, 21, 10)
    inc1 = [(d1, 18000, "kycsupport7781@ybl", "R K ENTERPRISES"), (d1 + timedelta(minutes=2, seconds=5), 15000, "kycsupport7781@ybl", "R K ENTERPRISES"),
            (d1 + timedelta(minutes=5, seconds=30), 15000, "kycsupport7781@ybl", "R K ENTERPRISES")]
    c1 = ("Namaste, my name is Meera Sharma. On 14 November around 2:08 PM I got a call from a person who said he was from my bank's KYC department and that my account "
          "would be blocked today if KYC was not updated. He sounded very official. Around 2:20 PM I received an SMS with a code and he asked me to read it out, so I shared the OTP with him. "
          "After that I got messages that money was debited. Three transactions happened, 48,000 rupees in total, within a few minutes. I never sent money to anyone knowingly. "
          "The number he called from was 98765 43210. I have taken screenshots of the SMS and the payment app.")
    build_case(1, random.Random(11), "Meera Sharma", "+91 98100 24821", d1, inc1, 56250,
               shots=[{"idx": 0}, {"idx": 1}, {"idx": 2}], complaint=c1,
               sms=dict(sender="VM-SAFEBK", ts=datetime(2026, 11, 14, 14, 19, 32),
                        text_visible="482915 is your OTP for adding new payee kycsupport7781@ybl. Valid for 10 minutes. Do not share this OTP with anyone. -SafeBank",
                        text_masked="****** is your OTP for adding new payee kycsupport7781@ybl. Valid for 10 minutes. Do not share this OTP with anyone. -SafeBank", vpa="kycsupport7781@ybl"),
               reference_extra={"expected_discrepancy_types": []})

    # ---------------- Case 2: contradictory evidence (demo script steps 3-4) ----------------
    d2 = datetime(2026, 11, 16, 14, 41, 5)
    inc2 = [(d2, 20000, "refundhelp.desk@paytm", "R K TRADERS"), (d2 + timedelta(minutes=2, seconds=45), 15000, "refundhelp.desk@paytm", "R K TRADERS"),
            (d2 + timedelta(minutes=5, seconds=25), 13000, "refundhelp.desk@paytm", "R K TRADERS")]
    c2 = ("Sir I am Arjun Verma. Around 3 PM a lady called saying she is from the refund department and my earlier order refund is stuck, she needed some verification. "
          "I shared the OTP that came on my phone. Then I lost 50,000 rupees in four transactions. The money went to rahul.refund@paytm I think. Please check, I do not remember the exact time.")
    build_case(2, random.Random(22), "Arjun Verma", "+91 97200 30551", d2, inc2, 61800,
               shots=[{"idx": 0},
                      {"idx": 1, "override": {"amount": 25000}},
                      {"idx": 2, "override": {"ts": datetime(2026, 11, 16, 15, 47, 12), "payee_name": "RAHUL TRADERS"}}],
               complaint=c2,
               reference_extra={"expected_discrepancy_types": ["AMOUNT_MISMATCH", "TIMESTAMP_MISMATCH", "PAYEE_MISMATCH", "TOTAL_MISMATCH", "COUNT_MISMATCH"]})

    # ---------------- Case 3: same payee as case 1 (cross-case pattern) ----------------
    d3 = datetime(2026, 11, 18, 11, 4, 40)
    inc3 = [(d3, 14500, "kycsupport7781@ybl", "R K ENTERPRISES"), (d3 + timedelta(minutes=3, seconds=50), 10000, "kycsupport7781@ybl", "R K ENTERPRISES")]
    c3 = ("This is Neha Gupta. I got a call at 11 AM that my SIM card will be deactivated unless I verify with the KYC officer. I told them the OTP. "
          "Two transactions went out, total 24,500 rupees. The caller used the number 91234 56789. I only have one screenshot.")
    build_case(3, random.Random(33), "Neha Gupta", "+91 91230 80904", d3, inc3, 38900, shots=[{"idx": 0}], complaint=c3,
               reference_extra={"expected_discrepancy_types": []})

    # ---------------- Case 4: low-risk single unrecognised debit ----------------
    d4 = datetime(2026, 11, 19, 20, 12, 9)
    inc4 = [(d4, 1850, "gadgetzone.store@ybl", "GADGET ZONE")]
    c4 = "Hello, I am Karan Mehta. I see a debit of Rs 1,850 to Gadget Zone on 19 November at 8:12 PM that I do not recognise. I did not share any OTP with anybody."
    build_case(4, random.Random(44), "Karan Mehta", "+91 99880 10120", d4, inc4, 18400, shots=[], complaint=c4, reference_extra={"expected_discrepancy_types": []})
    print("Sample data generated in", OUT)

if __name__ == "__main__":
    main()
