"""
Generate placeholder GeoJSON for Terengganu map visualisation.
Uses approximate bounding polygons per Parlimen — not SPR-exact,
but close enough for a sales prototype.
"""
import json, math
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "app" / "static" / "geo"
OUT.mkdir(exist_ok=True)

# Terengganu rough lat/lng centres per parlimen
PARLIMEN = [
    {"kod": 36, "nama": "BESUT",            "lat": 5.72, "lng": 102.57, "r": 0.32},
    {"kod": 37, "nama": "SETIU",            "lat": 5.39, "lng": 102.68, "r": 0.28},
    {"kod": 38, "nama": "KUALA NERUS",      "lat": 5.32, "lng": 103.06, "r": 0.22},
    {"kod": 39, "nama": "KUALA TERENGGANU","lat": 5.31, "lng": 103.14, "r": 0.16},
    {"kod": 40, "nama": "MARANG",           "lat": 5.20, "lng": 103.22, "r": 0.24},
    {"kod": 41, "nama": "HULU TERENGGANU", "lat": 4.91, "lng": 102.76, "r": 0.55},
    {"kod": 42, "nama": "DUNGUN",           "lat": 4.77, "lng": 103.41, "r": 0.32},
    {"kod": 43, "nama": "KEMAMAN",          "lat": 4.22, "lng": 103.42, "r": 0.42},
]

DUN = [
    # Besut P036
    {"kod": 1,  "nama": "KOTA PUTERA",       "parl": 36, "lat": 5.82, "lng": 102.52, "r": 0.12},
    {"kod": 2,  "nama": "JERTIH",            "parl": 36, "lat": 5.75, "lng": 102.50, "r": 0.12},
    {"kod": 3,  "nama": "HULU BESUT",        "parl": 36, "lat": 5.63, "lng": 102.55, "r": 0.13},
    {"kod": 4,  "nama": "JABI",              "parl": 36, "lat": 5.65, "lng": 102.66, "r": 0.11},
    # Setiu P037
    {"kod": 5,  "nama": "PERMAISURI",        "parl": 37, "lat": 5.43, "lng": 102.62, "r": 0.11},
    {"kod": 6,  "nama": "TELEMONG",          "parl": 37, "lat": 5.36, "lng": 102.65, "r": 0.11},
    {"kod": 7,  "nama": "AYER PUTEH",        "parl": 37, "lat": 5.42, "lng": 102.78, "r": 0.10},
    {"kod": 8,  "nama": "SEBERANG TAKIR",    "parl": 37, "lat": 5.34, "lng": 102.83, "r": 0.10},
    # Kuala Nerus P038
    {"kod": 9,  "nama": "BATU BURUK",        "parl": 38, "lat": 5.37, "lng": 103.08, "r": 0.09},
    {"kod": 10, "nama": "WAKAF MEMPELAM",    "parl": 38, "lat": 5.33, "lng": 103.04, "r": 0.09},
    {"kod": 11, "nama": "KUALA NERUS",       "parl": 38, "lat": 5.29, "lng": 103.10, "r": 0.08},
    {"kod": 12, "nama": "BUKIT TUNGGAL",     "parl": 38, "lat": 5.23, "lng": 103.07, "r": 0.09},
    # Kuala Terengganu P039
    {"kod": 13, "nama": "BANDAR",            "parl": 39, "lat": 5.33, "lng": 103.14, "r": 0.06},
    {"kod": 14, "nama": "LADANG",            "parl": 39, "lat": 5.30, "lng": 103.16, "r": 0.06},
    {"kod": 15, "nama": "DATO NIK",          "parl": 39, "lat": 5.28, "lng": 103.13, "r": 0.06},
    {"kod": 16, "nama": "TEPOH",             "parl": 39, "lat": 5.26, "lng": 103.18, "r": 0.07},
    # Marang P040
    {"kod": 17, "nama": "RU RENDANG",        "parl": 40, "lat": 5.22, "lng": 103.22, "r": 0.09},
    {"kod": 18, "nama": "MARANG",            "parl": 40, "lat": 5.18, "lng": 103.21, "r": 0.09},
    {"kod": 19, "nama": "KETENGAH JAYA",     "parl": 40, "lat": 5.12, "lng": 103.08, "r": 0.13},
    {"kod": 20, "nama": "KEMASIK",           "parl": 40, "lat": 5.05, "lng": 103.09, "r": 0.12},
    # Hulu Terengganu P041
    {"kod": 21, "nama": "AJIL",              "parl": 41, "lat": 5.17, "lng": 102.83, "r": 0.18},
    {"kod": 22, "nama": "SEBERANG JERTIH",   "parl": 41, "lat": 5.00, "lng": 102.76, "r": 0.18},
    {"kod": 23, "nama": "SULUNG",            "parl": 41, "lat": 4.82, "lng": 102.70, "r": 0.18},
    {"kod": 24, "nama": "ULU TERENGGANU",    "parl": 41, "lat": 4.63, "lng": 102.65, "r": 0.22},
    # Dungun P042
    {"kod": 25, "nama": "BUKIT BESI",        "parl": 42, "lat": 4.88, "lng": 103.39, "r": 0.12},
    {"kod": 26, "nama": "DUNGUN",            "parl": 42, "lat": 4.76, "lng": 103.42, "r": 0.11},
    {"kod": 27, "nama": "RASAU",             "parl": 42, "lat": 4.64, "lng": 103.40, "r": 0.11},
    {"kod": 28, "nama": "PAKA",              "parl": 42, "lat": 4.60, "lng": 103.44, "r": 0.10},
    # Kemaman P043
    {"kod": 29, "nama": "KIJAL",             "parl": 43, "lat": 4.41, "lng": 103.51, "r": 0.12},
    {"kod": 30, "nama": "SEMAMBU",           "parl": 43, "lat": 4.27, "lng": 103.45, "r": 0.12},
    {"kod": 31, "nama": "CHUKAI",            "parl": 43, "lat": 4.23, "lng": 103.43, "r": 0.11},
    {"kod": 32, "nama": "AIR PUTIH",         "parl": 43, "lat": 4.06, "lng": 103.38, "r": 0.14},
]


def circle_polygon(lat, lng, radius, n=24):
    coords = []
    for i in range(n + 1):
        angle = 2 * math.pi * i / n
        dlat = radius * math.cos(angle)
        dlng = radius * math.sin(angle) / math.cos(math.radians(lat))
        coords.append([round(lng + dlng, 5), round(lat + dlat, 5)])
    return [coords]


def make_geojson(features):
    return {"type": "FeatureCollection", "features": features}


parl_features = []
for p in PARLIMEN:
    parl_features.append({
        "type": "Feature",
        "properties": {"kod": p["kod"], "nama": p["nama"]},
        "geometry": {"type": "Polygon", "coordinates": circle_polygon(p["lat"], p["lng"], p["r"])}
    })

dun_features = []
for d in DUN:
    dun_features.append({
        "type": "Feature",
        "properties": {"kod": d["kod"], "nama": d["nama"], "parl_kod": d["parl"]},
        "geometry": {"type": "Polygon", "coordinates": circle_polygon(d["lat"], d["lng"], d["r"])}
    })

(OUT / "terengganu_parlimen.geojson").write_text(json.dumps(make_geojson(parl_features), ensure_ascii=False))
(OUT / "terengganu_dun.geojson").write_text(json.dumps(make_geojson(dun_features), ensure_ascii=False))
print(f"Written {len(parl_features)} parlimen + {len(dun_features)} DUN features")
