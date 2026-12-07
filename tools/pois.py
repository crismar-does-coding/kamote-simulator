"""Add real shops/restaurants (OSM POIs) to KamoteSimulator road files.
Rebuilds each road's centerline exactly like build_roads.build(), projects POIs to (x, s),
validates the projection against named buildings already in the file, then writes d["pois"].
Data (c) OpenStreetMap contributors, ODbL.  Usage: pois.py <roads_dir> <id> [<id> ...]"""
import json, math, os, re, sys
import numpy as np
from scipy.spatial import cKDTree
import build_roads as B
import build_more as BM

CFG = dict(B.ROADS)
CFG.update(BM.MORE)
CFG.update({
    "edsa": {"name": "EDSA", "re": r"^(EDSA|Epifanio de los Santos Avenue)$"},
    "ayala": {"name": "Ayala Avenue", "re": r"^Ayala Avenue$", "bbox": "14.54,121.00,14.57,121.04"},
    "buendia": {"name": "Gil Puyat", "re": r"^(Senator Gil J\. Puyat Avenue|Gil Puyat Avenue|Buendia Avenue)$"},
    "bgc": {"name": "5th Avenue", "re": r"^5th Avenue$", "bbox": "14.53,121.03,14.57,121.07"},
})

CAT = [  # (category, OSM tag test)
    ("fuel", lambda t: t.get("amenity") == "fuel"),
    ("bank", lambda t: t.get("amenity") in ("bank", "bureau_de_change") or t.get("shop") == "money_lender"),
    ("pharmacy", lambda t: t.get("amenity") == "pharmacy" or t.get("shop") in ("chemist", "medical_supply")),
    ("coffee", lambda t: t.get("amenity") == "cafe" or t.get("cuisine", "").startswith("coffee")),
    ("food", lambda t: t.get("amenity") in ("restaurant", "fast_food", "food_court", "ice_cream") or t.get("shop") in ("bakery", "pastry")),
    ("conv", lambda t: t.get("shop") in ("convenience", "supermarket", "general", "department_store", "variety_store", "mall")),
    ("shop", lambda t: "shop" in t),
    ("pawn", lambda t: t.get("shop") == "pawnbroker"),
]


def cat_of(t):
    if t.get("shop") == "pawnbroker":
        return "pawn"
    for c, f in CAT:
        if f(t):
            return c
    return None


def centerline(cfg):
    rx = cfg["re"]
    base = B.q(f'[out:json][timeout:120];way[highway~"^(motorway|trunk|primary|secondary|tertiary)$"][name~"{rx}"]({cfg.get("bbox", B.BBOX)});out geom;')
    roads = [e for e in base["elements"] if e["type"] == "way" and "geometry" in e and re.match(rx, e.get("tags", {}).get("name", ""))]
    if not roads:
        return None
    n = sum(len(w["geometry"]) for w in roads)
    lat0 = sum(g["lat"] for w in roads for g in w["geometry"]) / n
    k = 111320.0
    P = lambda lat, lon: (lon * k * math.cos(math.radians(lat0)), lat * k)
    pts = B.smooth(B.resample(B.smooth(B.resample(B.chain(roads, P)), 15)), 9)
    d = np.diff(pts, axis=0); d = np.r_[d, d[-1:]]; d /= np.linalg.norm(d, axis=1)[:, None]
    tree = cKDTree(pts)
    L = float(len(pts) - 1) * B.STEP

    def rel(lat, lon):
        p = np.array(P(lat, lon)); _, i = tree.query(p); v = p - pts[i]
        return float(d[i][1] * v[0] - d[i][0] * v[1]), i * B.STEP + float(v @ d[i])
    ll = [(g["lat"], g["lon"]) for w in roads for g in w["geometry"]]
    return rel, L, ll


def run(rdir, rid):
    path = os.path.join(rdir, "../edsa-osm.json") if rid == "edsa" else os.path.join(rdir, rid + ".json")
    D = json.load(open(path))
    c = centerline(CFG[rid])
    if not c:
        print(rid, "no centerline"); return
    rel, L, ll = c
    print(rid, "L file", D["L"], "rebuilt", round(L), file=sys.stderr)
    la = [p[0] for p in ll]; lo = [p[1] for p in ll]
    S = 0.03
    tiles = sorted({(math.floor(a / S), math.floor(b / S)) for a, b in ll})
    els = []
    for a, b in tiles:
        bb = f"{a*S-.002:.5f},{b*S-.002:.5f},{(a+1)*S+.002:.5f},{(b+1)*S+.002:.5f}"
        r = B.q(f'[out:json][timeout:90];(nwr[shop][name]({bb});nwr[amenity~"^(restaurant|fast_food|cafe|bank|pharmacy|fuel|food_court|ice_cream|bureau_de_change)$"][name]({bb});way[building][name]({bb}););out center tags;')
        els += r["elements"]
    # validate against named buildings already in the file
    named = {}
    for kind, h, nm, f in D["b"]:
        if nm:
            named.setdefault(nm, (sum(f[0::2]) / len(f[0::2]), sum(f[1::2]) / len(f[1::2])))
    err, errf, dss, snew = [], [], [], []; PW = [None]
    for e in els:
        t = e.get("tags", {}); nm = t.get("name")
        if "building" in t and nm in named:
            lat, lon = (e["center"]["lat"], e["center"]["lon"]) if "center" in e else (e.get("lat"), e.get("lon"))
            x, s = rel(lat, lon); X, Sx = named[nm]
            err.append(math.hypot(x - X, s - Sx)); errf.append(math.hypot(-x - X, (D["L"] - s) - Sx)); dss.append((s - Sx, x - X)); snew.append(s)
    flip = False
    if err:
        me, mf = float(np.median(err)), float(np.median(errf))
        print(rid, "check: named", len(err), "median err", round(me, 1), "flipped", round(mf, 1), file=sys.stderr)
        if mf < me:
            flip = True; me = mf
        if me > 25 and not flip and len(dss) >= 12:
            # piecewise alignment: per-section median offset between rebuilt s and file s, anchored on named buildings
            P = sorted((sn - a, a) for (a, b), sn in zip(dss, snew) if abs(b) < 15)
            bins = {}
            for sf, dlt in P:
                bins.setdefault(int(sf // 400), []).append(dlt)
            knots = sorted((k * 400 + 200, float(np.median(v))) for k, v in bins.items() if len(v) >= 3)
            if len(knots) >= 2:
                kx = np.array([k[0] for k in knots]); ky = np.array([k[1] for k in knots])
                pw = lambda sv: float(np.interp(sv, kx + ky, ky))
                res = [abs((sn - pw(sn)) - (sn - a)) for (a, b), sn in zip(dss, snew) if abs(b) < 15]
                me = float(np.median(res)); PW[0] = pw
                print(rid, "piecewise alignment, knots", len(knots), "residual", round(me, 1), file=sys.stderr)
        if me > 25:
            print(rid, "SKIP: projection does not match file"); return
    elif abs(L - D["L"]) > 0.03 * D["L"]:
        print(rid, "SKIP: length mismatch and nothing to check"); return
    seen, pois = set(), []
    for e in els:
        t = e.get("tags", {}); nm = t.get("name", "").strip(); c2 = cat_of(t)
        if not nm or not c2 or "building" in t and not ("shop" in t or "amenity" in t):
            continue
        lat, lon = (e["center"]["lat"], e["center"]["lon"]) if "center" in e else (e.get("lat"), e.get("lon"))
        if lat is None:
            continue
        x, s = rel(lat, lon)
        if flip:
            x, s = -x, D["L"] - s
        if PW[0]: s = s - PW[0](s)
        if not (20 < s < D["L"] - 20) or abs(x) > 70:
            continue
        key = (nm.lower(), round(s / 25))
        if key in seen:
            continue
        seen.add(key); pois.append([round(x, 1), round(s, 1), nm[:28], c2])
    pois.sort(key=lambda p: p[1])
    D["pois"] = pois
    json.dump(D, open(path, "w"), separators=(",", ":"))
    from collections import Counter
    print(rid, "pois", len(pois), dict(Counter(p[3] for p in pois)))


if __name__ == "__main__":
    for rid in sys.argv[2:]:
        try:
            run(sys.argv[1], rid)
        except SystemExit as ex:
            print(rid, "FAILED", ex)
        sys.stdout.flush()
