"""Τα πρατήρια καυσίμων της Ελλάδας από το OpenStreetMap (Overpass), για τους offline χάρτες.

Κάθε φορά κατεβαίνει ολόκληρη η λίστα από την αρχή: ένα πρατήριο που έκλεισε (σβήστηκε ή σημειώθηκε
εκτός λειτουργίας στο OpenStreetMap) φεύγει, ένα καινούριο μπαίνει. Ο φύλακας: αν η νέα λίστα έχει
απότομα πολύ λιγότερα πρατήρια (πάνω από 15%), μάλλον η λήψη ήταν ελλιπής: δεν αλλάζει τίποτα και
γράφεται στο fuel-problems.txt.
"""
import datetime
import json
import os
import socket
import sys
import time
import urllib.parse
import urllib.request

FILE = "data/fuel_stations/fuel_stations_gr.json"
AREA = {"s": 34.7, "w": 19.3, "n": 41.8, "e": 29.7}  # η Ελλάδα με τα νησιά της
ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
UA = "dashtrion-data fuel stations (+https://github.com/DashTrionX-CarLauncher/dashtrion-data)"
MAX_DROP = 0.15
MIN_COUNT = 1000


# Οι runners του GitHub δεν φτάνουν πάντα το Overpass μέσω IPv6 ("Network is unreachable"): μόνο IPv4.
_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = lambda host, port, family=0, *a, **k: _getaddrinfo(host, port, socket.AF_INET, *a, **k)


def query():
    local = os.environ.get("FUEL_TEST_FILE")  # for testing: an Overpass answer already downloaded
    if local:
        with open(local, encoding="utf-8") as f:
            return json.load(f), local
    b =f"{AREA['s']},{AREA['w']},{AREA['n']},{AREA['e']}"
    q = f'[out:json][timeout:240];(node["amenity"="fuel"]({b});way["amenity"="fuel"]({b}););out center tags;'
    body = urllib.parse.urlencode({"data": q}).encode()
    last = None
    for attempt in range(4):
        for ep in ENDPOINTS:
            try:
                req = urllib.request.Request(ep, data=body, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=300) as r:
                    raw = r.read()
                if not raw.lstrip().startswith(b"{"):
                    raise ValueError("απάντηση που δεν είναι δεδομένα (ο server είναι φορτωμένος)")
                data = json.loads(raw)
                if data.get("remark"):  # Overpass γράφει εδώ όταν η αναζήτηση κόπηκε στη μέση
                    raise ValueError(f"ελλιπής απάντηση: {data['remark'][:120]}")
                return data, ep
            except Exception as e:
                last = f"{ep}: {e}"
                print("αποτυχία", last)
        if attempt < 3:
            time.sleep(120 * (attempt + 1))
    raise RuntimeError(last)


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


def stations(data):
    out = []
    for el in data.get("elements", []):
        t = el.get("tags", {})
        if t.get("access") in ("private", "no"):
            continue  # δεξαμενές εταιρειών, αμαξοστάσια: όχι για το κοινό
        lat = el.get("lat", el.get("center", {}).get("lat"))
        lon = el.get("lon", el.get("center", {}).get("lon"))
        if lat is None or lon is None:
            continue
        name = (t.get("name:el") or t.get("name") or "").strip()
        brand = (t.get("brand") or t.get("operator") or "").strip()
        fuels = "|".join(code for code, keys in FUELS if any(t.get(k) == "yes" for k in keys))
        hours = (t.get("opening_hours") or "").strip()[:80]
        out.append([round(lat, 6), round(lon, 6), name, brand, fuels, hours])
    out.sort()
    return out


def main():
    old = None
    if os.path.exists(FILE):
        with open(FILE, encoding="utf-8") as f:
            old = json.load(f)
    try:
        data, ep = query()
    except Exception as e:
        problem(f"Η λήψη από το OpenStreetMap απέτυχε: {e}")
        return
    new = stations(data)
    prev = old.get("stations", []) if old else []
    if len(new) < MIN_COUNT:
        problem(f"Πολύ λίγα πρατήρια ({len(new)}): η λήψη μάλλον ήταν ελλιπής")
        return
    if prev and len(new) < len(prev) * (1 - MAX_DROP):
        problem(f"Απότομη μείωση πρατηρίων: {len(prev)} → {len(new)}")
        return
    if new == prev:
        print(f"Καμία αλλαγή ({len(new)} πρατήρια)")
        return
    a, b = set(map(tuple, prev)), set(map(tuple, new))
    out = {
        "version": (old.get("version", 0) if old else 0) + 1,
        "updated": datetime.date.today().isoformat(),
        "source": "© OpenStreetMap contributors, ODbL (amenity=fuel)",
        "area": AREA,
        "fields": ["lat", "lon", "name", "brand", "fuels", "hours"],
        "fuel_codes": [c for c, _ in FUELS],
        "stations": new,
    }
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print(f"{len(new)} πρατήρια (από {ep}): +{len(b - a)} νέα ή μετακινημένα, -{len(a - b)} που έφυγαν, version {out['version']}")


def problem(msg):
    print(msg)
    with open("fuel-problems.txt", "w", encoding="utf-8") as f:
        f.write(f"- {msg}\n")


if __name__ == "__main__":
    main()
    sys.exit(0)
