"""Φύλακας τιμών: ελέγχει το data/tolls/tolls_gr.json πριν δημοσιευτεί.

Συγκρίνει με το αρχείο που κυκλοφορεί ήδη (GitHub Pages). Αν κάτι μοιάζει λάθος, τερματίζει
με σφάλμα: τίποτα δεν δημοσιεύεται και ανοίγει ειδοποίηση (issue).
"""
import datetime
import json
import sys
import urllib.request

FILE = "data/tolls/tolls_gr.json"
LIVE = "https://dashtrionx-carlauncher.github.io/dashtrion-data/tolls/tolls_gr.json"
MIN_P, MAX_P = 0.20, 25.0          # λογικά όρια τιμής για επιβατικό (€)
MAX_UP, MAX_DOWN = 0.30, 0.10      # μέγιστη αύξηση / μείωση από τη μια περίοδο στην άλλη
MAX_REMOVED = 0.10                 # το πολύ τόσοι σταθμοί μπορούν να φύγουν σε μια αλλαγή

problems = []


def bad(msg):
    problems.append(msg)


def load_live():
    try:
        with urllib.request.urlopen(LIVE, timeout=30) as r:
            return json.load(r)
    except Exception as e:  # πρώτη δημοσίευση ή προσωρινό πρόβλημα δικτύου
        print(f"Δεν διαβάστηκε το δημοσιευμένο αρχείο ({e}): έλεγχος μόνο του νέου.")
        return None


def day(s, where):
    try:
        return datetime.date.fromisoformat(s)
    except Exception:
        bad(f"{where}: μη έγκυρη ημερομηνία «{s}»")
        return None


def main():
    with open(FILE, encoding="utf-8") as f:
        new = json.load(f)
    live = load_live()

    if not isinstance(new.get("version"), int):
        bad("Λείπει ο αριθμός version")
    a = new.get("area") or {}
    stations = new.get("stations") or []
    if len(stations) < 140:
        bad(f"Πολύ λίγοι σταθμοί ({len(stations)})")
    names = [s.get("n") for s in stations]
    for n in sorted({n for n in names if names.count(n) > 1}, key=str):
        bad(f"Δύο σταθμοί με το ίδιο όνομα: {n}")  # η εφαρμογή τους μετράει με το όνομα

    for s in stations:
        name = s.get("n") or "?"
        if not s.get("n") or not s.get("op"):
            bad(f"Σταθμός χωρίς όνομα ή διαχειριστή: {name}")
        for lat, lon in s.get("pts") or []:
            if not (a.get("s", -90) <= lat <= a.get("n", 90) and a.get("w", -180) <= lon <= a.get("e", 180)):
                bad(f"{name}: θέση εκτός περιοχής ({lat},{lon})")
        if not s.get("pts"):
            bad(f"{name}: χωρίς θέση")
        if "r" in s and not (isinstance(s["r"], (int, float)) and 3 <= s["r"] <= 60):
            bad(f"{name}: παράλογη απόσταση r {s['r']}")
        prev = None
        last = None
        for pr in s.get("prices") or []:
            d = day(pr.get("from", ""), name)
            p = pr.get("p")
            if not isinstance(p, (int, float)) or not (MIN_P <= p <= MAX_P):
                bad(f"{name}: παράλογη τιμή {p}")
                continue
            if d and last and d <= last:
                bad(f"{name}: οι περίοδοι τιμών δεν είναι σε σειρά")
            if prev is not None and not (prev * (1 - MAX_DOWN) <= p <= prev * (1 + MAX_UP)):
                bad(f"{name}: απότομη αλλαγή {prev} → {p} από {pr.get('from')}")
            prev, last = p, d or last

    if live:
        old = {s["n"]: s for s in live.get("stations", []) if "n" in s}
        cur = {s.get("n"): s for s in stations}
        gone = [n for n in old if n not in cur]
        if len(gone) > max(1, int(len(old) * MAX_REMOVED)):
            bad(f"Φεύγουν πολλοί σταθμοί μαζί ({len(gone)}): {', '.join(gone[:5])}…")
        for n, s in cur.items():
            o = old.get(n)
            if not o:
                continue
            was = {x.get("from"): x.get("p") for x in o.get("prices", [])}
            for pr in s.get("prices") or []:
                w = was.get(pr.get("from"))
                p = pr.get("p")
                if isinstance(w, (int, float)) and isinstance(p, (int, float)) and w > 0 and abs(p - w) / w > MAX_UP:
                    bad(f"{n}: η τιμή από {pr.get('from')} αλλάζει απότομα {w} → {p}")
        changed = json.dumps(live.get("stations"), sort_keys=True) != json.dumps(stations, sort_keys=True)
        if changed and new.get("version", 0) <= live.get("version", 0):
            bad(f"Οι τιμές άλλαξαν αλλά το version ({new.get('version')}) δεν μεγάλωσε (δημοσιευμένο {live.get('version')})")

    if problems:
        print("Η δημοσίευση σταμάτησε:")
        for p in problems:
            print(" -", p)
        with open("check-problems.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(f"- {p}" for p in problems))
        sys.exit(1)
    print(f"Εντάξει: {len(stations)} σταθμοί, version {new.get('version')}.")


if __name__ == "__main__":
    main()
