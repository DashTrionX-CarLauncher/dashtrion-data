"""Διαβάζει τις τιμές διοδίων (Ι.Χ.) από τις επίσημες σελίδες των διαχειριστών και ενημερώνει το
data/tolls/tolls_gr.json όταν κάτι άλλαξε.

- Νέα Αττική Οδός (naodos.gr): η τιμή που χρεώνεται σήμερα, για όλους τους σταθμούς της.
- Νέα Οδός (neaodos.gr): ο πίνακας ανά σταθμό, με την τιμή που χρεώνεται σήμερα.
- Ολυμπία Οδός (olympiaodos.gr): οι τιμοκατάλογοι «Toll Prices <έτος> GR.pdf», που ισχύουν από
  την 1η Ιανουαρίου του έτους τους (έρχονται συνήθως από τον Δεκέμβριο).

Η τιμή του ίδιου του διαχειριστή υπερισχύει πάντα από τις τιμές του Τύπου. Όταν μια σελίδα δεν
διαβάζεται (άλλαξε μορφή), γράφεται στο fetch-problems.txt και οι υπόλοιπες συνεχίζουν κανονικά.
"""
import datetime
import gzip
import html
import io
import json
import re
import time
import urllib.parse
import urllib.request

FILE = "data/tolls/tolls_gr.json"
UA = "Mozilla/5.0 (compatible; dashtrion-data price check; +https://github.com/DashTrionX-CarLauncher/dashtrion-data)"
TODAY = datetime.date.today()

NAODOS = "https://www.naodos.gr/diodia-e-pass/diodia_eisodou/"
NEAODOS = "https://www.neaodos.gr/highways/tolls/"
OLYMPIA = "https://www.olympiaodos.gr/Diodia-OLYMPIA-PASS/Times-diodion/"

# όπως τα γράφει ο τιμοκατάλογος της Ολυμπίας Οδού → όπως είναι στο αρχείο μας
OLYMPIA_NAMES = {
    "ΕΛΕΥΣΙΝΑ": "Μετωπικά Διόδια Ελευσίνας",
    "Νέα Πέραμος": "Πλευρικά Διόδια Νέας Περάμου",
    "Πάχη": "Πλευρικά Διόδια Πάχης",
    "Άγιοι Θεόδωροι": "Πλευρικά Διόδια Αγίων Θεοδώρων",
    "ΙΣΘΜΟΣ": "Μετωπικά Διόδια Ισθμού",
}

problems = []
changes = []


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
        # some servers send it compressed whatever was asked
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip" or body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        return body


def page_text(raw):
    s = raw.decode("utf-8", "replace")
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s))


def num(s):
    return round(float(s.replace(",", ".")), 2)


def day(s):
    return datetime.date.fromisoformat(s)


def naodos():
    t = page_text(get(NAODOS))
    m = re.search(r"Επιβατικά \(Ι\.Χ\.\).{0,400}?(\d+[.,]\d{2})\s*€", t)
    if not m:
        raise ValueError("δεν βρέθηκε η τιμή «Επιβατικά (Ι.Χ.)»")
    return [("op", "Νέα Αττική Οδός", None, num(m.group(1)))]


def neaodos():
    raw = get(NEAODOS)
    t = page_text(raw)
    rows = re.findall(r"((?:Μετωπικά|Πλευρικά) Διόδια [^\d€]+?)\s+(\d+(?:,\d+)?) €\s+(\d+(?:,\d+)?) €", t)
    if len(rows) < 5:
        raise ValueError(f"ο πίνακας τιμών δεν διαβάστηκε ({len(rows)} γραμμές, σελίδα {len(raw)} bytes: «{t[:160]}»)")
    # η δεύτερη στήλη: «Ελαφριά Οχήματα» (επιβατικά)
    return [("n", name.strip(), None, num(car)) for name, _, car in rows]


def olympia():
    import pypdf  # μόνο εδώ χρειάζεται

    raw = get(OLYMPIA).decode("utf-8", "replace")
    links = sorted(set(re.findall(r'href="([^"]*?Toll[^"]*?(20\d\d)[^"]*?GR\.pdf)"', raw, re.I)))
    if not links:
        raise ValueError("δεν βρέθηκε τιμοκατάλογος (Toll Prices <έτος> GR.pdf)")
    out = []
    for href, year in links:
        if int(year) < TODAY.year:
            continue
        url = urllib.parse.quote(urllib.parse.urljoin(OLYMPIA, html.unescape(href)), safe=":/%?=&")
        reader = pypdf.PdfReader(io.BytesIO(get(url)))
        t = "\n".join((p.extract_text() or "") for p in reader.pages)
        if year not in t:
            raise ValueError(f"ο τιμοκατάλογος {year} δεν αναφέρει το έτος του")
        rows = re.findall(r"^\s*(\S[^\d\n]*?)\s+(\d+,\d{2})\s+(\d+,\d{2})\s+(\d+,\d{2})\s+(\d+,\d{2})\s*$", t, re.M)
        got = 0
        for name, _k1, k2, _k3, _k4 in rows:
            ours = OLYMPIA_NAMES.get(re.sub(r"\s+", " ", name).strip())
            if ours:
                out.append(("n", ours, f"{year}-01-01", num(k2)))  # Κατ. 2: επιβατικά
                got += 1
        if got < len(OLYMPIA_NAMES):
            raise ValueError(f"ο τιμοκατάλογος {year}: βρέθηκαν {got} από {len(OLYMPIA_NAMES)} σταθμούς της Αττικής")
    return out


def effective(prices, d):
    best = None
    for pr in sorted(prices, key=lambda x: x["from"]):
        if day(pr["from"]) <= d:
            best = pr
    return best


def apply(st, frm, p, src):
    prices = st.setdefault("prices", [])
    if frm:
        # τιμοκατάλογος για ένα έτος: η περίοδός του, νέα ή διορθωμένη
        for pr in prices:
            if pr["from"] == frm:
                if abs(pr["p"] - p) < 0.005:
                    return
                changes.append(f"{st['n']}: από {frm} {pr['p']} → {p} ({src})")
                pr["p"] = p
                return
        prices.append({"from": frm, "p": p})
        changes.append(f"{st['n']}: από {frm} {p} ({src}, νέα περίοδος)")
    else:
        # η τιμή που χρεώνεται σήμερα
        cur = effective(prices, TODAY)
        if cur and abs(cur["p"] - p) < 0.005:
            return
        if cur and (TODAY - day(cur["from"])).days <= 45:
            # η νέα χρονιά μόλις άρχισε: ο αριθμός του διαχειριστή διορθώνει αυτόν του Τύπου
            changes.append(f"{st['n']}: από {cur['from']} {cur['p']} → {p} ({src})")
            cur["p"] = p
        else:
            prices.append({"from": TODAY.isoformat(), "p": p})
            changes.append(f"{st['n']}: από {TODAY.isoformat()} {p} ({src})")
    prices.sort(key=lambda x: x["from"])


def main():
    with open(FILE, encoding="utf-8") as f:
        data = json.load(f)
    stations = data["stations"]
    for name, fn in (("naodos.gr", naodos), ("neaodos.gr", neaodos), ("olympiaodos.gr", olympia)):
        found = None
        # a page that fails once (busy server, a passing error page) is tried again before it is reported
        for attempt in range(3):
            try:
                found = fn()
                break
            except Exception as e:
                err = e
                if attempt < 2:
                    time.sleep(30)
        if found is None:
            problems.append(f"{name}: {err}")
            continue
        for kind, key, frm, p in found:
            for st in stations:
                if (kind == "op" and st.get("op") == key) or (kind == "n" and st.get("n") == key):
                    apply(st, frm, p, name)
        print(f"{name}: διαβάστηκαν {len(found)} τιμές")

    if changes:
        data["version"] = int(data.get("version", 0)) + 1
        data["updated"] = TODAY.isoformat()
        data["official"] = f"Επίσημες σελίδες διαχειριστών, έλεγχος {TODAY.isoformat()}: naodos.gr, neaodos.gr, olympiaodos.gr"
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("Αλλαγές:")
        for c in changes:
            print(" -", c)
    else:
        print("Καμία αλλαγή τιμών.")
    if problems:
        with open("fetch-problems.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(f"- {p}" for p in problems))
        print("Προβλήματα ανάγνωσης:")
        for p in problems:
            print(" -", p)


if __name__ == "__main__":
    main()
