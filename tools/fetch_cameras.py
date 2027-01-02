"""Η λίστα με τις κάμερες για τις οποίες προειδοποιεί η εφαρμογή: ανανεώνεται μόνη της κάθε βράδυ.

  python tools/fetch_cameras.py [--pbf greece.osm.pbf] [--accept] [--only gr|world]

Βγάζει τρία αρχεία στο data/cameras/:
  cameras_gr.dat   Ελλάδα, κάθε βράδυ από το φρέσκο αρχείο της Geofabrik (OpenStreetMap): κάθε κάμερα μπαίνει πάνω στον δρόμο
                   της, με την κατεύθυνση που ελέγχει και το όριο. Μαζί τους οι θέσεις από τις δημοσιευμένες αποφάσεις
                   της αστυνομίας (tools/cameras_gr_official.json).
  cameras.dat      Όλες οι άλλες χώρες, το πολύ μία φορά την εβδομάδα, από όσα μάζεψε το fetch_world_stations.py στο
                   work/cameras/ (κάθε χώρα διαβάζεται μία φορά την εβδομάδα, από το ίδιο αρχείο με τα πρατήριά της).
  index.json       Ποια έκδοση έχει το καθένα: η εφαρμογή διαβάζει αυτό κάθε μέρα και κατεβάζει μόνο ό,τι άλλαξε.

Οι χώρες όπου ο νόμος απαγορεύει την προειδοποίηση (cameras.QUIET) μένουν έξω.

Ο φύλακας: αν η νέα λίστα έχει απότομα πολύ λιγότερες ή πολύ περισσότερες κάμερες από αυτήν που κυκλοφορεί, ή δεν
ξαναδιαβάζεται σωστά, δεν γράφεται τίποτα, οι μονάδες κρατούν ό,τι έχουν και ο λόγος πάει στο cameras-problems.txt.
Με --accept (όταν κάποιος κοίταξε και η αλλαγή είναι σωστή) περνά.
"""
import argparse
import collections
import datetime
import glob
import json
import math
import os
import shutil
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cameras as C                                                                     # noqa: E402

OUT = "data/cameras"
INDEX = f"{OUT}/index.json"
RAW = "work/cameras"
PROBLEMS = "cameras-problems.txt"
PBF = "https://download.geofabrik.de/europe/greece/greece-latest.osm.pbf"
UA = "dashtrion-data cameras (+https://github.com/DashTrionX-CarLauncher/dashtrion-data)"
WORLD_DAYS = 7
WORLD_STALE = 24    # τόσες μέρες χωρίς νέα λίστα για τις άλλες χώρες: κάτι έχει κολλήσει, ειδοποίηση
SOURCE = "© OpenStreetMap contributors, ODbL, μέσω Geofabrik (download.geofabrik.de) · Ελλάδα: και αποφάσεις της Τροχαίας και της ΟΔ.Υ.Σ.Ε.ΑΣ. στη Διαύγεια"
LICENSE = ("Open Database License (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/ · "
           "https://www.openstreetmap.org/copyright")
T0 = time.time()


def say(*a):
    print(*a, f"({time.time() - T0:.0f} s)", flush=True)


def download(url, dest):
    last = None
    for n in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120) as r, open(dest, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
                size = r.headers.get("Content-Length")
                if size and int(size) != f.tell():
                    raise OSError(f"ήρθαν {f.tell()} από {size} bytes")
            return dest
        except Exception as e:
            last = e
            print("  αποτυχία λήψης", url, e, flush=True)
            time.sleep(45 * (n + 1))
    raise RuntimeError(f"{url}: {last}")


# ------------------------------------------------------------------------------------------- Ελλάδα: πάνω στους δρόμους

BIG = {"motorway": 0, "trunk": 1, "primary": 2, "secondary": 3, "tertiary": 4}
ROADS = {**BIG, "unclassified": 5, "residential": 6}


class Roads:
    """Οι δρόμοι της Ελλάδας δίπλα σε κάμερες, μέσα σε τετράγωνα των ~220 μ."""

    def __init__(s, pbf, places):
        import osmium
        s.way, s.cell = {}, collections.defaultdict(list)
        want = {q for p in places for q in s.squares(p)}
        fp = osmium.FileProcessor(pbf, osmium.osm.NODE | osmium.osm.WAY).with_locations().with_filter(osmium.filter.EntityFilter(osmium.osm.WAY)).with_filter(osmium.filter.KeyFilter("highway"))
        for o in fp:
            t = o.tags
            h = t.get("highway")
            if h not in ROADS:
                continue
            g = [(n.location.lat, n.location.lon) for n in o.nodes if n.location.valid()]
            hit = False
            for a, b in zip(g, g[1:]):
                n = max(1, int(C.metres(a, b) / 120))
                for q in {(int((a[0] + (b[0] - a[0]) * k / n) * 500), int((a[1] + (b[1] - a[1]) * k / n) * 400)) for k in range(n + 1)} & want:
                    s.cell[q].append((o.id, a, b))
                    hit = True
            if hit:
                one = 1 if t.get("oneway") in ("yes", "1", "true") or t.get("junction") == "roundabout" or h == "motorway" and t.get("oneway") != "no" else -1 if t.get("oneway") == "-1" else 0
                s.way[o.id] = (h, t.get("name", ""), t.get("ref", ""), one, t.get("maxspeed", ""))

    @staticmethod
    def squares(p):
        a, b = int(p[0] * 500), int(p[1] * 400)
        return [(a + i, b + k) for i in (-1, 0, 1) for k in (-1, 0, 1)]

    def near(s, p, reach, ok=lambda w: True):
        """{δρόμος: (μέτρα, κατεύθυνση όπως είναι σχεδιασμένος, το σημείο του, σε ποια πλευρά του είναι το p: +1 δεξιά)}"""
        o = {}
        kx = 111320 * math.cos(math.radians(p[0]))
        for q in s.squares(p):
            for i, u, v in s.cell.get(q, ()):
                if not ok(s.way[i]):
                    continue
                ax, ay, dx, dy = (u[1] - p[1]) * kx, (u[0] - p[0]) * 111320, (v[1] - u[1]) * kx, (v[0] - u[0]) * 111320
                l2 = dx * dx + dy * dy
                if not l2:
                    continue
                f = max(0, min(1, -(ax * dx + ay * dy) / l2))
                d = math.hypot(ax + dx * f, ay + dy * f)
                if d < reach and (i not in o or d < o[i][0]):
                    side = 1 if dx * -(ay + dy * f) - dy * -(ax + dx * f) < 0 else -1
                    o[i] = (d, math.degrees(math.atan2(dx, dy)) % 360, (u[0] + (v[0] - u[0]) * f, u[1] + (v[1] - u[1]) * f), side)
        return o


def settle(m, R):
    """μια κάμερα του χάρτη πάνω στον δρόμο της: ποιο ρεύμα ελέγχει, και το όριο του δρόμου όταν δεν έχει δικό της"""
    near = R.near(m.at, 32)
    if not near:
        return False
    K = R.way
    # ο μεγαλύτερος δρόμος λίγα μέτρα από τον πιο κοντινό: οι κάμερες δεν είναι για το δρομάκι δίπλα σε μια λεωφόρο
    first = min(v[0] for v in near.values())
    i = min((i for i, v in near.items() if v[0] < first + 9), key=lambda i: (BIG.get(K[i][0], 6), near[i][0]))
    # (ούτε για δρομάκι χωρίς όνομα, όταν περνά δρόμος με όνομα μέσα σε 30 μ.)
    if not K[i][1] and not K[i][2]:
        i = min((j for j, v in near.items() if v[0] < 30 and (K[j][1] or K[j][2]) and BIG.get(K[j][0], 6) < BIG.get(K[i][0], 6)), key=lambda j: near[j][0], default=i)
    d, b, at, side = near[i]
    w = K[i]
    line = b if w[3] != -1 else (b + 180) % 360
    known = m.dir
    if known is not None and not m.axis:                                # μια σχέση είπε προς τα πού πάει η κίνηση
        m.dir = b if C.apart(b, known) < 90 else (b + 180) % 360
    elif w[3]:                                                          # μονόδρομος: αυτό το ρεύμα, εκτός αν στέκεται στη μέση των δύο
        twin = [v for k, v in near.items() if k != i and K[k][3] and K[k][0] == w[0] and C.apart(v[1] if K[k][3] != -1 else v[1] + 180, line) > 140]
        m.dir, m.axis = line, bool(twin and abs(min(v[0] for v in twin) - d) < 2.5 and d > 2.5)
    elif d >= 2.5:                                                      # δίπλα σε δρόμο διπλής κατεύθυνσης: ελέγχει την κίνηση που την έχει στα δεξιά της
        m.dir, m.axis = (b if side > 0 else (b + 180) % 360), False     # (17 στις 17 στην Κρήτη, όπου οι αποφάσεις λένε την κατεύθυνση)
    else:
        m.dir, m.axis = b, True
    own = m.limit
    rd, mph = C.limit(w[4])
    rd = 0 if mph else rd
    m.limit = own if own and (not rd or rd == own) else rd if rd and not own else 0      # αν διαφέρουν, δεν δείχνουμε κανένα
    m.mph = False
    m.rank = 2 if m.axis else 3
    m.at, m.exact = at, True
    return True


def official():
    with open(os.path.join(C.HERE, "cameras_gr_official.json"), encoding="utf-8") as f:
        return [C.Cam((la, lo), k, d, bool(x), lim, False, bool(ab), bool(sh), bool(wa), True, src, 5) for la, lo, k, d, x, lim, ab, sh, wa, src in json.load(f)["places"]]


def greece(pbf, area):
    nodes, rels = C.read_pbf(pbf)
    say("κάμερες στο αρχείο της Ελλάδας:", len(nodes), "σημεία,", len(rels), "σχέσεις")
    gr = [m for m in C.cameras(nodes, rels) if area.has(m.at)]
    R = Roads(pbf, [m.at for m in gr])
    say("δρόμοι δίπλα τους:", len(R.way))
    found = [m for m in gr if settle(m, R)]
    lost = [m.src for m in gr if not m.exact]
    if lost:
        print("  μακριά από κάθε δρόμο, μένουν έξω:", len(lost), lost[:20])
    own = C.merge(found)
    places = official()
    lights = [m.at for m in places if m.show and m.kind == C.RED]

    def told(m):
        """κάμερα του χάρτη που είναι μιας διασταύρωσης των αποφάσεων: δική της για το φανάρι, ή μία που δεν λέει για τι είναι"""
        near = min((C.metres(m.at, p) for p in lights), default=1e9)
        sure = m.kind == C.SPEED and (m.src[0] == "r" or "maxspeed" in nodes[int(m.src[1:])][1].get("enforcement", ""))
        return near < 110 if m.kind in (C.RED, C.BOTH) else near < 75 and not sure
    own = [m for m in own if not told(m)]
    fixed = [m for m in places if m.kind != C.RED]
    fixed = [m for m in fixed if not any(C.group(x.kind) == "s" and C.metres(x.at, m.at) < 900 and m.kind == C.MAYBE and (m.axis or x.axis or C.apart(m.dir, x.dir) < 45) for x in own)]
    # ένα φανάρι δεν έχει όριο να πει: το 5 στη θέση του λέει ότι δίπλα στον δρόμο του περνά αυτοκινητόδρομος (η εφαρμογή ρωτά πόσο γρήγορα πάει)
    for m in own:
        if m.kind == C.RED:
            m.limit, m.mph = 0, False
            if m.dir is not None and any(v[0] > 6 and C.apart(v[1] + (180 if R.way[i][3] == -1 else 0), m.dir) < 45 for i, v in R.near(m.at, 30, lambda w: w[0] == "motorway").items()):
                m.limit = 5
    say("Ελλάδα:", len(own), "του χάρτη +", len(fixed), "των αποφάσεων σε χιλιόμετρο ή λεωφόρο +", len(lights), "διασταυρώσεις")
    return own + fixed + [m for m in places if m.kind == C.RED], len(own)


# ------------------------------------------------------------------------------------------------------ οι άλλες χώρες

def world(area, quiet):
    """Όλες οι άλλες χώρες από το work/cameras/, ή None όσο κάποια δεν έχει διαβαστεί ακόμα ούτε μία φορά."""
    try:
        with open(f"{RAW}/units.json", encoding="utf-8") as f:
            units = json.load(f)
    except (OSError, ValueError):
        return None, "δεν έχει αρχίσει ακόμα η ανάγνωση των χωρών"
    every, missing, oldest = {}, [], "9999"
    for uid, parts in units.items():
        try:
            with open(f"{RAW}/{uid.replace('/', '_')}.json", encoding="utf-8") as f:
                have = json.load(f)["parts"]
        except (OSError, ValueError, KeyError):
            have = {}
        for p in parts:
            if p not in have:
                missing.append(p)
                continue
            oldest = min(oldest, have[p]["checked"])
            mine = collections.defaultdict(list)
            for r in have[p]["cams"]:
                mine[r[0]].append(r)
            for src, q in mine.items():                                 # στα σύνορα το ίδιο στοιχείο είναι σε δύο αρχεία: από εκεί όπου είναι πιο πλήρες
                if src not in every or sum(r[8] for r in q) > sum(r[8] for r in every[src]):
                    every[src] = q
    if missing:
        return None, f"περιμένουν την πρώτη τους ανάγνωση {len(missing)} από {sum(map(len, units.values()))} αρχεία ({', '.join(missing[:6])}…)"
    cams = [C.Cam((la, lo), k, d, bool(x), lim, bool(mph), src=src, rank=rank) for q in every.values() for src, la, lo, k, d, x, lim, mph, rank in q]
    cams = [m for m in cams if not area.has(m.at) and not quiet.has(m.at)]
    for m in cams:
        if m.kind == C.RED:
            m.limit, m.mph = 0, False
    n = len(cams)
    cams = C.merge(sorted(cams, key=lambda m: (m.src[0] != "r", int(m.src[1:]), m.at)))
    say("κόσμος:", n, "->", len(cams), "αφού μπήκαν μία φορά η καθεμία· η πιο παλιά ανάγνωση", oldest)
    return cams, None


# ------------------------------------------------------------------------------------------------- φύλακας και γράψιμο

def counts(cams):
    return collections.Counter(C.NAMES[m.kind] for m in cams if m.show)


def guard(name, new, old, low, high, problems):
    """True αν η νέα λίστα μοιάζει με αυτήν που κυκλοφορεί"""
    if not old:
        return True
    ok = True
    a, b = counts(old), counts(new)
    for k in a:
        if a[k] >= 20 and not (a[k] * low - 3 <= b[k] <= a[k] * high + 15):
            problems.append(f"{name}: κάμερες {k} {a[k]} → {b[k]}")
            ok = False
    # και πόσες από αυτές που κυκλοφορούν δεν υπάρχουν πια (τόσες άλλες νέες αλλού δεν το κρύβουν)
    grid = collections.defaultdict(list)
    for m in new:
        grid[int(m.at[0] * 500), int(m.at[1] * 400)].append(m.at)
    lost = sum(1 for m in old if m.show and not any(C.metres(m.at, p) < 150 for q in Roads.squares(m.at) for p in grid.get(q, ())))
    shown = sum(a.values())
    if lost > max(8, shown * (1 - low)):
        problems.append(f"{name}: λείπουν {lost} από τις {shown} κάμερες που κυκλοφορούν")
        ok = False
    print(f"  {name}: {dict(b)}· έφυγαν {lost} από {shown}")
    return ok


def write(key, path, cams, quiet, index, today):
    """Γράφει το αρχείο αν κάτι άλλαξε· True αν γράφτηκε"""
    was = index["files"].get(key, {})
    full = f"data/{path}"
    try:
        with open(full, "rb") as f:
            old = f.read()
    except OSError:
        old = None
    day = today
    if was.get("v"):                                                    # πάντα πιο νέα έκδοση από την προηγούμενη, και δύο φορές την ίδια μέρα
        last = datetime.date(was["v"] // 10000, was["v"] // 100 % 100, was["v"] % 100)
        day = max(today, last + datetime.timedelta(days=1))
    if old and C.encode(cams, quiet, C.decode(old)[0]) == old:
        print(f"  {path}: καμία αλλαγή από {was.get('v')}")
        return False
    b = C.encode(cams, quiet, (day.year, day.month, day.day))
    d, q, back = C.decode(b)                                            # ξαναδιαβάζεται όπως θα το διαβάσει η εφαρμογή
    if len(back) != len(cams) or q != quiet or C.encode(back, q, d) != b:
        raise RuntimeError(f"{path}: δεν ξαναδιαβάζεται σωστά")
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(b)
    index["files"][key] = {"path": path, "v": day.year * 10000 + day.month * 100 + day.day, "n": len(cams), "size": len(b)}
    print(f"  {path}: {len(cams)} εγγραφές, {len(b)} bytes, έκδοση {index['files'][key]['v']}")
    return True


def read(path):
    try:
        with open(path, "rb") as f:
            return C.decode(f.read())[2]
    except OSError:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pbf", default="", help="έτοιμο αρχείο της Ελλάδας (αλλιώς κατεβαίνει)")
    ap.add_argument("--accept", action="store_true", help="η αλλαγή που σταμάτησε ο φύλακας είναι σωστή")
    ap.add_argument("--only", default="", choices=["", "gr", "world"])
    args = ap.parse_args()
    today = datetime.datetime.now(datetime.timezone.utc).date()
    try:
        with open(INDEX, encoding="utf-8") as f:
            index = json.load(f)
    except (OSError, ValueError):
        index = {"version": 0, "files": {}}
    lines = C.outlines()
    area = C.Area(lines["greece"])
    problems, changed = [], False

    if args.only != "world":
        tmp = tempfile.mkdtemp(prefix="cameras-")
        try:
            pbf = args.pbf or download(PBF, os.path.join(tmp, "greece.osm.pbf"))
            say("το αρχείο της Ελλάδας:", os.path.getsize(pbf), "bytes")
            cams, surveyed = greece(pbf, area)
            if surveyed < 200:
                problems.append(f"Ελλάδα: μόνο {surveyed} κάμερες στον χάρτη")
            elif guard("Ελλάδα", cams, read(f"{OUT}/cameras_gr.dat"), 0.9, 1.25, [] if args.accept else problems) or args.accept:
                changed |= write("gr", "cameras/cameras_gr.dat", cams, [], index, today)
        except Exception as e:
            problems.append(f"Ελλάδα: {type(e).__name__}: {e}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    if args.only != "gr":
        try:
            v = index["files"].get("world", {}).get("v")
            age = (today - datetime.date(v // 10000, v // 100 % 100, v % 100)).days if v else 999
            due = age >= WORLD_DAYS
            cams, why = world(area, C.Area([[q] for q in lines["quiet"]])) if due or args.only == "world" else (None, f"ανανεώθηκε στις {v}, σειρά της σε {WORLD_DAYS} μέρες")
            if cams is None:
                print("  Οι άλλες χώρες:", why)
                if v and age > WORLD_STALE:
                    problems.append(f"Άλλες χώρες: η λίστα τους είναι της {v}· {why}")
            elif guard("Άλλες χώρες", cams, read(f"{OUT}/cameras.dat"), 0.93, 1.25, [] if args.accept else problems) or args.accept:
                changed |= write("world", "cameras/cameras.dat", cams, lines["quiet"], index, today)
        except Exception as e:
            problems.append(f"Άλλες χώρες: {type(e).__name__}: {e}")

    if changed:
        index["version"] = index.get("version", 0) + 1
        index["updated"] = today.isoformat()
        index["source"], index["license"] = SOURCE, LICENSE
        os.makedirs(OUT, exist_ok=True)
        with open(INDEX, "w", encoding="utf-8", newline="\n") as f:
            json.dump({k: index[k] for k in ("version", "updated", "files", "source", "license")}, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
    for n in glob.glob(PROBLEMS):
        os.remove(n)
    if problems:
        print("\n".join(problems))
        with open(PROBLEMS, "w", encoding="utf-8") as f:
            f.write("".join(f"- {p}\n" for p in problems))
    say("τέλος" + (", νέα έκδοση " + str(index["version"]) if changed else ", καμία αλλαγή"))


if __name__ == "__main__":
    main()
