"""Διαβάζει τις τιμές διοδίων (Ι.Χ.) από τις επίσημες σελίδες των διαχειριστών και ενημερώνει το
data/tolls/tolls_gr.json όταν κάτι άλλαξε.

- Νέα Αττική Οδός (naodos.gr): η τιμή που χρεώνεται σήμερα, για όλους τους σταθμούς της.
- Νέα Οδός (neaodos.gr): ο πίνακας ανά σταθμό, με την τιμή που χρεώνεται σήμερα.
- Ολυμπία Οδός (olympiaodos.gr): οι τιμοκατάλογοι «Toll Prices <έτος> GR.pdf», που ισχύουν από
  την 1η Ιανουαρίου του έτους τους (έρχονται συνήθως από τον Δεκέμβριο).
- Κεντρική Οδός, Αυτοκινητόδρομος Αιγαίου, Νέα Εγνατία Οδός, Μορέας, Εγνατία Οδός Α.Ε. (Άκτιο),
  Γέφυρα Ρίου-Αντιρρίου: ο πίνακας της σελίδας τους, με την τιμή που χρεώνεται σήμερα.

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
import unicodedata
import urllib.parse
import urllib.request

FILE = "data/tolls/tolls_gr.json"
UA = "Mozilla/5.0 (compatible; dashtrion-data price check; +https://github.com/DashTrionX-CarLauncher/dashtrion-data)"
TODAY = datetime.date.today()

NAODOS = "https://www.naodos.gr/diodia-e-pass/diodia_eisodou/"
NEAODOS = "https://www.neaodos.gr/highways/tolls/"
OLYMPIA = "https://www.olympiaodos.gr/Diodia-OLYMPIA-PASS/Times-diodion/"

KENTRIKI = "https://www.kentrikiodos.gr/highways/toll-fees/"
AEGEAN = "https://www.aegeanmotorway.gr/travel-info/diodia/times-diodiwn/"
NEODOS = "https://www.neodos.gr/stathmoi-diodion/"
MOREAS = "https://www.moreas.com.gr/leitourgia/diodia"
AKTIO = "https://egnatia.eu/gia-ton-politi/stathmoi-diodion-timokatalogoi/"
GEFYRA = "https://www.gefyra.gr/prices/Times-Diodion/"

F, S = "Μετωπικά Διόδια ", "Πλευρικά Διόδια "

# όπως τα γράφει ο τιμοκατάλογος της Ολυμπίας Οδού → όπως είναι στο αρχείο μας
OLYMPIA_NAMES = {
    "ΕΛΕΥΣΙΝΑ": F + "Ελευσίνας", "ΙΣΘΜΟΣ": F + "Ισθμού", "ΚΙΑΤΟ": F + "Κιάτου", "ΕΛΑΙΩΝΑΣ": F + "Ελαιώνα",
    "ΡΙΟ": F + "Ρίου", "ΠΑΤΡΑ": F + "Πάτρας", "ΠΥΡΓΟΣ": F + "Πύργου",
    "Νέα Πέραμος": S + "Νέας Περάμου", "Πάχη": S + "Πάχης", "Άγιοι Θεόδωροι": S + "Αγίων Θεοδώρων",
    "Ζευγολατιό": S + "Ζευγολατιού", "Κιάτο": S + "Κιάτου", "Δερβένι": S + "Δερβενίου",
    "Ακράτα": S + "Ακράτας", "Καλάβρυτα": S + "Καλαβρύτων", "Δρέπανο": S + "Δρεπάνου",
    "Κάτω Αχαΐα": S + "Κάτω Αχαΐας", "Αμαλιάδα": S + "Αμαλιάδας",
}

# όπου η σελίδα γράφει τον σταθμό αλλιώς από το αρχείο μας
ALIASES = {
    "Μετωπικά Αγίας Τριάδας": F + "Αγίας Τριάδας",
    "Πλευρικά Μπράλου (Θερμοπυλών)": S + "Μπράλου",
    "Πλευρικά Διόδια Αγ. Μαρίνας": S + "Αγίας Μαρίνας",
    "Πλευρικά Στυλίδας (Καραβόμυλου)": S + "Στυλίδας",
    "Πλευρικοί Μ. Μοναστηρίου": S + "Μεγάλου Μοναστηρίου",
    "Πλευρικός Μακρυχωρίου(Θ)": S + "Μακρυχωρίου",
    "Μετωπικά Διόδια Τύρια": F + "Τυριάς",
    "Μετωπικά Διόδια Παμβώτιδα": F + "Παμβώτιδας",
    "Μετωπικά Διόδια Μαλακάσι": F + "Μαλακασίου",
    "Μετωπικά Διόδια Ιεροπηγή": F + "Ιεροπηγής",
    "Μετωπικά Διόδια Σιάτιστα": F + "Σιάτιστας",
    "Μετωπικά Διόδια Πολύμυλος": F + "Πολυμύλου",
    "Μετωπικά Διόδια Μάλγαρα": F + "Μαλγάρων",
    "Μετωπικά Διόδια Εύζωνοι": F + "Ευζώνων",
    "Μετωπικά Διόδια Ίασμος": F + "Ιάσμου",
    "Πλευρικά Διόδια Ανατ. Σιάτιστας": S + "Ανατολικής Σιάτιστας",
    "Πλευρικά Διόδια Λαγκαδά (Κλάδος 1, Κλάδος 2, Κλάδος 3)": S + "Λαγκαδά",
    "Πλευρικά Διόδια Γαληψού / Ορφανού": S + "Γαληψού",
    "Πλευρικά Διόδια Αγ. Ανδρέα": S + "Αγίου Ανδρέα",
    "Πλευρικά Διόδια Βαφέϊκα": S + "Βαφέικων",
    "Πλευρικά Διόδια Μεστής": S + "Μέστης",
    "Πλευρικά Διόδια ΒΙΠΕ Κομοτηνής/Φύλακα": S + "ΒΙ.ΠΕ. Κομοτηνής",
    "ΑΚΤΙΟΥ": F + "Ακτίου",
}

OURS = {}  # διαχειριστής → οι σταθμοί του στο αρχείο μας
problems = []
changes = []

SITES = (("naodos.gr", "naodos"), ("neaodos.gr", "neaodos"), ("olympiaodos.gr", "olympia"),
         ("kentrikiodos.gr", "kentriki"), ("aegeanmotorway.gr", "aegean"), ("neodos.gr", "neodos"),
         ("moreas.com.gr", "moreas"), ("gefyra.gr", "gefyra"), ("egnatia.eu", "aktio"))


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


def cell(x):
    x = unicodedata.normalize("NFC", html.unescape(re.sub(r"(?s)<[^>]+>", " ", x)))
    return re.sub(r"\s+", " ", x).strip()


def table(url, op, plain=None):
    """Οι γραμμές «σταθμός, Κατ. 1, Κατ. 2 (επιβατικά), Κατ. 3, Κατ. 4» των πινάκων μιας σελίδας.
    [plain]: τι είναι ο σταθμός όταν η σελίδα γράφει σκέτο το όνομά του."""
    raw = get(url).decode("utf-8", "replace")
    return stations_of([[cell(x) for x in re.findall(r"(?is)<t[dh].*?</t[dh]>", row)]
                        for row in re.findall(r"(?is)<tr.*?</tr>", raw)], op, plain)


def stations_of(rows, op, plain=None):
    out = {}
    for c in rows:
        if len(c) < 5:
            continue
        p = [re.fullmatch(r"(\d+(?:[.,]\d{1,2})?) ?€?", x) for x in c[1:5]]
        if not c[0] or not all(p):
            continue
        k = [num(m.group(1)) for m in p]
        if not k[0] < k[1] < k[2] < k[3]:  # μοτοσικλέτα < επιβατικό < φορτηγό: αλλιώς άλλαξαν οι στήλες
            raise ValueError(f"οι στήλες τιμών δεν είναι οι αναμενόμενες: {c[:5]}")
        name = ALIASES.get(c[0])
        if not name:
            name = re.sub(r"^Μετωπικ(?:ός|οί|ά)(?: Διόδια)? ", F, c[0])
            name = re.sub(r"^Πλευρικ(?:ός|οί|ά)(?: Διόδια)? ", S, name)
            if plain and not name.startswith((F, S)):
                name = plain + name
        if out.get(name, k[1]) != k[1]:
            raise ValueError(f"δύο τιμές για «{name}»")
        out[name] = k[1]
    return known(op, out)


def known(op, found):
    """Η σελίδα πρέπει να έχει όλους τους σταθμούς μας αυτού του διαχειριστή, και κανέναν άγνωστο."""
    missing = [n for n in OURS[op] if n not in found]
    extra = [n for n in found if n not in OURS[op]]
    if missing or extra:
        text = f"λείπουν από τη σελίδα: {missing}, άγνωστοι: {extra}"
        if len(missing) > len(OURS[op]) // 2:
            raise ValueError("ο πίνακας τιμών δεν διαβάστηκε, " + text)
        problems.append(f"{op}: {text}")
    return [("n", n, None, p) for n, p in found.items()]


def neaodos():
    raw = get(NEAODOS)
    t = unicodedata.normalize("NFC", page_text(raw))
    rows = re.findall(r"((?:Μετωπικά|Πλευρικά) Διόδια [^\d€]+?)\s+(\d+(?:,\d+)?) ?€\s+(\d+(?:,\d+)?) ?€", t)
    if len(rows) < 5:
        raise ValueError(f"ο πίνακας τιμών δεν διαβάστηκε ({len(rows)} γραμμές, σελίδα {len(raw)} bytes: «{t[:160]}»)")
    # η δεύτερη στήλη: «Ελαφριά Οχήματα» (επιβατικά)
    return known("Νέα Οδός", {name.strip(): num(car) for name, _, car in rows})


def kentriki():
    # η σελίδα δεν έχει πίνακα HTML: «όνομα τιμή € τιμή € τιμή € τιμή €» στη σειρά
    t = unicodedata.normalize("NFC", page_text(get(KENTRIKI)))
    price = r"\s+(\d+(?:,\d+)?) ?€"
    return stations_of(re.findall(r"((?:Μετωπικά|Πλευρικά) [^\d€]+?)" + price * 4, t), "Κεντρική Οδός")


def aegean():
    return table(AEGEAN, "Αυτοκινητόδρομος Αιγαίου")


def neodos():
    return table(NEODOS, "Νέα Εγνατία Οδός")


def moreas():
    return table(MOREAS, "Μορέας", plain=F)


def aktio():
    return table(AKTIO, "Εγνατία Οδός Α.Ε.")


def gefyra():
    t = page_text(get(GEFYRA))
    # το επιβατικό χωρίς ειδική κάρτα: «… ύψος κάτω των 2 μέτρων) που μπορεί να έχουν ρυμουλκούμενο … € 15,90»
    m = re.search(r"Επιβατικά Ι\.Χ\. \(είναι όλα τα οχήματα με 4 τροχούς[^€]{0,250}€ ?(\d+,\d{2})", t)
    if not m:
        raise ValueError("δεν βρέθηκε η τιμή για «Επιβατικά Ι.Χ.»")
    return [("n", F + "Γέφυρας Ρίου-Αντιρρίου", None, num(m.group(1)))]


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
            raise ValueError(f"ο τιμοκατάλογος {year}: βρέθηκαν {got} από {len(OLYMPIA_NAMES)} σταθμούς")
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
    for st in stations:
        OURS.setdefault(st["op"], []).append(st["n"])
    for name, fn in SITES:
        fn = globals()[fn]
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
        data["official"] = f"Επίσημες σελίδες διαχειριστών, έλεγχος {TODAY.isoformat()}: " + ", ".join(n for n, _ in SITES)
        with open(FILE, "w", encoding="utf-8") as f:
            # κάθε θέση σε μία γραμμή
            f.write(re.sub(r"\[\s+(-?[\d.]+),\s+(-?[\d.]+)\s+\]", r"[\1, \2]",
                           json.dumps(data, ensure_ascii=False, indent=2)) + "\n")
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
