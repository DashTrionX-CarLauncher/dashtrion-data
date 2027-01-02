"""Τα πρατήρια καυσίμων όλων των χωρών του κόσμου, από το OpenStreetMap, για τους offline χάρτες.

Πηγή: τα έτοιμα αρχεία ανά χώρα της Geofabrik (download.geofabrik.de), δωρεάν για κάθε χρήση, και
εμπορική. Δεν χρησιμοποιούμε τον δημόσιο server του Overpass, που ζητά οι εμπορικές εφαρμογές να μη
βασίζονται σε αυτόν. Τα δεδομένα είναι © OpenStreetMap contributors, με άδεια ODbL: τα αρχεία που
βγάζουμε εδώ δημοσιεύονται με την ίδια άδεια και με αναφορά της πηγής.

Ένα αρχείο ανά χώρα (όπως τη χωρίζει η Geofabrik), σε φάκελο ανά ήπειρο
(data/fuel_stations/<ήπειρος>/<χώρα>.json). Μια μεγάλη χώρα μοιράζεται σε κομμάτια (κάθε κομμάτι
μια περιοχή), ώστε μια μονάδα να κατεβάζει και να διαβάζει μόνο ό,τι πέφτει μέσα στους χάρτες της.
Το ευρετήριο (data/fuel_stations/index.json) λέει ποια κομμάτια υπάρχουν, την περιοχή και την
έκδοση του καθενός.

Κάθε εκτέλεση ανανεώνει τις χώρες που ελέγχθηκαν πριν από μία εβδομάδα και πάνω, όσες χωρούν στον
χρόνο της (--minutes), μία μία: κάθε αρχείο της Geofabrik κατεβαίνει το πολύ μία φορά την εβδομάδα.
Το ευρετήριο γράφεται μετά από κάθε χώρα. Μια χώρα με πολλές περιοχές (π.χ. οι ΗΠΑ) που δεν χωρά στον
χρόνο μιας εκτέλεσης μένει μισή στο work/ (δεν δημοσιεύεται) και συνεχίζει πρώτη στην επόμενη.

Η Ελλάδα γράφεται σε ένα αρχείο, στη διαδρομή που διαβάζουν και οι παλαιότερες εκδόσεις της εφαρμογής, με τα
ελληνικά ονόματα (name:el) όπου υπάρχουν.

Ο φύλακας, για κάθε χώρα: αν η νέα λίστα έχει απότομα πολύ λιγότερα πρατήρια (πάνω από 15%) ή καθόλου
ενώ πριν είχε, η λήψη μάλλον ήταν ελλιπής: η χώρα μένει όπως ήταν και γράφεται στο fuel-world-problems.txt.

Από το ίδιο αρχείο κάθε χώρας, αφού έχει ήδη κατέβει, διαβάζονται και οι κάμερες (cameras.py) στο work/cameras/, χωρίς
δεύτερη λήψη. Από εκεί τις παίρνει η νυχτερινή εργασία των καμερών (fetch_cameras.py). Αν κάτι πάει στραβά με αυτές,
τα πρατήρια συνεχίζουν κανονικά. Η Ελλάδα δεν είναι μαζί: έχει δική της ανάγνωση κάθε βράδυ.
"""
import argparse
import datetime
import gzip
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

import osmium

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cameras as C                                                     # noqa: E402

ROOT = "data/fuel_stations"
INDEX = f"{ROOT}/index.json"
WORK = "work"      # χώρες που έμειναν στη μέση: οι περιοχές που κατέβηκαν ήδη
C_RAW = f"{WORK}/cameras"  # οι κάμερες κάθε χώρας
GREECE = "fuel_stations/fuel_stations_gr.json"  # η διαδρομή που διαβάζουν και οι παλαιότερες εκδόσεις
GEOFABRIK = "https://download.geofabrik.de/index-v1-nogeom.json"
UA = "dashtrion-data fuel stations (+https://github.com/DashTrionX-CarLauncher/dashtrion-data)"
MAX_DROP = 0.15
PART_MAX = 15000   # πάνω από τόσα πρατήρια σε μια περιοχή, η περιοχή μοιράζεται στα τέσσερα
EVERY_DAYS = 7
SOURCE = "© OpenStreetMap contributors, ODbL (amenity=fuel), μέσω Geofabrik (download.geofabrik.de)"
LICENSE = ("Open Database License (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/ · "
           "https://www.openstreetmap.org/copyright")
# ο φάκελος κάθε ηπείρου (η Ρωσία, που η Geofabrik έχει μόνη της, στην Ευρώπη)
CONTINENT = {"africa": "africa", "asia": "asia", "australia-oceania": "oceania", "central-america": "central_america",
             "europe": "europe", "north-america": "north_america", "south-america": "south_america", "russia": "europe"}

# τα καύσιμα που δηλώνει το OpenStreetMap για το πρατήριο (fuel:*=yes), με σύντομο κωδικό
FUELS = [
    ("95", ("fuel:octane_95", "fuel:e10", "fuel:gasoline")),
    ("98", ("fuel:octane_98",)),
    ("100", ("fuel:octane_100",)),
    ("diesel", ("fuel:diesel", "fuel:euro_diesel", "fuel:GTL_diesel", "fuel:biodiesel")),
    ("lpg", ("fuel:lpg", "fuel:propane")),
    ("cng", ("fuel:cng",)),
    ("adblue", ("fuel:adblue",)),
]


def fetch(url, dest=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                if dest is None:
                    return r.read()
                with open(dest, "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
                return dest
        except Exception as e:
            last = e
            print("  αποτυχία λήψης", url, e)
            time.sleep(30 * (attempt + 1))
    raise RuntimeError(f"{url}: {last}")


def units():
    """Οι χώρες όπως τις χωρίζει η Geofabrik: id → (όνομα, κωδικοί ISO, ήπειρος, αρχεία .pbf)."""
    regions = {f["properties"]["id"]: f["properties"] for f in json.loads(fetch(GEOFABRIK))["features"]}
    kids = {}
    for p in regions.values():
        kids.setdefault(p.get("parent"), []).append(p)

    def pbf(p):
        """Το αρχείο μιας περιοχής. Κάποτε λείπει από τον κατάλογο (όπως του Yukon από τις 2026-12-31) ενώ υπάρχει κανονικά: είναι δίπλα στο .poly της."""
        return p["urls"].get("pbf") or p["urls"]["poly"].removesuffix(".poly") + "-latest.osm.pbf"

    def top(p):
        while p.get("parent"):
            p = regions[p["parent"]]
        return p["id"]
    out = {}
    for p in regions.values():
        iso = p.get("iso3166-1:alpha2")
        cont = CONTINENT.get(top(p))
        if not iso or not cont:
            continue
        # μια μεγάλη χώρα κατεβαίνει ανά περιοχή της (μικρότερα αρχεία)· όσες περιοχές είναι χώρες μόνες τους, χωριστά
        parts = [k for k in kids.get(p["id"], []) if not k.get("iso3166-1:alpha2")]
        pbfs = [pbf(k) for k in parts] or [pbf(p)]
        out[p["id"]] = (p["name"], iso, cont, pbfs)
    return out


def stations(pbf, greek=False):
    """Τα πρατήρια ενός αρχείου .pbf: σημεία, και κτίρια/περιοχές (στο κέντρο τους)."""
    fuel = osmium.filter.TagFilter(("amenity", "fuel"))
    found, ways = [], []
    for o in osmium.FileProcessor(pbf, osmium.osm.NODE | osmium.osm.WAY).with_filter(fuel):
        t = dict(o.tags)
        if o.is_node():
            if o.location.valid():
                found.append((o.location.lat, o.location.lon, t))
        else:
            ways.append(([n.ref for n in o.nodes], t))
    if ways:
        need = {r for refs, _ in ways for r in refs}
        at = {}
        for n in osmium.FileProcessor(pbf, osmium.osm.NODE).with_filter(osmium.filter.IdFilter(need)):
            if n.location.valid():
                at[n.id] = (n.location.lat, n.location.lon)
        for refs, t in ways:
            pts = [at[r] for r in dict.fromkeys(refs) if r in at]
            if pts:
                found.append((sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts), t))
    out = set()
    for lat, lon, t in found:
        if t.get("access") in ("private", "no"):
            continue  # δεξαμενές εταιρειών, αμαξοστάσια: όχι για το κοινό
        name = ((t.get("name:el") if greek else None) or t.get("name") or "").strip()
        brand = (t.get("brand") or t.get("operator") or "").strip()
        fuels = "|".join(code for code, keys in FUELS if any(t.get(k) == "yes" for k in keys))
        hours = (t.get("opening_hours") or "").strip()[:80]
        out.add((round(lat, 6), round(lon, 6), name, brand, fuels, hours))
    return out


def split(rows, s=-90.0, w=-180.0, n=90.0, e=180.0):
    """Μοιράζει τα πρατήρια σε περιοχές με το πολύ PART_MAX η καθεμιά (τετράγωνα στα τέσσερα)."""
    if len(rows) <= PART_MAX or (n - s) < 0.5:
        return [rows] if rows else []
    ml, mo = (s + n) / 2, (w + e) / 2
    out = []
    for a, b, c, d in ((s, w, ml, mo), (s, mo, ml, e), (ml, w, n, mo), (ml, mo, n, e)):
        sub = [r for r in rows if (a <= r[0] < c or (c == n and r[0] == n)) and (b <= r[1] < d or (d == e and r[1] == e))]
        out += split(sub, a, b, c, d)
    return out


def box(rows):
    la = [r[0] for r in rows]; lo = [r[1] for r in rows]
    return [min(la), min(lo), max(la), max(lo)]


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


def half(uid):
    return f"{WORK}/{uid}.json.gz"


def read_half(uid, today, pbfs):
    """Όσα κατέβηκαν ήδη για μια χώρα που έμεινε στη μέση: (από πότε, αρχεία, πρατήρια)."""
    try:
        with gzip.open(half(uid), "rt", encoding="utf-8") as f:
            o = json.load(f)
        old = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(o["since"])).days
        if old < EVERY_DAYS and set(o["done"]) <= set(pbfs):
            return o["since"], o["done"], {tuple(r) for r in o["stations"]}
    except (OSError, EOFError, ValueError, KeyError):
        pass
    return today, [], set()


def write_half(uid, since, done, rows):
    os.makedirs(WORK, exist_ok=True)
    with gzip.open(half(uid), "wt", encoding="utf-8") as f:
        json.dump({"since": since, "done": done, "stations": sorted(rows)}, f, ensure_ascii=False, separators=(",", ":"))


def drop_half(uid):
    if os.path.exists(half(uid)):
        os.remove(half(uid))


def region(url):
    """Σύντομο όνομα για το αρχείο μιας περιοχής: «europe/italy/centro»"""
    return url.removeprefix("https://download.geofabrik.de/").removesuffix("-latest.osm.pbf")


def camera_file(uid):
    return f"{C_RAW}/{uid.replace('/', '_')}.json"


def keep_cameras(uid, iso, url, pbf, today, problems, force=False):
    """Οι κάμερες ενός αρχείου στο work/cameras/<χώρα>.json, μία σε κάθε γραμμή. Χώρες όπου ο νόμος δεν επιτρέπει προειδοποίηση: τίποτα."""
    if all(c in C.QUIET for c in iso):
        return
    try:
        path, name = camera_file(uid), region(url)
        have = (read(path) or {}).get("parts", {})
        rows = sorted({(m.src, round(m.at[0], 5), round(m.at[1], 5), m.kind, None if m.dir is None else round(m.dir, 1), int(m.axis), m.limit, int(m.mph), m.rank)
                       for m in C.cameras(*C.read_pbf(pbf))}, key=lambda r: (r[0][0], int(r[0][1:]), r[1:3]))
        was = len(have.get(name, {}).get("cams", ()))
        if was >= 20 and len(rows) < was * 0.7 and not force:          # μάλλον ελλιπές αρχείο: μένουν οι προηγούμενες ως την άλλη εβδομάδα
            problems.append(f"Κάμερες, {name}: απότομη μείωση {was} → {len(rows)}")
            return
        have[name] = {"checked": today, "cams": rows}
        os.makedirs(C_RAW, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write('{"parts":{\n' + ",\n".join(f'{json.dumps(k)}:{{"checked":"{p["checked"]}","cams":[\n' + ",\n".join(json.dumps(r, separators=(",", ":")) for r in p["cams"]) + "\n]}" for k, p in sorted(have.items())) + "\n}}\n")
        print(f"    κάμερες: {len(rows)}")
    except Exception as e:
        problems.append(f"Κάμερες, {region(url)}: {type(e).__name__}: {e}")


def camera_units(all_units):
    """Ποια αρχεία πρέπει να έχουν διαβαστεί για να είναι πλήρης ο κόσμος (το κοιτάζει το fetch_cameras.py)· όσα έφυγαν από τη Geofabrik φεύγουν κι από εδώ."""
    want = {u: [region(x) for x in pbfs] for u, (_, iso, _, pbfs) in sorted(all_units.items()) if iso != ["GR"] and not all(c in C.QUIET for c in iso)}
    os.makedirs(C_RAW, exist_ok=True)
    with open(f"{C_RAW}/units.json", "w", encoding="utf-8", newline="\n") as f:
        f.write("{\n" + ",\n".join(f"{json.dumps(u)}:{json.dumps(p, separators=(',', ':'))}" for u, p in want.items()) + "\n}\n")


def update(uid, unit, entry, today, problems, tmp, fresh=(), end=float("inf")):
    """Κατεβάζει μια χώρα· True αν άλλαξε κάτι στα αρχεία της."""
    name, iso, cont, pbfs = unit
    greek = iso == ["GR"]
    since, done, new = read_half(uid, today, pbfs)
    if done:
        print(f"  συνεχίζει: {len(done)} από {len(pbfs)} περιοχές είναι έτοιμες από {since}")
    try:
        for url in pbfs:
            if url in done:
                continue
            if time.time() > end:
                print(f"  τέλος χρόνου στις {len(done)} από {len(pbfs)} περιοχές: συνεχίζει στην επόμενη εκτέλεση")
                return False
            f = fetch(url, os.path.join(tmp, "region.osm.pbf"))
            new |= stations(f, greek)
            if not greek:
                keep_cameras(uid, iso, url, f, today, problems, uid in fresh)
            os.remove(f)
            done.append(url)
            if len(done) < len(pbfs):
                write_half(uid, since, done, new)
    except Exception as e:
        entry["tried"] = today  # πάει στο τέλος της σειράς: δεν τρώει τον χρόνο των άλλων κάθε μέρα
        problems.append(f"{name}: η λήψη απέτυχε: {e}")
        return False
    drop_half(uid)
    new = sorted(new)
    prev_n = 0 if uid in fresh else entry.get("n", 0)
    if prev_n and not new:
        entry["tried"] = today
        problems.append(f"{name}: κανένα πρατήριο ενώ πριν ήταν {prev_n}")
        return False
    if prev_n and len(new) < prev_n * (1 - MAX_DROP):
        entry["tried"] = today
        problems.append(f"{name}: απότομη μείωση πρατηρίων {prev_n} → {len(new)}")
        return False
    entry["checked"] = today
    entry.pop("tried", None)
    old_paths = {p["path"] for p in entry.get("parts", [])}
    groups = [new] if greek else split(new)  # η Ελλάδα: ένα αρχείο, εκεί που το διαβάζουν και οι παλαιότερες εκδόσεις
    parts, changed = [], False
    for i, rows in enumerate(groups):
        path = GREECE if greek else f"fuel_stations/{cont}/{uid}{'' if len(groups) == 1 else f'_{i + 1}'}.json"
        rows = [list(r) for r in rows]
        old = read(f"data/{path}")
        v = (old or {}).get("version", 0)
        if not old or old.get("stations") != rows:
            v += 1
            write(f"data/{path}", {
                "version": v, "updated": today, "source": SOURCE, "license": LICENSE,
                "country": name, "iso": iso, "area": dict(zip("swne", box(rows))),
                "fields": ["lat", "lon", "name", "brand", "fuels", "hours"],
                "fuel_codes": [c for c, _ in FUELS], "stations": rows,
            })
            changed = True
        parts.append({"path": path, "v": v, "n": len(rows), "b": box(rows)})
    for path in old_paths - {p["path"] for p in parts}:  # η χώρα μοιράστηκε αλλιώς: τα παλιά κομμάτια φεύγουν
        try:
            os.remove(f"data/{path}")
        except OSError:
            pass
        changed = True
    if changed:
        entry["updated"] = today
    entry.update({"name": name, "iso": iso, "continent": cont, "n": len(new), "parts": parts})
    print(f"  {name}: {len(new)} πρατήρια σε {len(parts)} αρχεία{' · αλλαγή' if changed else ''}")
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=60, help="πόσος χρόνος για λήψεις σε αυτή την εκτέλεση")
    ap.add_argument("--only", default="", help="μόνο αυτές οι χώρες (κωδικοί ISO ή id της Geofabrik, π.χ. CY,malta)")
    ap.add_argument("--fresh", default="", help="χώρες (id της Geofabrik) που ξεκινούν από την αρχή: ο φύλακας δεν συγκρίνει με την προηγούμενη λίστα")
    args = ap.parse_args()
    fresh = {c.strip() for c in args.fresh.split(",") if c.strip()}
    today = datetime.date.today()
    index = read(INDEX) or {"version": 0, "countries": {}}
    entries = index["countries"]
    all_units = units()
    camera_units(all_units)
    only = {c.strip() for c in args.only.split(",") if c.strip()}
    if only:
        todo = [u for u, (_, iso, _, _) in all_units.items() if u in only or any(c in only for c in iso)]
    else:
        due = (today - datetime.timedelta(days=EVERY_DAYS)).isoformat()

        def last(u):
            e = entries.get(u, {})
            return max(e.get("checked", ""), e.get("tried", ""))
        # πρώτα όσες έμειναν στη μέση
        halves = {u for u in all_units if os.path.exists(half(u))}
        todo = sorted((u for u in all_units if last(u) <= due or u in halves), key=lambda u: (u not in halves, last(u), u))
    print(f"{len(all_units)} χώρες στη Geofabrik, {len(todo)} για ανανέωση")
    end = time.time() + args.minutes * 60
    problems, changed = [], False

    def save():
        index["source"] = SOURCE
        index["license"] = LICENSE
        index["countries"] = dict(sorted((u, e) for u, e in entries.items() if e))
        write(INDEX, index)
    tmp = tempfile.mkdtemp(prefix="fuel-")
    try:
        for uid in todo:
            if time.time() > end:
                break
            print(f"{uid} ({all_units[uid][2]}, {len(all_units[uid][3])} αρχεία)")
            if update(uid, all_units[uid], entries.setdefault(uid, {}), today.isoformat(), problems, tmp, fresh, end):
                if not changed:
                    index["version"] = index.get("version", 0) + 1
                    index["updated"] = today.isoformat()
                changed = True
            save()  # ό,τι κι αν γίνει στις επόμενες, αυτή η χώρα μένει
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    save()
    total = sum(e.get("n", 0) for e in entries.values())
    print(f"Ευρετήριο: {len(entries)} χώρες, {total} πρατήρια, version {index['version']}")
    if problems:
        print("\n".join(problems))
        with open("fuel-world-problems.txt", "w", encoding="utf-8") as f:
            f.write("".join(f"- {p}\n" for p in problems))


if __name__ == "__main__":
    main()
    sys.exit(0)
