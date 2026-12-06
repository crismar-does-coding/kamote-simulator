"""Build road-relative map files for KamoteSimulator from OpenStreetMap (Overpass API).
Data (c) OpenStreetMap contributors, ODbL. Output: <out>/<id>.json"""
import heapq, json, math, os, random, re, sys, time, urllib.parse, urllib.request
import numpy as np
from scipy.spatial import cKDTree

BBOX = "14.33,120.90,14.80,121.17"  # Metro Manila
ROADS = {
    # extra roads are added by build_more.py

    "commonwealth": {"name": "Commonwealth Avenue", "re": r"^Commonwealth Avenue$"},
    "roxas": {"name": "Roxas Boulevard", "re": r"^Roxas Boulevard$"},
    "c5": {"name": "C-5", "re": r"^(Carlos P\. Garcia Avenue|C-5 Road|C\. P\. Garcia Avenue|Eulogio Rodriguez Jr\. Avenue|E\. Rodriguez Jr\. Avenue|C5 Road|Circumferential Road 5)$"},
    "ortigas": {"name": "Ortigas Avenue", "re": r"^Ortigas Avenue$"},
}
EPS = ["https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
STEP = 5.0


_LAST=[0]
def q(ql):
    for attempt in range(14):
        w=25-(time.time()-_LAST[0])
        if w>0: time.sleep(w)
        _LAST[0]=time.time()
        ep = EPS[attempt % len(EPS)]
        try:
            req = urllib.request.Request(ep, data=urllib.parse.urlencode({"data": ql}).encode(),
                                         headers={"User-Agent": "KamoteSimulator-map-builder/1.0"})
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.loads(r.read())
        except Exception as e:
            print("overpass retry", ep, e, file=sys.stderr)
            time.sleep(60)
    raise SystemExit("overpass failed")


def chain(ways, P):
    adj, pos = {}, {}
    for w in ways:
        ns, g = w["nodes"], w["geometry"]
        for i, n in enumerate(ns):
            pos[n] = P(g[i]["lat"], g[i]["lon"])
        for a, b in zip(ns, ns[1:]):
            d = math.dist(pos[a], pos[b])
            adj.setdefault(a, []).append((b, d))
            adj.setdefault(b, []).append((a, d))

    def far(src):
        dist, prev, h = {src: 0}, {}, [(0, src)]
        while h:
            d, u = heapq.heappop(h)
            if d > dist[u]:
                continue
            for v, w in adj[u]:
                nd = d + w
                if nd < dist.get(v, 1e18):
                    dist[v] = nd; prev[v] = u; heapq.heappush(h, (nd, v))
        return max(dist, key=dist.get), dist, prev

    best, seen = None, set()
    for n in adj:
        if n in seen:
            continue
        _, dist, _ = far(n)
        seen |= set(dist)
        tot = sum(1 for _ in dist)
        if best is None or tot > best[0]:
            best = (tot, n)
    a, _, _ = far(best[1])
    b, dist, prev = far(a)
    path = [b]
    while path[-1] != a:
        path.append(prev[path[-1]])
    return np.array([pos[n] for n in path[::-1]])


def resample(pts, step=STEP):
    seg = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    s = np.arange(0, seg[-1], step)
    return np.c_[np.interp(s, seg, pts[:, 0]), np.interp(s, seg, pts[:, 1])]


def smooth(pts, win):
    k = np.ones(win) / win
    out = pts.copy()
    for d in range(2):
        pad = np.r_[np.full(win, pts[0, d]), pts[:, d], np.full(win, pts[-1, d])]
        out[:, d] = np.convolve(pad, k, mode="same")[win:-win]
    return out


def build(rid, cfg):
    rx = cfg["re"]
    base = q(f"""[out:json][timeout:120];
way[highway~"^(motorway|trunk|primary|secondary|tertiary)$"][name~"{rx}"]({cfg.get("bbox",BBOX)});
out geom;""")
    seen = {("way", e["id"]) for e in base["elements"]}
    allel = list(base["elements"])
    # tile the road's bounding area into small boxes (cheap bbox queries), then keep only what is near the road
    rpts = [(g["lat"], g["lon"]) for e in base["elements"] if "geometry" in e for g in e["geometry"]]
    T = 0.012
    tiles = sorted({(math.floor(la / T), math.floor(lo / T)) for la, lo in rpts})
    tiles = sorted({(a + da, b + db) for a, b in tiles for da in (-1, 0, 1) for db in (-1, 0, 1)
                    if any(abs(la - (a + da + .5) * T) < T * 0.75 + 0.0045 and abs(lo - (b + db + .5) * T) < T * 0.75 + 0.0045 for la, lo in rpts)})
    print(rid, "tiles", len(tiles), file=sys.stderr)
    for k, (a, b) in enumerate(tiles):
        bb = f"{a*T:.5f},{b*T:.5f},{(a+1)*T:.5f},{(b+1)*T:.5f}"
        part = q(f"[out:json][timeout:90];(way[building]({bb});node[highway=traffic_signals]({bb});node[railway=station][name]({bb}););out geom;")
        for e in part["elements"]:
            key = (e["type"], e["id"])
            if key not in seen:
                seen.add(key); allel.append(e)
    la = [p[0] for p in rpts]; lo = [p[1] for p in rpts]
    BB = f"{min(la)-.003:.5f},{min(lo)-.003:.5f},{max(la)+.003:.5f},{max(lo)+.003:.5f}"
    part = q(f'[out:json][timeout:90];(way[highway~"^(trunk|primary|secondary|tertiary)$"][name]({BB});way[bridge][highway]({BB}););out geom;')
    for e in part["elements"]:
        key = (e["type"], e["id"])
        if key not in seen:
            seen.add(key); allel.append(e)
    # distance filter (meters) like the old around() queries
    lat0r = sum(p[0] for p in rpts) / len(rpts); kx = 111320 * math.cos(math.radians(lat0r))
    rxy = np.array([((lo) * kx, la * 111320) for la, lo in rpts]); rtree = cKDTree(rxy)
    def near(e, r):
        pts = [(g["lon"] * kx, g["lat"] * 111320) for g in e["geometry"]] if "geometry" in e else [(e["lon"] * kx, e["lat"] * 111320)] if "lat" in e else []
        return bool(pts) and min(rtree.query(pts)[0]) <= r
    keep = []; baseids = {x["id"] for x in base["elements"]}
    for e in allel:
        t = e.get("tags", {})
        if e["type"] == "way" and e["id"] in baseids: keep.append(e); continue
        if "building" in t: r = 170
        elif t.get("highway") == "traffic_signals": r = 30
        elif t.get("railway") == "station": r = 450
        elif "bridge" in t: r = 20
        else: r = 25
        if near(e, r): keep.append(e)
    allel = keep
    data = {"elements": allel}
    els = data["elements"]
    roads = [e for e in els if e["type"] == "way" and "geometry" in e and e.get("tags", {}).get("highway") in ("motorway", "trunk", "primary", "secondary", "tertiary")
             and re.match(rx, e["tags"].get("name", ""))]
    if not roads:
        print("no road", rid); return None
    n = sum(len(w["geometry"]) for w in roads)
    lat0 = sum(g["lat"] for w in roads for g in w["geometry"]) / n
    k = 111320.0
    P = lambda lat, lon: (lon * k * math.cos(math.radians(lat0)), lat * k)
    pts = smooth(resample(smooth(resample(chain(roads, P)), 15)), 9)
    d = np.diff(pts, axis=0); d = np.r_[d, d[-1:]]; d /= np.linalg.norm(d, axis=1)[:, None]
    L = float(len(pts) - 1) * STEP
    tree = cKDTree(pts)

    def rel(lat, lon):
        p = np.array(P(lat, lon)); _, i = tree.query(p); v = p - pts[i]
        return float(d[i][1] * v[0] - d[i][0] * v[1]), i * STEP + float(v @ d[i])

    ids = {e["id"] for e in roads}
    B = []
    for e in els:
        if e["type"] != "way" or "building" not in e.get("tags", {}) or "geometry" not in e:
            continue
        t = e["tags"]; g = e["geometry"]
        if len(g) > 3 and g[0] == g[-1]:
            g = g[:-1]
        f = []
        for p in g:
            x, s = rel(p["lat"], p["lon"]); f += [round(x, 1), round(s, 1)]
        if len(f) < 6:
            continue
        xs, ss = f[0::2], f[1::2]
        if min(ss) < -40 or max(ss) > L + 40 or max(ss) - min(ss) > 400 or max(xs) - min(xs) > 400:
            continue
        right = sum(xs) / len(xs) > 0
        sh = (12.5 - min(xs)) if right and min(xs) < 12.5 else (-34 - max(xs)) if (not right and max(xs) > -34) else 0
        if abs(sh) > 25:
            continue
        f = [round(v + sh, 1) if i % 2 == 0 else v for i, v in enumerate(f)]
        h = None
        try: h = float(str(t.get("height", "")).split()[0])
        except Exception: pass
        if not h:
            try: h = float(t.get("building:levels")) * 3.2
            except Exception: h = None
        bt = t.get("building", "yes")
        if not h:
            h = {"house": 6, "residential": 8, "apartments": 15, "commercial": 11, "retail": 8, "industrial": 9, "warehouse": 9,
                 "church": 14, "school": 10, "hospital": 18}.get(bt, random.choice([6, 7, 8, 9, 10, 12]))
        h = max(4.0, min(250.0, h))
        kind = ("glass" if h >= 45 else "office" if h >= 24 else "condo" if h >= 14
                else "old" if bt in ("commercial", "retail", "industrial", "warehouse", "yes") and random.random() < .55
                else random.choice(["pink", "mint", "old"]))
        B.append([kind, round(h, 1), t.get("name", ""), f])

    lights = sorted(round(rel(e["lat"], e["lon"])[1] / 10) * 10 for e in els
                    if e["type"] == "node" and e.get("tags", {}).get("highway") == "traffic_signals")
    ded = []
    for s in lights:
        if 80 < s < L - 80 and (not ded or s - ded[-1] > 150):
            ded.append(s)

    st = []
    for e in els:
        if e["type"] == "node" and e.get("tags", {}).get("railway") == "station":
            x, s = rel(e["lat"], e["lon"])
            if 0 < s < L and abs(x) < 450:
                st.append([round(s, 1), re.sub(r"\s+Station$", "", e["tags"]["name"])])
    cross = []
    for e in els:
        if e["type"] != "way" or e["id"] in ids or "geometry" not in e:
            continue
        t = e.get("tags", {}); nm = t.get("name", "")
        if not nm or re.match(rx, nm) or t.get("bridge") or t.get("highway") not in ("trunk", "primary", "secondary", "tertiary"):
            continue
        bd, bs = 1e9, None
        for p in e["geometry"]:
            x, s = rel(p["lat"], p["lon"])
            if abs(x) < bd:
                bd, bs = abs(x), s
        if bd < 25 and 30 < bs < L - 30:
            cross.append([round(bs, 1), nm, t.get("highway")])
    cross.sort()
    exits = []
    for s, nm, hw in cross:
        if (not exits or s - exits[-1][0] > 220) and all(nm != e2[1] for e2 in exits[-3:]):
            exits.append([s, nm])
    if len(st) < 3:
        st = [[s, nm] for s, nm, hw in cross if hw in ("trunk", "primary", "secondary")]
    st.sort(); st2 = []
    for s, nm in st:
        if not st2 or (nm != st2[-1][1] and s - st2[-1][0] > 700):
            st2.append([s, nm])
    if not st2:
        st2 = [[s, nm] for s, nm in exits[::4]]

    bridges = []
    for e in els:
        if e["type"] != "way" or e["id"] in ids or not e.get("tags", {}).get("bridge") or "geometry" not in e:
            continue
        if re.match(rx, e["tags"].get("name", "")) or e["tags"].get("highway") in ("footway", "path", "steps", "pedestrian", "cycleway"):
            continue
        g = e["geometry"]
        for a, b in zip(g, g[1:]):
            xa, sa = rel(a["lat"], a["lon"]); xb, sb = rel(b["lat"], b["lon"])
            if xa * xb < 0 and abs(sa - sb) < 80:
                s = sa + (sb - sa) * (abs(xa) / (abs(xa) + abs(xb)))
                if 30 < s < L - 30 and all(abs(s - q2) > 80 for q2 in bridges):
                    bridges.append(round(s, 1))
    bridges.sort()
    sp = pts[::max(1, len(pts) // 45)].copy(); sp[:, 1] *= -1
    mn, mx = sp.min(0), sp.max(0); sz = float((mx - mn).max()) or 1; c = (mn + mx) / 2
    shape = "M" + " L".join(f"{50 + (p[0] - c[0]) / sz * 80:.1f},{50 + (p[1] - c[1]) / sz * 80:.1f}" for p in sp)
    out = {"shape": shape, "L": round(L), "name": cfg["name"], "src": "© OpenStreetMap contributors (ODbL)", "mrt": False,
           "stations": st2, "exits": exits, "bridges": bridges, "rail": [], "lights": ded, "b": B}
    print(rid, "L", round(L), "buildings", len(B), "lights", len(ded), "stations", len(st2), "exits", len(exits), "bridges", len(bridges))
    return out


if __name__ == "__main__":
    random.seed(7)
    outdir = sys.argv[1]
    os.makedirs(outdir, exist_ok=True)
    for rid in sys.argv[2:] or list(ROADS):
        o = build(rid, ROADS[rid])
        if o:
            json.dump(o, open(os.path.join(outdir, f"{rid}.json"), "w"), separators=(",", ":"))
        time.sleep(3)
