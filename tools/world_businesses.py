"""Επιχειρήσεις όλου του κόσμου για το «Πού πάμε;», από το Overture Maps (overturemaps.org), θέμα «places».

Άδεια CDLA-Permissive-2.0 (https://cdla.dev/permissive-2-0/): ελεύθερη χρήση, και εμπορική. Οι εγγραφές
που προέρχονται από τη Foursquare (Apache 2.0, με δική της σημείωση) μένουν έξω. Επίσης όσες έκλεισαν και
όσες η ίδια η Overture θεωρεί λιγότερο από 40% βέβαιες.

  python tools/world_businesses.py --minutes 240 --only CY,BG

Τα αρχεία (.biz) ανεβαίνουν στα Releases του αποθετηρίου· το data/business/index.json λέει ποιο αρχείο
καλύπτει ποια περιοχή και το SHA-256 του. Το index υπογράφεται στη δημοσίευση, άρα και τα αρχεία ελέγχονται.
Κάθε εκτέλεση συνεχίζει με τις χώρες που δεν έχουν ακόμη τη νεότερη έκδοση της Overture.

Αρχείο .biz: gzip, UTF-8. Πρώτη γραμμή «biz1 <όνομα> <έκδοση>», μετά ανά γραμμή lat, lon (x 100000), είδος, όνομα.
Το είδος είναι η θέση στο OfflineSearch.CATS της εφαρμογής (-1: κανένα).
"""
import argparse, collections, datetime, gzip, hashlib, json, math, multiprocessing, os, re, subprocess, time, urllib.request

INDEX = "data/business/index.json"
PROBLEMS = "business-problems.txt"
BUCKET = "https://overturemaps-us-west-2.s3.amazonaws.com/"
MAX_PART = 250_000         # επιχειρήσεις ανά αρχείο, το πολύ
WIDE, WIDE_MIN = 12, 5000  # πιο φαρδύ από 12 μοίρες: χωρίζεται, αν έχει πάνω από τόσες
MAX_ASSETS = 900           # αρχεία ανά release (το όριο του GitHub είναι 1000)
MAX_DROP = 0.40            # χώρα που έχασε πάνω από τόσες σε σχέση με πριν: κρατάμε την παλιά λίστα
G = 20                     # κελιά ανά μοίρα για το μοίρασμα
FIRST = ("CY BG GR AL MK RS ME XK BA HR SI RO HU AT DE CH IT FR ES PT GB IE NL BE LU DK SE NO FI IS EE LV LT PL CZ SK "
         "UA MD TR MT AD MC SM LI VA").split()

CAT = {c: i for i, cs in enumerate([
    ["pharmacy_and_drug_store", "pharmacy"], ["gas_station"], ["hospital"], ["parking"], ["cafe", "coffee_shop"],
    ["restaurant"], ["supermarket", "warehouse_club_store"], ["bank_or_credit_union"], ["atm"], ["police_station"],
    ["bakery"], ["hotel", "resort", "lodging", "private_lodging", "bed_and_breakfast"], ["fast_food_restaurant", "diner", "sandwich_shop"],
    ["elementary_school", "high_school", "middle_school", "preschool"],
    ["hair_salon", "barber"], ["beauty_salon", "nail_salon", "skin_care_and_makeup", "tanning_salon", "laser_hair_removal"],
    ["automotive_repair", "auto_body_shop", "truck_repair", "auto_glass_service", "motorcycle_repair"], ["tire_dealer_and_repair"],
    ["car_wash", "auto_detailing"],
    ["clothing_store", "womens_clothing_store", "mens_clothing_store", "childrens_clothing_store", "lingerie_store", "fashion_accessories_store"],
    ["jewelry_store"], ["shoe_store"], ["eyewear_store", "vision_or_eye_care_clinic"], ["butcher_shop"], ["grocery_store", "convenience_store"],
    ["furniture_store", "home_goods_store"], ["hardware_store", "home_improvement_store", "building_supply_store"],
    ["electronics_store", "mobile_phone_store", "computer_store"], ["florist", "flowers_and_gifts_store"], ["dental_clinic"],
    ["health_care", "specialized_health_care", "outpatient_care_facility", "surgery", "diagnostics_imaging_or_lab_service"],
    ["bar", "dance_club"], ["gym", "fitness_studio", "sport_or_fitness_facility"], ["veterinarian"], ["laundry_service"],
    ["christian_place_of_worship"], ["auto_dealer", "vehicle_dealer"], ["vehicle_parts_store"], ["museum"],
]) for c in cs}

CTRL = re.compile(r"[\x00-\x1f\u200b-\u200f\u2028-\u202e\ufeff]+")
SPACE = re.compile(r"\s+")
LETTER = re.compile(r"[^\W\d_]")


def latest():
    with urllib.request.urlopen(BUCKET + "?list-type=2&prefix=release/&delimiter=/", timeout=60) as r:
        found = re.findall(r"release/(\d{4}-\d\d-\d\d\.\d+)/", r.read().decode())
    return max(found, key=lambda v: (v[:10], int(v[11:])))


def con(threads, mem):
    import duckdb
    db = duckdb.connect()
    db.execute(f"set threads={threads}; set memory_limit='{mem}'; set preserve_insertion_order=false")
    return db


def scan(release, only, cache):
    """Όλη η πηγή μία φορά, στον δίσκο, σε φάκελο ανά χώρα."""
    db = con(8, "8GB")
    db.execute("install httpfs; load httpfs; set s3_region='us-west-2'")
    some = "and addresses[1].country in (" + ",".join(f"'{c}'" for c in only) + ")" if only else ""
    db.execute(f"""
        copy (select names.primary nm, taxonomy.primary tax, basic_category cat, bbox.ymin::double la, bbox.xmin::double lo,
                addresses[1].country cc
            from read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*')
            where confidence >= 0.4 and coalesce(operating_status, 'open') <> 'permanently_closed'
              and regexp_full_match(addresses[1].country, '[A-Z]{{2}}') and names.primary is not null {some}
              and not coalesce(list_contains(list_transform(sources, lambda x: x.dataset), 'Foursquare'), false))
        to '{cache}' (format parquet, partition_by (cc), overwrite_or_ignore)""")


def split(cells):
    """Τα κελιά (y, x) -> πλήθος μιας χώρας, σε ορθογώνια με όσες επιχειρήσεις χωρούν σε ένα αρχείο."""
    # ένα λάθος σημείο μακριά από τη χώρα θα άπλωνε την περιοχή του αρχείου: τα πολύ μοναχικά μένουν έξω
    deg = collections.Counter()
    for (y, x), n in cells.items():
        deg[y // G, x // G] += n
    least = min(30, max(3, sum(cells.values()) * 0.0005)) if sum(cells.values()) > 300 else 1
    near = {k: sum(deg.get((k[0] + i, k[1] + j), 0) for i in (-1, 0, 1) for j in (-1, 0, 1)) for k in deg}
    cells = {k: n for k, n in cells.items() if near[k[0] // G, k[1] // G] >= least}
    out, todo = [], [cells]
    while todo:
        c = todo.pop()
        if not c:
            continue
        n = sum(c.values())
        ys = [k[0] for k in c]; xs = [k[1] for k in c]
        y0, y1, x0, x1 = min(ys), max(ys), min(xs), max(xs)
        h, w = y1 - y0 + 1, x1 - x0 + 1
        if len(c) == 1 or (n <= MAX_PART and (max(h, w) <= WIDE * G or n <= WIDE_MIN)):
            out.append((y0, x0, y1, x1))
            continue
        # στη μέση των επιχειρήσεων, κατά τη μεγαλύτερη πλευρά: ισομεγέθη αρχεία
        ax = 0 if h > w * math.cos(math.radians((y0 + y1) / 2 / G)) else 1
        if (h if ax == 0 else w) == 1:
            ax = 1 - ax
        lines = collections.Counter()
        for k, m in c.items():
            lines[k[ax]] += m
        cut, got = None, 0
        keys = sorted(lines)
        if n <= MAX_PART:                       # μόνο φαρδύ: στο μεγαλύτερο κενό
            # (νησιά μακριά, π.χ. Αζόρες)· αλλιώς στη μέση του πλάτους, όχι λεπτές φέτες από την άκρη
            cut = max(range(1, len(keys)), key=lambda i: keys[i] - keys[i - 1])
            if keys[cut] - keys[cut - 1] < 3 * G:
                mid = (keys[0] + keys[-1]) / 2
                cut = min(range(1, len(keys)), key=lambda i: abs(keys[i] - mid))
        else:
            for i, k in enumerate(keys):
                got += lines[k]
                if got >= n / 2:
                    cut = min(max(i if got - n / 2 > lines[k] / 2 else i + 1, 1), len(keys) - 1)
                    break
        at = keys[cut]
        todo.append({k: m for k, m in c.items() if k[ax] < at})
        todo.append({k: m for k, m in c.items() if k[ax] >= at})
    return sorted(out, key=lambda r: (-r[2], r[1]))


def make(job):
    cache, cc, name, release, (y0, x0, y1, x1), out = job
    db = con(1, "2GB")
    cur = db.execute(f"""select nm, tax, cat, la, lo from read_parquet('{cache}/cc={cc}/*')
        where floor(la*{G}) between {y0} and {y1} and floor(lo*{G}) between {x0} and {x1}""")
    seen, res = set(), []
    while rows := cur.fetchmany(50_000):
        for nm, tax, cat, la, lo in rows:
            nm = SPACE.sub(" ", CTRL.sub(" ", nm)).strip()
            if len(nm) > 70:
                nm = nm[:70].rsplit(" ", 1)[0]
            if len(LETTER.findall(nm)) < 2:
                continue
            key = hash((nm.lower(), round(la, 3), round(lo, 3)))
            if key in seen:
                continue
            seen.add(key)
            res.append((round(la * 1e5), round(lo * 1e5), CAT.get(tax, CAT.get(cat, -1)), nm))
    db.close()
    if not res:
        return None
    # οι κοντινές κοντά μέσα στο αρχείο: συμπιέζεται καλύτερα
    res.sort(key=lambda r: (-(r[0] // 5000), r[1] // 5000, r[3], r[0], r[1], r[2]))
    path = f"{out}/{name}.biz"
    with open(path, "wb") as raw, gzip.GzipFile("", "wb", 9, raw, mtime=0) as f:
        f.write(f"biz1 {name} {release}\n".encode())
        for i in range(0, len(res), 5000):
            f.write("".join("%d\t%d\t%d\t%s\n" % r for r in res[i:i + 5000]).encode("utf-8", "replace"))
    body = open(path, "rb").read()
    las = [r[0] for r in res]; los = [r[1] for r in res]
    return {"f": f"{name}.biz", "n": len(res), "z": len(body), "h": hashlib.sha256(body).hexdigest(),
            "b": [min(las) / 1e5, min(los) / 1e5, max(las) / 1e5, max(los) / 1e5]}


def gh(*a, tries=5):
    for i in range(tries):
        r = subprocess.run(["gh", *a], capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout
        print("gh", a[0], a[1], r.stderr.strip()[:300], flush=True)
        time.sleep(30 * (i + 1) ** 2)
    raise RuntimeError(f"gh {a[0]} {a[1]}: {r.stderr.strip()[:200]}")


def releases():
    return [t for t in gh("release", "list", "--limit", "200", "--json", "tagName", "--jq", ".[].tagName").split()
            if t.startswith("business-")]


def assets(tag):
    return int(gh("release", "view", tag, "--json", "assets", "--jq", ".assets|length"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=240)
    ap.add_argument("--only", default="")
    ap.add_argument("--uploads", type=int, default=450, help="αρχεία ανά εκτέλεση, το πολύ (όρια του GitHub)")
    ap.add_argument("--local", default="", help="δοκιμή: τα αρχεία μένουν σε αυτόν τον φάκελο, τίποτα δεν ανεβαίνει")
    a = ap.parse_args()
    end = time.time() + a.minutes * 60
    only = [c for c in a.only.upper().replace(" ", "").split(",") if c]
    if any(not re.fullmatch("[A-Z]{2}", c) for c in only):
        raise SystemExit("--only: κωδικοί χωρών με δύο γράμματα")
    release = latest()
    ix = json.load(open(INDEX, encoding="utf-8")) if os.path.exists(INDEX) else {"version": 0, "countries": {}}
    have = ix["countries"]
    if not only and ix.get("complete") == release:
        print("Όλες οι χώρες έχουν ήδη την έκδοση", release)
        return
    work = a.local or os.path.join(os.environ.get("RUNNER_TEMP", "."), "biz")
    cache, out = f"{work}/cache", f"{work}/out"
    os.makedirs(out, exist_ok=True)
    t = time.time()
    scan(release, only, cache)
    all_cc = sorted(d[3:] for d in os.listdir(cache) if d.startswith("cc="))
    size = {c: sum(os.path.getsize(f"{cache}/cc={c}/{f}") for f in os.listdir(f"{cache}/cc={c}")) for c in all_cc}
    print(f"Έκδοση {release}: {len(all_cc)} χώρες, διαβάστηκαν σε {time.time() - t:.0f} s", flush=True)
    # και όσες δοκιμάστηκαν και δεν πέρασαν τον έλεγχο μετρούν ως «έγιναν» για αυτή την έκδοση
    todo = [c for c in all_cc if only or have.get(c, {}).get("r") != release and ix.get("kept", {}).get(c) != release]
    todo.sort(key=lambda c: (FIRST.index(c) if c in FIRST else len(FIRST), -size[c]))
    tags = [] if a.local else [x for x in releases() if x.startswith(f"business-{release}-")]
    tag = max(tags, key=lambda x: int(x.rsplit("-", 1)[1])) if tags else None
    room = MAX_ASSETS - assets(tag) if tag else 0
    left, problems, db = a.uploads, [], con(4, "4GB")

    def save():
        ix.update(version=ix["version"] + 1, source="Overture Maps Foundation, places (overturemaps.org)",
                  licence="CDLA-Permissive-2.0", updated=datetime.date.today().isoformat(), all=len(all_cc) if not only else ix.get("all", 0))
        head = {"version": ix["version"], **{k: v for k, v in ix.items() if k not in ("version", "countries")}, "countries": have}
        os.makedirs(os.path.dirname(INDEX), exist_ok=True)
        with open(INDEX + ".part", "w", encoding="utf-8") as f:
            json.dump(head, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(INDEX + ".part", INDEX)

    with multiprocessing.Pool(os.cpu_count() or 2) as pool:
        for i, cc in enumerate(todo):
            if time.time() > end or left <= 0:
                print(f"Ως εδώ για σήμερα: μένουν {len(todo) - i} χώρες", flush=True)
                break
            t = time.time()
            try:
                cells = {(int(y), int(x)): n for y, x, n in db.execute(
                    f"select floor(la*{G}), floor(lo*{G}), count(*) from read_parquet('{cache}/cc={cc}/*') group by 1, 2").fetchall()}
                rects = split(cells)
                names = [cc.lower() if len(rects) == 1 else f"{cc.lower()}-{k + 1}" for k in range(len(rects))]
                parts = [p for p in pool.map(make, [(cache, cc, nm, release, r, out) for nm, r in zip(names, rects)], chunksize=1) if p]
                n = sum(p["n"] for p in parts)
                was = have.get(cc, {}).get("n", 0)
                if not parts or was > 500 and n < was * (1 - MAX_DROP):
                    problems.append(f"- {cc}: {n} επιχειρήσεις, ενώ πριν {was}· κρατάμε την προηγούμενη λίστα")
                    ix.setdefault("kept", {})[cc] = release
                    continue
                if not a.local:
                    if room < len(parts):
                        k = int(tag.rsplit("-", 1)[1]) + 1 if tag else 1
                        tag = f"business-{release}-{k}"
                        gh("release", "create", tag, "--latest=false", "--title", f"Επιχειρήσεις {release} ({k})", "--notes",
                           "Αρχεία για την αναζήτηση του Dashtrion X. Πηγή: Overture Maps Foundation, places, "
                           "άδεια CDLA-Permissive-2.0 (https://cdla.dev/permissive-2-0/), χωρίς τις εγγραφές της Foursquare.")
                        room = MAX_ASSETS
                    files = [f"{out}/{p['f']}" for p in parts]
                    for k in range(0, len(files), 20):
                        gh("release", "upload", tag, *files[k:k + 20], "--clobber")
                    for f in files:
                        os.remove(f)
                room -= len(parts); left -= len(parts)
                have[cc] = {"r": release, "t": tag or "local", "n": n, "parts": parts}
                save()
                print(f"{i + 1}/{len(todo)} {cc}: {n} επιχειρήσεις, {len(parts)} αρχεία, "
                      f"{sum(p['z'] for p in parts) / 1e6:.1f} MB, {time.time() - t:.0f} s", flush=True)
            except Exception as e:
                problems.append(f"- {cc}: {str(e)[:200]}")
                print("ΠΡΟΒΛΗΜΑ", cc, e, flush=True)
                if sum("gh " in p for p in problems) >= 3:
                    break
        else:
            if not only and not any("κρατάμε" not in p for p in problems):
                ix["complete"] = release
                save()
                # τα αρχεία παλιότερων εκδόσεων που δεν τα δείχνει πια το index· η αμέσως προηγούμενη
                # έκδοση μένει, για μονάδες που δεν έχουν δει ακόμη το νέο index
                used = {c["t"] for c in have.values()}
                old = sorted({x.rsplit("-", 1)[0] for x in releases()} - {f"business-{release}"})
                for x in releases():
                    if x not in used and x.rsplit("-", 1)[0] in old[:-1]:
                        gh("release", "delete", x, "--yes", "--cleanup-tag")
    if problems:
        with open(PROBLEMS, "w", encoding="utf-8") as f:
            f.write("\n".join(problems) + "\n")


if __name__ == "__main__":
    main()
