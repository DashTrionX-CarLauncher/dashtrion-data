"""Οι κάμερες για τις οποίες προειδοποιεί η εφαρμογή: οι κανόνες και η μορφή των αρχείων.

Το χρησιμοποιούν η εβδομαδιαία ανάγνωση όλων των χωρών (fetch_world_stations.py: από το ίδιο αρχείο της Geofabrik που
κατεβάζει για τα πρατήρια) και η νυχτερινή εργασία (fetch_cameras.py), που βγάζει τα αρχεία της εφαρμογής.

Πηγή: OpenStreetMap (ODbL), σημεία highway=speed_camera και σχέσεις type=enforcement. Μπαίνουν κάμερες ταχύτητας, κόκκινου
φαναριού και μέσης ταχύτητας. Κάμερες για διόδια, πρόσβαση, βάρος, απλή επιτήρηση κτλ. μένουν έξω, όπως και όσες
ο χάρτης λέει ότι αφαιρέθηκαν.

  python tools/cameras.py <φάκελος data>    ελέγχει πριν από κάθε δημοσίευση ότι τα αρχεία διαβάζονται και συμφωνούν με το ευρετήριό τους

Μορφή αρχείου (όλοι οι αριθμοί little endian), τη διαβάζει το nav/Cameras.kt της εφαρμογής:
  "DXC1", έτος (2 bytes), μήνας, ημέρα, πόσες κάμερες (4 bytes)
  περιγράμματα χωρών όπου ο νόμος απαγορεύει την προειδοποίηση: πόσα (varint)· το καθένα: σημεία (varint) και μετά x, y σε
    χιλιοστά της μοίρας, το καθένα από το προηγούμενο (varint με πρόσημο)
  1800 σειρές των 0,1 μοιρών πλάτους από τον νότο: κάμερες στη σειρά (varint) και για καθεμία, από τα δυτικά προς τα ανατολικά:
    γεωγραφικό μήκος σε 1/100000 της μοίρας από την προηγούμενη (η πρώτη: από το -180) (varint), πλάτος μέσα στη σειρά (varint)
    A: είδος (3 bits) | κατεύθυνση (2 bits: 0 άγνωστη, 1 μόνο η γραμμή του δρόμου, 2 προς τα πού πάει η κίνηση που ελέγχει) | περίπου | εικονίδιο | προειδοποίηση
    B: πάνω στη γραμμή του δρόμου | όριο σε μίλια | όριο / 5 (6 bits, 0: άγνωστο)
    κατεύθυνση / 2 μοίρες (μόνο όταν είναι γνωστή)
"""
import collections
import json
import math
import os
import re
import sys

SPEED, RED, BOTH, AVERAGE, MAYBE = range(5)
NAMES = ("ταχύτητας", "κόκκινου φαναριού", "φαναριού και ταχύτητας", "μέσης ταχύτητας", "πιθανό ραντάρ")
# Χώρες όπου ο νόμος απαγορεύει να προειδοποιείται ο οδηγός (ή είναι πολύ αμφίβολο): καμία κάμερα, και η εφαρμογή σωπαίνει μέσα στο περίγραμμά τους.
# (Ελέγχθηκαν μία μία στις 2027-01-02. Τα περιγράμματα είναι στο cameras_outlines.json: νέα χώρα εδώ θέλει και το δικό της εκεί.)
QUIET = ("DE", "CH", "LI", "CY", "MK", "BA", "SK", "IE", "BY", "TR", "KW", "BG", "FR", "MC")
HERE = os.path.dirname(os.path.abspath(__file__))


def metres(a, b):
    return math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))


def bearing(a, b):
    return math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0])) % 360


def apart(a, b):
    return abs((a - b + 180) % 360 - 180)


class Cam:
    """at: (πλάτος, μήκος)· dir: προς τα πού πάει η κίνηση που ελέγχει (None: άγνωστο), axis: μόνο η γραμμή του δρόμου είναι γνωστή."""
    __slots__ = ("at", "kind", "dir", "axis", "limit", "mph", "about", "show", "warn", "exact", "src", "rank")

    def __init__(s, at, kind, dir=None, axis=False, limit=0, mph=False, about=False, show=True, warn=True, exact=False, src="", rank=0):
        s.at, s.kind, s.dir, s.axis, s.limit, s.mph, s.about, s.show, s.warn, s.exact, s.src, s.rank = at, kind, dir, axis, limit, mph, about, show, warn, exact, src, rank


# ------------------------------------------------------------------------------------- τι λένε τα στοιχεία του χάρτη

CARD = {c: i * 22.5 for i, c in enumerate("N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split())}
URBAN = {"RU:urban": 60, "RU:rural": 90, "RU:motorway": 110, "UA:urban": 50, "UA:rural": 90, "PL:urban": 50, "PL:rural": 90, "IT:urban": 50, "IT:rural": 90,
         "RO:urban": 50, "RO:rural": 90, "HU:urban": 50, "HU:rural": 90, "CZ:urban": 50, "CZ:rural": 90, "KZ:urban": 60, "ES:urban": 50, "GR:urban": 50}
GONE = re.compile(r"\b(removed|dismantled|demolished|deinstalled|abgebaut|entfernt|демонтирован|снята|снят|fake|dummy|attrappe|муляж)\b|end of (the )?average|konec (úseku|měření)|fin de (tramo|tronçon)|tronçon - fin", re.I)
OTHER = {"toll", "access", "check", "maxweight", "maxheight", "maxaxleload", "parking", "surveillance", "seatbelt", "seat_belt", "mobile_phone", "air_quality", "no", "camera", "alpr", "road_marking", "mindistance", "toll;road_marking",
         "maxweight;maxaxleload", "maxweight;check", "weight", "informational", "lane_violation", "noise"}


def limit(v):
    """(όριο, σε μίλια): 0 όταν δεν είναι ένας καθαρός αριθμός"""
    v = (v or "").strip()
    if v in URBAN:
        return URBAN[v], False
    q = re.fullmatch(r"(\d{1,3})(?:\.0)?\s*(mph|km/h|kph|kmh)?", v, re.I)
    if not q:
        return 0, False
    n, mph = int(q[1]), (q[2] or "").lower() == "mph"
    return (n, mph) if 5 <= n <= 160 and n % 5 == 0 else (0, False)


def angles(v):
    o = []
    for p in re.split(r"[;,]", v or ""):
        p = p.strip().replace("°", "")
        try:
            o.append(float(p) % 360)
        except ValueError:
            if p.upper() in CARD:
                o.append(CARD[p.upper()])
    return o


def gone(t):
    """ο χάρτης λέει ότι δεν υπάρχει πια (ή δεν ήταν ποτέ αληθινή)"""
    if any(t.get(k) in ("yes", "true") for k in ("disused", "abandoned", "removed", "demolished", "razed")) or any(k.startswith(("disused:", "abandoned:", "removed:", "was:", "razed:", "demolished:")) and k.split(":")[1] in ("highway", "enforcement") for k in t):
        return True
    if t.get("operational_status") in ("out_of_order", "closed", "broken", "disused", "non-operational", "non_operational", "removed", "inactive") or t.get("fake") == "yes":
        return True
    return any(GONE.search(t.get(k, "")) for k in ("note", "description", "name", "comment", "fixme"))


def kind(v):
    """από την τιμή enforcement: None όταν δεν είναι για ταχύτητα ή φανάρι"""
    v = (v or "").lower()
    red = any(w in v for w in ("traffic_signals", "traffic-signals", "red_light", "redlight"))
    avg = "average" in v or v in ("specs",)
    spd = "maxspeed" in v or v in ("speed", "speed_camera", "trafibox", "traffibox", "d_truvelo", "fixed", "gatso", "truvelo", "section")
    return BOTH if red and (spd or avg) else RED if red else AVERAGE if avg else SPEED if spd else None


def node_kind(t):
    vs = [t.get(k, "") for k in ("enforcement", "speed_camera", "speed_camera:type", "camera:type")]
    ks = [kind(v) for v in vs if v]
    ks = [k for k in ks if k is not None]
    if "mobile" in (t.get("speed_camera", "") + t.get("speed_camera:type", "") + t.get("description", "") + t.get("camera:type", "")).lower():
        return MAYBE
    if ks:
        return BOTH if BOTH in ks or (RED in ks and SPEED in ks) else AVERAGE if AVERAGE in ks else RED if RED in ks else SPEED
    if any(v.lower() in OTHER for v in vs[:2] if v) or t.get("camera:type") in ("dome", "panning", "panorama"):
        return None
    return SPEED


def start_of(g, frm):
    """προς τα πού πάει ο δρόμος εκεί που αρχίζει το τμήμα μέσης ταχύτητας, από το άκρο του στο σημείο 'from'"""
    if len(g) < 2:
        return None
    if metres(g[0], frm) > 60 and metres(g[-1], frm) < 60:
        g = g[::-1]
    if metres(g[0], frm) > 60:
        return None
    for p in g[1:]:
        if metres(g[0], p) > 25:
            return bearing(g[0], p)
    return bearing(g[0], g[-1])


def cameras(nodes, rels):
    """Από τα στοιχεία του χάρτη (read_pbf) οι κάμερες, όπως είναι, πριν ενωθούν όσες γράφτηκαν δύο φορές."""
    out, used = [], set()
    for rid, t, roles, sections in rels:
        k = kind(t.get("enforcement"))
        dev = roles.get("device", [])
        if k is None and not t.get("enforcement") and dev and dev[0][1] in nodes:
            k = node_kind(nodes[dev[0][1]][1])
        if k is None or gone(t):
            if t.get("enforcement"):                                    # για διόδια, βάρος...: ούτε η κάμερά της είναι ταχύτητας, εκτός αν το λέει η ίδια
                for _, i in dev:
                    if i in nodes and kind(nodes[i][1].get("enforcement")) is None and not nodes[i][1].get("maxspeed"):
                        used.add(i)
            continue
        if any(i in nodes and gone(nodes[i][1]) for _, i in dev):
            used.update(i for _, i in dev)
            continue
        frm, to = roles.get("from", []), roles.get("to", [])
        lim, mph = limit(t.get("maxspeed"))
        if not lim and dev and dev[0][1] in nodes:
            lim, mph = limit(nodes[dev[0][1]][1].get("maxspeed"))
        made = []
        if k == AVERAGE:
            for f, _ in frm:
                d = next((x for x in (start_of(g, f) for g in sections) if x is not None), None)
                made.append(Cam(f, k, d, limit=lim, mph=mph, src=f"r{rid}", rank=3))
        elif frm:
            for f, _ in frm:
                z = min((p for p, _ in to), key=lambda p: metres(f, p), default=None)
                d = min((p for p, _ in dev), key=lambda p: metres(z or f, p), default=None)
                end = z or d
                if end is None:
                    made.append(Cam(f, k, limit=lim, mph=mph, src=f"r{rid}", rank=1))
                    continue
                # εκεί που πιάνει το αυτοκίνητο: το τέλος του τμήματος όταν το κουτί στέκεται δίπλα του, αλλιώς το κουτί
                at = z if z and (d is None or metres(z, d) < 120) else d
                far = metres(f, end)
                made.append(Cam(at, k, bearing(f, end) if 4 < far < 1500 else None, limit=lim, mph=mph, src=f"r{rid}", rank=3))
        if not made and dev:
            a = angles(nodes[dev[0][1]][1].get("direction")) if dev[0][1] in nodes else []
            made.append(Cam(dev[0][0], k, a[0] if a else None, axis=True, limit=lim, mph=mph, src=f"r{rid}", rank=1))
        keep = []                                                       # πολλές λωρίδες της ίδιας εισόδου: μία φορά
        for m in made:
            if not any(metres(m.at, x.at) < 60 and (m.dir is None or x.dir is None or apart(m.dir, x.dir) < 40) for x in keep):
                keep.append(m)
        out += keep
        used.update(i for _, i in dev)
    for i, (at, t) in nodes.items():
        if i in used:
            continue
        k = node_kind(t)
        if k is None or gone(t):
            continue
        lim, mph = limit(t.get("maxspeed"))
        a = angles(t.get("direction"))
        d = a[0] if a and all(min(apart(a[0], x), apart(a[0] + 180, x)) < 25 for x in a) else None
        out.append(Cam(at, k, d, axis=True, limit=lim, mph=mph, src=f"n{i}", rank=1 if d is None else 2))
    return out


# --------------------------------------------------------------------------------- από ένα αρχείο .osm.pbf της Geofabrik

def read_pbf(pbf):
    """(σημεία {id: (θέση, στοιχεία)}, σχέσεις [(id, στοιχεία, {ρόλος: [(θέση, id)]}, τμήματα [γραμμή])])"""
    import osmium
    O = osmium.osm
    nodes, rels = {}, []
    want = osmium.filter.TagFilter(("highway", "speed_camera"), ("type", "enforcement"))
    for o in osmium.FileProcessor(pbf, O.NODE | O.RELATION).with_filter(want):
        t = dict(o.tags)
        if o.is_node():
            if t.get("highway") == "speed_camera" and o.location.valid():
                nodes[o.id] = ((o.location.lat, o.location.lon), t)
        elif t.get("type") == "enforcement":
            rels.append((o.id, t, [(m.type, m.ref, m.role) for m in o.members]))
    return nodes, _placed(pbf, nodes, rels)


def _placed(pbf, nodes, rels):
    """Οι σχέσεις με τις θέσεις των μελών τους (όσα είναι μέσα στο αρχείο)."""
    import osmium
    O = osmium.osm
    lines = {}
    sect = {r for _, t, ms in rels if kind(t.get("enforcement")) == AVERAGE or not t.get("enforcement") for y, r, role in ms if y == "w" and role == "section"}
    if sect:
        for w in osmium.FileProcessor(pbf, O.WAY).with_filter(osmium.filter.IdFilter(sect)):
            lines[w.id] = [n.ref for n in w.nodes]
    need = {r for _, _, ms in rels for y, r, role in ms if y == "n"} | {n for g in lines.values() for n in g}
    at = {i: nodes[i][0] for i in need if i in nodes}
    if need - at.keys():
        for n in osmium.FileProcessor(pbf, O.NODE).with_filter(osmium.filter.IdFilter(need - at.keys())):
            if n.location.valid():
                at[n.id] = (n.location.lat, n.location.lon)
    out = []
    for i, t, ms in rels:
        roles = collections.defaultdict(list)
        for y, r, role in ms:
            if y == "n" and r in at:
                roles[role].append((at[r], r))
        out.append((i, t, dict(roles), [[at[n] for n in lines[r] if n in at] for y, r, role in ms if y == "w" and role == "section" and r in lines]))
    return out


# -------------------------------------------------------------------------------------------------- μία φορά η καθεμία

def group(k):
    return {SPEED: "s", MAYBE: "s", RED: "r", BOTH: "b", AVERAGE: "a"}[k]


def same(a, b, r):
    """η ίδια κάμερα γραμμένη δύο φορές: για τον ίδιο σκοπό, δίπλα, και όχι για την αντίθετη κίνηση"""
    if group(a.kind) != group(b.kind) or metres(a.at, b.at) > 100:
        return False
    if a.dir is None or b.dir is None:
        return metres(a.at, b.at) < r
    x = apart(a.dir, b.dir)
    if metres(a.at, b.at) >= r:                                         # πιο μακριά: μόνο όταν σίγουρα ελέγχουν την ίδια κίνηση
        return x < 30 and not a.axis and not b.axis
    return x < 45 or (a.axis or b.axis) and x > 135


def merge(cams, r=45):
    grid, keep = collections.defaultdict(list), []
    for m in sorted(cams, key=lambda m: -m.rank):
        a, b = int(m.at[0] * 1000), int(m.at[1] * 700)
        twin = next((x for i in (-1, 0, 1) for k in (-1, 0, 1) for x in grid[a + i, b + k] if same(m, x, r)), None)
        if twin:
            if not twin.limit and m.limit:
                twin.limit, twin.mph = m.limit, m.mph
            continue
        grid[a, b].append(m)
        keep.append(m)
    return keep


# ------------------------------------------------------------------------------------------------------- τα περιγράμματα

def outlines():
    """{"quiet": [[x, y, ...]], "greece": [[[x, y, ...], τρύπες...]]}: σημεία σε χιλιοστά της μοίρας"""
    with open(os.path.join(HERE, "cameras_outlines.json"), encoding="utf-8") as f:
        return json.load(f)


class Area:
    """Πολλά σχήματα μαζί, το καθένα με το περίγραμμά του και τις τρύπες του: τι πέφτει μέσα σε κάποιο."""

    def __init__(s, shapes):
        s.shapes = [(min(g[0][0::2]), min(g[0][1::2]), max(g[0][0::2]), max(g[0][1::2]), g) for g in shapes]

    def has(s, at):
        y, x = at[0] * 1000, at[1] * 1000
        for x0, y0, x1, y1, g in s.shapes:
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                continue
            inside = False
            for r in g:
                jx, jy = r[-2], r[-1]
                for i in range(0, len(r), 2):
                    ix, iy = r[i], r[i + 1]
                    if (iy > y) != (jy > y) and x < (jx - ix) * (y - iy) / (jy - iy) + ix:
                        inside = not inside
                    jx, jy = ix, iy
            if inside:
                return True
        return False


# ------------------------------------------------------------------------------------------------------------ το αρχείο

def _u(b, v):
    while v > 127:
        b.append(v & 127 | 128)
        v >>= 7
    b.append(v)


def _s(b, v):
    _u(b, v * 2 if v >= 0 else -v * 2 - 1)


def encode(cams, quiet, day):
    """day: (έτος, μήνας, ημέρα), η έκδοση του αρχείου· quiet: τα περιγράμματα των χωρών όπου η εφαρμογή σωπαίνει"""
    b = bytearray(b"DXC1")
    b += day[0].to_bytes(2, "little") + bytes(day[1:]) + len(cams).to_bytes(4, "little")
    _u(b, len(quiet))
    for q in quiet:
        _u(b, len(q) // 2)
        px = py = 0
        for i in range(0, len(q), 2):
            _s(b, q[i] - px)
            _s(b, q[i + 1] - py)
            px, py = q[i], q[i + 1]
    rows = collections.defaultdict(list)
    for m in cams:
        la, lo = round((m.at[0] + 90) * 1e5), round((m.at[1] + 180) * 1e5)
        rows[la // 10000].append((lo, la % 10000, m))
    for r in range(1800):
        q = sorted(rows.get(r, ()), key=lambda x: (x[0], x[1], x[2].kind, -1 if x[2].dir is None else round(x[2].dir / 2) % 180, x[2].show, x[2].warn, x[2].limit))
        _u(b, len(q))
        last = 0
        for lo, la, m in q:
            _u(b, lo - last)
            last = lo
            _u(b, la)
            b.append(m.kind | (0 if m.dir is None else 1 if m.axis else 2) << 3 | m.about << 5 | m.show << 6 | m.warn << 7)
            b.append(m.exact | m.mph << 1 | (m.limit // 5) << 2)
            if m.dir is not None:
                b.append(round(m.dir / 2) % 180)
    return bytes(b)


def decode(b):
    """(ημέρα, περιγράμματα, κάμερες) όπως τα διαβάζει η εφαρμογή· σφάλμα αν κάτι δεν στέκει"""
    if b[:4] != b"DXC1":
        raise ValueError("δεν είναι αρχείο με κάμερες")
    p = 12

    def u():
        nonlocal p
        v = s = 0
        while True:
            x = b[p]
            p += 1
            v |= (x & 127) << s
            if x < 128:
                return v
            s += 7

    def sg():
        v = u()
        return v >> 1 if v & 1 == 0 else -((v + 1) >> 1)
    quiet = []
    for _ in range(u()):
        x = y = 0
        q = []
        for _ in range(u()):
            x += sg()
            y += sg()
            q += [x, y]
        quiet.append(q)
    cams = []
    for r in range(1800):
        x = 0
        for _ in range(u()):
            x += u()
            y = u()
            a, c = b[p], b[p + 1]
            p += 2
            way, d = a >> 3 & 3, None
            if way:
                d = b[p] * 2
                p += 1
            if a & 7 > MAYBE or way == 3 or y >= 10000 or x > 36000000:
                raise ValueError("παράλογη εγγραφή")
            cams.append(Cam(((r * 10000 + y) / 1e5 - 90, x / 1e5 - 180), a & 7, d, way == 1, (c >> 2) * 5, bool(c & 2), bool(a & 32), bool(a & 64), bool(a & 128), bool(c & 1)))
    if p != len(b) or len(cams) != int.from_bytes(b[8:12], "little"):
        raise ValueError("το αρχείο δεν τελειώνει εκεί που πρέπει")
    return (int.from_bytes(b[4:6], "little"), b[6], b[7]), quiet, cams


def check(data):
    """Τα αρχεία που θα δημοσιευτούν: διαβάζονται, και είναι αυτά που λέει το ευρετήριο. Σφάλμα: δεν δημοσιεύεται τίποτα."""
    with open(f"{data}/cameras/index.json", encoding="utf-8") as f:
        index = json.load(f)
    for key, e in index["files"].items():
        with open(f"{data}/{e['path']}", "rb") as f:
            b = f.read()
        day, quiet, cams = decode(b)
        if (day[0] * 10000 + day[1] * 100 + day[2], len(cams), len(b)) != (e["v"], e["n"], e["size"]):
            raise SystemExit(f"{e['path']}: το ευρετήριο λέει {e}, το αρχείο έχει έκδοση {day}, {len(cams)} εγγραφές, {len(b)} bytes")
        if key == "world" and not quiet:
            raise SystemExit(f"{e['path']}: χωρίς τα περιγράμματα των χωρών όπου η εφαρμογή σωπαίνει")
        print(f"Εντάξει: {e['path']}, έκδοση {e['v']}, {e['n']} εγγραφές")


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv) > 1 else "data")
