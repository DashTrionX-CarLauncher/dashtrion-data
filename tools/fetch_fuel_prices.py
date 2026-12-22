"""Μέσες τιμές καυσίμων ανά νομό, από το επίσημο ημερήσιο δελτίο του Παρατηρητηρίου Τιμών
(fuelprices.gr, Υπουργείο Ανάπτυξης): γράφει το data/fuel_prices/fuel_prices_gr.json.

Το δελτίο κάθε ημέρας βγαίνει μία-δυο μέρες αργότερα: διαβάζεται το νεότερο που υπάρχει.
Φύλακας: αν το δελτίο δεν διαβάζεται, έχει λίγους νομούς ή παράλογες τιμές, ή η τιμή ενός
νομού αλλάζει απότομα, το αρχείο ΔΕΝ αλλάζει και γράφεται το fuel-prices-problems.txt.
"""
import datetime
import io
import json
import os
import re
import sys
import time
import urllib.request

import pypdf

OUT = "data/fuel_prices/fuel_prices_gr.json"
PROBLEMS = "fuel-prices-problems.txt"
URL = "https://www.fuelprices.gr/files/deltia/IMERISIO_DELTIO_ANA_NOMO_{:%d_%m_%Y}.pdf"
FUELS = ["95", "100", "diesel", "lpg"]        # οι στήλες του δελτίου (η 5η, θέρμανση, μένει έξω)
MIN_P, MAX_P = 0.50, 4.00                      # λογικά όρια (€/λτ)
MAX_JUMP = 0.25                                 # η μέγιστη αλλαγή μιας τιμής από δελτίο σε δελτίο
MIN_NOMOI = 40                                  # το δελτίο έχει 52 νομούς

# τα ονόματα των νομών όπως γράφονται (το δελτίο τα έχει κεφαλαία, χωρίς τόνους)
NAMES = {
    "ΑΙΤΩΛΙΑΣ ΚΑΙ ΑΚΑΡΝΑΝΙΑΣ": "Αιτωλίας και Ακαρνανίας", "ΑΡΓΟΛΙΔΟΣ": "Αργολίδος", "ΑΡΚΑΔΙΑΣ": "Αρκαδίας",
    "ΑΡΤΗΣ": "Άρτης", "ΑΤΤΙΚΗΣ": "Αττικής", "ΑΧΑΪΑΣ": "Αχαΐας", "ΒΟΙΩΤΙΑΣ": "Βοιωτίας", "ΓΡΕΒΕΝΩΝ": "Γρεβενών",
    "ΔΡΑΜΑΣ": "Δράμας", "ΔΩΔΕΚΑΝΗΣΟΥ": "Δωδεκανήσου", "ΕΒΡΟΥ": "Έβρου", "ΕΥΒΟΙΑΣ": "Ευβοίας",
    "ΕΥΡΥΤΑΝΙΑΣ": "Ευρυτανίας", "ΖΑΚΥΝΘΟΥ": "Ζακύνθου", "ΗΛΕΙΑΣ": "Ηλείας", "ΗΜΑΘΙΑΣ": "Ημαθίας",
    "ΗΡΑΚΛΕΙΟΥ": "Ηρακλείου", "ΘΕΣΠΡΩΤΙΑΣ": "Θεσπρωτίας", "ΘΕΣΣΑΛΟΝΙΚΗΣ": "Θεσσαλονίκης", "ΙΩΑΝΝΙΝΩΝ": "Ιωαννίνων",
    "ΚΑΒΑΛΑΣ": "Καβάλας", "ΚΑΡΔΙΤΣΗΣ": "Καρδίτσης", "ΚΑΣΤΟΡΙΑΣ": "Καστοριάς", "ΚΕΡΚΥΡΑΣ": "Κερκύρας",
    "ΚΕΦΑΛΛΗΝΙΑΣ": "Κεφαλληνίας", "ΚΙΛΚΙΣ": "Κιλκίς", "ΚΟΖΑΝΗΣ": "Κοζάνης", "ΚΟΡΙΝΘΙΑΣ": "Κορινθίας",
    "ΚΥΚΛΑΔΩΝ": "Κυκλάδων", "ΛΑΚΩΝΙΑΣ": "Λακωνίας", "ΛΑΡΙΣΗΣ": "Λαρίσης", "ΛΑΣΙΘΙΟΥ": "Λασιθίου",
    "ΛΕΣΒΟΥ": "Λέσβου", "ΛΕΥΚΑΔΟΣ": "Λευκάδος", "ΜΑΓΝΗΣΙΑΣ": "Μαγνησίας", "ΜΕΣΣΗΝΙΑΣ": "Μεσσηνίας",
    "ΞΑΝΘΗΣ": "Ξάνθης", "ΠΕΛΛΗΣ": "Πέλλης", "ΠΙΕΡΙΑΣ": "Πιερίας", "ΠΡΕΒΕΖΗΣ": "Πρεβέζης", "ΡΕΘΥΜΝΗΣ": "Ρεθύμνης",
    "ΡΟΔΟΠΗΣ": "Ροδόπης", "ΣΑΜΟΥ": "Σάμου", "ΣΕΡΡΩΝ": "Σερρών", "ΤΡΙΚΑΛΩΝ": "Τρικάλων", "ΦΘΙΩΤΙΔΟΣ": "Φθιώτιδος",
    "ΦΛΩΡΙΝΗΣ": "Φλωρίνης", "ΦΩΚΙΔΟΣ": "Φωκίδος", "ΧΑΛΚΙΔΙΚΗΣ": "Χαλκιδικής", "ΧΑΝΙΩΝ": "Χανίων", "ΧΙΟΥ": "Χίου",
}

NUM = r"(\d,\d{3}|-)"
ROW = re.compile(r"^ΝΟΜΟΣ\s+(.+?)\s+" + r"\s+".join([NUM] * 5) + r"\s*$")


def fail(msg):
    print(msg)
    with open(PROBLEMS, "a", encoding="utf-8") as f:
        f.write(msg + "\n")
    sys.exit(0)


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "dashtrion-data/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def latest():
    """Το νεότερο δελτίο των τελευταίων 10 ημερών: (ημέρα, κείμενο)."""
    today = datetime.date.today()
    for back in range(0, 11):
        d = today - datetime.timedelta(days=back)
        for attempt in range(3):
            try:
                body = get(URL.format(d))
                break
            except Exception as e:
                body = None
                if "404" in str(e):
                    break
                time.sleep(20)
        if not body or not body.startswith(b"%PDF"):
            continue
        text = "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(body)).pages)
        return d, text
    return None, None


def parse(text):
    rows = {}
    for line in text.splitlines():
        m = ROW.match(line.strip())
        if not m:
            continue
        name = re.sub(r"\s+", " ", m.group(1)).strip()
        prices = {}
        for code, v in zip(FUELS, m.groups()[1:5]):
            if v != "-":
                prices[code] = float(v.replace(",", "."))
        rows[name] = prices
    return rows


def main():
    day, text = latest()
    if day is None:
        fail("Δεν βρέθηκε δελτίο τιμών τις τελευταίες 10 ημέρες (fuelprices.gr).")
    rows = parse(text)
    if len(rows) < MIN_NOMOI:
        fail(f"Το δελτίο της {day} διαβάστηκε με μόνο {len(rows)} νομούς.")
    for n, p in rows.items():
        for code, v in p.items():
            if not (MIN_P <= v <= MAX_P):
                fail(f"Παράλογη τιμή στο δελτίο της {day}: {n} {code} = {v}")

    old = None
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    if old and old.get("date") == day.isoformat():
        print(f"Καμία αλλαγή (δελτίο {day})")
        return
    if old:
        before = {r["n"]: r["p"] for r in old.get("nomoi", [])}
        for n, p in rows.items():
            for code, v in p.items():
                w = before.get(n, {}).get(code)
                if w and abs(v - w) / w > MAX_JUMP:
                    fail(f"Απότομη αλλαγή ({day}): {n} {code} {w} → {v}")

    doc = {
        "version": (old or {}).get("version", 0) + 1,
        "updated": datetime.date.today().isoformat(),
        "date": day.isoformat(),
        "source": "Παρατηρητήριο Τιμών Υγρών Καυσίμων, Υπουργείο Ανάπτυξης (fuelprices.gr): ημερήσιο δελτίο μέσων τιμών ανά νομό",
        "notice_el": "Μέση τιμή του νομού, από το επίσημο ημερήσιο δελτίο: η τιμή στο πρατήριο μπορεί να διαφέρει.",
        "notice_en": "The prefecture's average, from the official daily bulletin: the price at the station may differ.",
        "fuels": FUELS,
        "nomoi": [{"n": n, "s": NAMES.get(n, n.title()), "p": p} for n, p in sorted(rows.items())],
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(f"{len(rows)} νομοί, δελτίο {day}, version {doc['version']}")


if __name__ == "__main__":
    main()
