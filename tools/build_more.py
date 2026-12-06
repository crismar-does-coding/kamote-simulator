"""Regional roads for KamoteSimulator (Luzon, Visayas, Mindanao). Usage: build_more.py <outdir> [probe|build] [ids...]"""
import json, math, os, sys, time
import build_roads as B

MORE = {
    # Luzon
    "nlex": {"name": "NLEX", "re": r"^North Luzon Expressway$", "bbox": "14.65,120.90,14.86,121.02", "region": "luzon"},
    "slex": {"name": "SLEX", "re": r"^South Luzon Expressway$", "bbox": "14.18,121.02,14.40,121.13", "region": "luzon"},
    "aguinaldo": {"name": "Aguinaldo Highway", "re": r"^(Emilio )?Aguinaldo Highway$", "bbox": "14.400,120.925,14.445,120.950", "region": "luzon"},
    "kennon": {"name": "Kennon Road", "re": r"^Kennon Road$", "bbox": "16.20,120.52,16.42,120.62", "region": "luzon"},
    "macarthur": {"name": "MacArthur Highway", "re": r"^MacArthur Highway$", "bbox": "15.125,120.575,15.165,120.600", "region": "luzon"},
    # Visayas
    "osmena": {"name": "Osmeña Boulevard", "re": r"^Osmeña Boulevard$", "bbox": "10.28,123.87,10.34,123.91", "region": "visayas"},
    "bacalso": {"name": "N. Bacalso Avenue", "re": r"^(N\. |Natalio )?Bacalso Avenue$", "bbox": "10.24,123.83,10.31,123.91", "region": "visayas"},
    "lacson": {"name": "Lacson Street", "re": r"^Lacson Street$", "bbox": "10.62,122.93,10.72,122.98", "region": "visayas"},
    "diversion": {"name": "Diversion Road (Iloilo)", "re": r"^.*Aquino.*Avenue$", "bbox": "10.68,122.50,10.78,122.58", "region": "visayas"},
    "realst": {"name": "Real Street (Tacloban)", "re": r"^Real Street$", "bbox": "11.19,124.98,11.26,125.02", "region": "visayas"},
    # Mindanao
    "quimpo": {"name": "Quimpo Boulevard", "re": r"^(E\. )?Quimpo Boulevard$", "bbox": "7.04,125.56,7.10,125.62", "region": "mindanao"},
    "jplaurel": {"name": "J.P. Laurel Avenue", "re": r"^J\. ?P\. Laurel Avenue$", "bbox": "7.05,125.58,7.13,125.64", "region": "mindanao"},
    "mcarthurdvo": {"name": "McArthur Highway (Davao)", "re": r"^(McArthur|MacArthur) Highway$", "bbox": "7.00,125.45,7.08,125.62", "region": "mindanao"},
    "cmrecto_cdo": {"name": "C.M. Recto Avenue (CDO)", "re": r"^(Claro M\. Recto|C\. ?M\. Recto) (Avenue|Highway)$", "bbox": "8.46,124.62,8.50,124.70", "region": "mindanao"},
    "veterans": {"name": "Veterans Avenue", "re": r"^Veterans Avenue$", "bbox": "6.89,122.05,6.95,122.10", "region": "mindanao"},
}

def probe(rid, cfg):
    d = B.q(f'[out:json][timeout:90];way[highway~"^(motorway|trunk|primary|secondary|tertiary)$"][name~"{cfg["re"]}"]({cfg["bbox"]});out geom;')
    ws = [e for e in d["elements"] if "geometry" in e]
    if not ws:
        print(rid, "NONE"); return
    lat0 = ws[0]["geometry"][0]["lat"]; k = 111320
    P = lambda lat, lon: (lon * k * math.cos(math.radians(lat0)), lat * k)
    pts = B.chain(ws, P)
    L = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    print(rid, "ways", len(ws), "chain km", round(L / 1000, 1))

if __name__ == "__main__":
    outdir, mode, ids = sys.argv[1], sys.argv[2], sys.argv[3:] or list(MORE)
    os.makedirs(outdir, exist_ok=True)
    for rid in ids:
        cfg = MORE[rid]
        try:
            if mode == "probe":
                probe(rid, cfg)
            else:
                o = B.build(rid, cfg)
                if o:
                    o["region"] = cfg["region"]
                    json.dump(o, open(os.path.join(outdir, f"{rid}.json"), "w"), separators=(",", ":"))
        except SystemExit as e:
            print(rid, "FAILED", e)
        time.sleep(2)
