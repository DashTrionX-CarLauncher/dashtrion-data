"""Μετωπικοί σταθμοί διοδίων: ένα σημείο και στο απέναντι ρεύμα του αυτοκινητόδρομου.

Στο OpenStreetMap πολλοί μετωπικοί σταθμοί είναι ένα μόνο σημείο (barrier=toll_booth) πάνω στο ένα
ρεύμα. Ο οδηγός όμως πληρώνει και στις δύο κατευθύνσεις: χωρίς σημείο στο άλλο ρεύμα, μια διαδρομή
προς την αντίθετη κατεύθυνση περνά δεκάδες μέτρα μακριά από το σημείο και ο σταθμός δεν μετράει.

Για κάθε μετωπικό σταθμό με ένα σημείο, βρίσκει τους δρόμους highway=motorway (ή trunk) σε 150 m,
και όπου ένας δεν περνά από το σημείο, προσθέτει την προβολή του σημείου πάνω του (20..150 m μακριά).
Γράφει το αρχείο μόνο όταν κάτι αλλάζει, και ανεβάζει την έκδοση.

    python tools/frontal_sides.py            (γράφει)
    python tools/frontal_sides.py --dry-run  (μόνο δείχνει)
"""
import datetime
import json
import math
import socket
import sys
import time
import urllib.parse
import urllib.request

FILE = "data/tolls/tolls_gr.json"
ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
UA = "dashtrion-data toll sides (+https://github.com/DashTrionX-CarLauncher/dashtrion-data)"
NEAR, FAR = 20.0, 150.0

_gai = socket.getaddrinfo
socket.getaddrinfo = lambda host, port, family=0, *a, **k: _gai(host, port, socket.AF_INET, *a, **k)


def overpass(q):
    body = urllib.parse.urlencode({"data": q}).encode()
    last = None
    for attempt in range(3):
        for ep in ENDPOINTS:
            try:
                req = urllib.request.Request(ep, data=body, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=120) as r:
                    raw = r.read()
                if not raw.lstrip().startswith(b"{"):
                    raise ValueError("όχι δεδομένα")
                return json.loads(raw)
            except Exception as e:
                last = f"{ep}: {e}"
                print("αποτυχία", last)
        time.sleep(20 * (attempt + 1))
    raise RuntimeError(last)


def metres(a, b):
    k = math.cos(math.radians(a[0])) * 111320.0
    return math.hypot((a[0] - b[0]) * 110574.0, (a[1] - b[1]) * k)


def project(p, a, b):
    """The point of segment a-b nearest to p (flat, fine over a few hundred metres)."""
    k = math.cos(math.radians(p[0]))
    ax, ay, bx, by, px, py = a[1] * k, a[0], b[1] * k, b[0], p[1] * k, p[0]
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return [ay + t * dy, (ax + t * dx) / k]


def main():
    dry = "--dry-run" in sys.argv
    with open(FILE, encoding="utf-8") as f:
        data = json.load(f)
    changed = 0
    for st in data["stations"]:
        if not st["n"].startswith("Μετωπικ") or len(st["pts"]) != 1:
            continue
        p = st["pts"][0]
        q = (f'[out:json][timeout:60];way(around:{FAR:.0f},{p[0]},{p[1]})'
             f'["highway"~"^(motorway|trunk)$"];out geom;')
        ways = overpass(q)["elements"]
        time.sleep(2)
        added = []
        for w in ways:
            g = [[n["lat"], n["lon"]] for n in w.get("geometry", [])]
            if len(g) < 2:
                continue
            best = None
            for a, b in zip(g, g[1:]):
                c = project(p, a, b)
                d = metres(p, c)
                if best is None or d < best[0]:
                    best = (d, c)
            d, c = best
            # the way the booth is on (or one meeting it there) is too near; another carriageway
            # farther than a plaza's width is another road
            if NEAR <= d <= FAR and all(metres(c, x) > 25 for x in st["pts"] + added):
                added.append([round(c[0], 6), round(c[1], 6)])
        if added:
            print(f"{st['n']}: +{len(added)} σημείο(α) {added}")
            st["pts"].extend(added)
            changed += 1
        else:
            print(f"{st['n']}: χωρίς άλλο ρεύμα σε {FAR:.0f} m")
    if not changed:
        print("τίποτα δεν άλλαξε")
        return
    if dry:
        print("(--dry-run: δεν γράφτηκε)")
        return
    data["version"] = int(data["version"]) + 1
    data["updated"] = datetime.date.today().isoformat()
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"γράφτηκε: έκδοση {data['version']}, {changed} σταθμοί")


if __name__ == "__main__":
    main()
