"""Premier Lig eksik oyuncuları (sakat / cezalı / şüpheli) -> takım gücü çarpanları.

Kaynak: Fantasy Premier League'in açık verisi (anahtar gerekmez).
Kullanım: python3 model/absences.py out/ratings.json

ratings.json'da E0 liginin altına "absent" eklenir:
  absent[takım] = {"date": sıradaki maç, "n": eksik sayısı, "q": şüpheli sayısı, "st": ilk 11 oyuncusu eksik,
                   "att": hücum çarpanı (<1), "def": yenilen gol çarpanı (>1), "names": [önemli eksikler], "ok": True}
"""
import os, sys, json, urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from build_ratings import match_team  # noqa: E402

FPL = "https://fantasy.premierleague.com/api/"
ALIAS = {"spurs": "Tottenham", "man utd": "Man United", "nott'm forest": "Nott'm Forest", "man city": "Man City"}
POS = {1: "Goalkeeper", 2: "Defender", 3: "Midfielder", 4: "Attacker"}
POS_ATT = {"Attacker": 1.0, "Midfielder": 0.6, "Defender": 0.15, "Goalkeeper": 0.0}
POS_DEF = {"Goalkeeper": 0.07, "Defender": 0.035, "Midfielder": 0.02, "Attacker": 0.005}
CAP_ATT, CAP_DEF = 0.15, 0.15


def get(path):
    req = urllib.request.Request(FPL + path, headers={"User-Agent": "Mozilla/5.0"})
    return json.loads(urllib.request.urlopen(req, timeout=40).read())


def weight(p):
    """Oynayamama ağırlığı: 1 = kesin yok, 0.5 = yarı yarıya, 0 = oynar."""
    st, ch = p.get("status"), p.get("chance_of_playing_next_round")
    if st in ("u", "n"):          # takımdan ayrıldı / kiralık: zaten kadroda değil
        return None
    if ch is None:
        return 1.0 if st in ("i", "s") else 0.0
    return round(1 - ch / 100, 2)


def impact(missing, stats):
    tot_min = sum(r[2] for r in stats) or 1
    tot_gc = sum(r[3] + 0.5 * r[4] for r in stats) or 1
    att = dfn = 0.0
    st, imp = 0, []
    for r, w in missing:
        if r[2] <= 0:
            continue
        slot = min(1.0, r[2] * 11 / tot_min)          # 1 = her maçı tam oynayan oyuncu
        gc = (r[3] + 0.5 * r[4]) / tot_gc              # takımın gol katkısındaki payı
        a = w * (0.4 * gc + 0.04 * slot * POS_ATT[r[1]])
        d = w * slot * POS_DEF[r[1]]
        att += a; dfn += d
        if slot >= 0.5 and w >= 0.75:
            st += 1
        imp.append((a + d, r[0]))
    imp.sort(reverse=True)
    return round(1 - min(att, CAP_ATT), 3), round(1 + min(dfn, CAP_DEF), 3), st, [n for v, n in imp if v >= 0.01][:5]


def main():
    rp = sys.argv[1]
    res = json.load(open(rp, encoding="utf-8"))
    L = res["leagues"].get("E0")
    if not L:
        print("E0 yok"); return
    b = get("bootstrap-static/")
    import datetime as dt
    # Başlamış ama bitmemiş maçlar da dahil (son 3 saat): maç günü eksikler kaybolmasın
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    fx = [f for f in get("fixtures/") if (f.get("kickoff_time") or "") >= since]
    nxt = {}
    for f in sorted(fx, key=lambda f: f.get("kickoff_time") or "9"):
        for t in (f["team_h"], f["team_a"]):
            if f.get("kickoff_time"):
                nxt.setdefault(t, f["kickoff_time"])
    players = {}
    for p in b["elements"]:
        players.setdefault(p["team"], []).append(p)
    absent = {}
    for t in b["teams"]:
        nm = t["name"]
        team = ALIAS.get(nm.lower()) if ALIAS.get(nm.lower()) in L["teams"] else match_team([nm], L["teams"])
        if not team:
            print(f"  eşleşmedi: {nm}"); continue
        ps = players.get(t["id"], [])
        stats = [[p["web_name"], POS.get(p["element_type"], "Midfielder"), p.get("minutes") or 0,
                  p.get("goals_scored") or 0, p.get("assists") or 0] for p in ps]
        miss = []
        for p, r in zip(ps, stats):
            w = weight(p)
            if w:
                miss.append((r, w))
        if not miss:
            continue
        a, d, s, names = impact(miss, stats)
        absent[team] = {"date": nxt.get(t["id"], ""), "n": sum(1 for _, w in miss if w >= 0.75),
                        "q": sum(1 for _, w in miss if w < 0.75), "st": s, "att": a, "def": d, "names": names, "ok": True}
        print(f"  {team}: {absent[team]['n']} eksik, {absent[team]['q']} şüpheli, ilk 11'den {s}, hücum x{a}, savunma x{d} {names}")
    L["absent"] = absent
    json.dump(res, open(rp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"Premier Lig: {len(absent)} takımda eksik var")


if __name__ == "__main__":
    main()
