"""Eksik oyuncular (sakat / cezalı) -> takım gücü çarpanları.

Kaynak: API-Football (ücretsiz plan, günde 100 istek). Anahtar GitHub gizli değişkeni APIFOOTBALL_KEY.
Kullanım: python3 model/absences.py out/ratings.json cache/oyuncular.json

ratings.json'daki her ligin altına "absent" eklenir:
  absent[takım] = {"date": maç tarihi, "n": eksik sayısı, "st": ilk 11 oyuncusu sayısı,
                   "att": hücum çarpanı (<1), "def": yenilen gol çarpanı (>1), "names": [önemli eksikler]}
Oyuncu istatistikleri (dakika, gol, asist) takım takım önbellekte tutulur, haftada bir yenilenir.
"""
import os, sys, json, time, datetime as dt, urllib.request, urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
from build_ratings import match_team  # noqa: E402

KEY = os.environ.get("APIFOOTBALL_KEY", "").strip()
BASE = "https://v3.football.api-sports.io"
LIGS = {"E0": 39, "E1": 40, "T1": 203, "I1": 135, "SP1": 140, "F1": 61}
MAX_PER_RUN = 45          # günde 2 planlı çalışma + birkaç ekstra = 100 sınırının altında
STALE_DAYS = 7            # oyuncu istatistikleri en fazla bu kadar eski olsun
CAP_ATT, CAP_DEF = 0.15, 0.15
used = 0


def get(path, **q):
    global used
    used += 1
    url = BASE + path + "?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"x-apisports-key": KEY})
    j = json.loads(urllib.request.urlopen(req, timeout=40).read())
    time.sleep(6.5)  # dakikada 10 istek sınırı
    err = j.get("errors")
    if err:
        raise RuntimeError(f"{path} {q}: {err}")
    return j


def season(today):
    return today.year if today.month >= 7 else today.year - 1


def team_stats(team_id, lg, ssn):
    """Takımın bu sezon ligdeki oyuncuları: id -> [ad, mevki, dakika, gol, asist]."""
    out, page, pages = {}, 1, 1
    while page <= pages:
        j = get("/players", team=team_id, season=ssn, page=page)
        pages = j.get("paging", {}).get("total", 1)
        for it in j.get("response", []):
            p = it["player"]
            for s in it.get("statistics", []):
                if s["team"]["id"] != team_id or s["league"]["id"] != lg:
                    continue
                g = s.get("games", {}) or {}
                gl = s.get("goals", {}) or {}
                r = out.setdefault(p["id"], [p.get("name") or "", g.get("position") or "", 0, 0, 0])
                r[2] += g.get("minutes") or 0
                r[3] += gl.get("total") or 0
                r[4] += gl.get("assists") or 0
        page += 1
    return out


POS_ATT = {"Attacker": 1.0, "Midfielder": 0.6, "Defender": 0.15, "Goalkeeper": 0.0}
POS_DEF = {"Goalkeeper": 0.07, "Defender": 0.035, "Midfielder": 0.02, "Attacker": 0.005}


def impact(missing, stats):
    """missing: [(oyuncu id, ad, ağırlık)] -> (hücum çarpanı, savunma çarpanı, ilk 11 sayısı, önemli isimler)"""
    tot_min = sum(r[2] for r in stats.values()) or 1
    tot_gc = sum(r[3] + 0.5 * r[4] for r in stats.values()) or 1
    att = dfn = 0.0
    st, imp = 0, []
    for pid, name, w in missing:
        r = stats.get(pid)
        if not r or r[2] <= 0:
            continue
        slot = min(1.0, r[2] * 11 / tot_min)          # 1 = her maçı tam oynayan oyuncu
        gc = (r[3] + 0.5 * r[4]) / tot_gc              # takımın gol katkısındaki payı
        a = w * (0.4 * gc + 0.04 * slot * POS_ATT.get(r[1], 0.3))
        d = w * slot * POS_DEF.get(r[1], 0.02)
        att += a; dfn += d
        if slot >= 0.5 and w >= 1:
            st += 1
        imp.append((a + d, r[0] or name))
    imp.sort(reverse=True)
    return (round(1 - min(att, CAP_ATT), 3), round(1 + min(dfn, CAP_DEF), 3), st,
            [n for v, n in imp if v >= 0.01][:5])


def main():
    rp, cp = sys.argv[1], sys.argv[2]
    if not KEY:
        print("APIFOOTBALL_KEY yok, eksikler atlandı"); return
    res = json.load(open(rp, encoding="utf-8"))
    try:
        cache = json.load(open(cp, encoding="utf-8"))
    except Exception:
        cache = {"teams": {}}
    st = get("/status")["response"]
    req = st.get("requests", {}) if isinstance(st, dict) else {}
    left = (req.get("limit_day") or 100) - (req.get("current") or 0)
    budget = min(MAX_PER_RUN, left - 10)
    print(f"API-Football: plan={st.get('subscription', {}).get('plan') if isinstance(st, dict) else '?'}, bugün kalan istek {left}, bu çalışmada en fazla {budget}")
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=3))).date()
    ssn = season(today)
    # 1) Bugün ve yarının eksikleri
    inj = []   # (lig kodu, takım id, takım adı, maç tarihi, oyuncu id, ad, ağırlık)
    for code, lg in LIGS.items():
        if code not in res["leagues"]:
            continue
        for k in (0, 1):
            if used >= budget:
                break
            d = (today + dt.timedelta(days=k)).isoformat()
            try:
                j = get("/injuries", league=lg, season=ssn, date=d)
            except Exception as e:
                print(f"  {code} {d}: {e}"); continue
            for it in j.get("response", []):
                p, t, f = it["player"], it["team"], it["fixture"]
                w = 1.0 if (p.get("type") or "").startswith("Missing") else 0.5
                inj.append((code, t["id"], t["name"], f.get("date") or d, p["id"], p.get("name") or "", w))
        print(f"  {code}: eksik listesi alındı")
    print(f"Toplam {len(inj)} eksik/şüpheli kaydı")
    # 2) Eksiği olan takımların oyuncu istatistikleri (önbellek eskiyse yenile)
    need = sorted({(c, tid) for c, tid, *_ in inj})
    now = time.time()
    for code, tid in need:
        c = cache["teams"].get(str(tid))
        if c and now - c["at"] < STALE_DAYS * 86400:
            continue
        if used + 3 > budget:
            print("  istek bütçesi doldu, kalan takımlar sonraki çalışmada"); break
        try:
            cache["teams"][str(tid)] = {"at": now, "p": {str(k): v for k, v in team_stats(tid, LIGS[code], ssn).items()}}
        except Exception as e:
            print(f"  takım {tid}: {e}")
    # 3) Takım başına etki
    by = {}
    for code, tid, tname, fdate, pid, pname, w in inj:
        g = by.setdefault((code, tid), {"name": tname, "date": fdate, "m": {}})
        if pid not in g["m"] or g["m"][pid][1] < w:
            g["m"][pid] = (pname, w)
    for (code, tid), g in by.items():
        L = res["leagues"][code]
        team = match_team([g["name"]], L["teams"])
        if not team:
            print(f"  {code} eşleşmedi: {g['name']}"); continue
        c = cache["teams"].get(str(tid))
        stats = {int(k): v for k, v in c["p"].items()} if c else {}
        miss = [(pid, n, w) for pid, (n, w) in g["m"].items()]
        a, d, s, names = impact(miss, stats) if stats else (1.0, 1.0, 0, [])
        L.setdefault("absent", {})[team] = {"date": g["date"], "n": sum(1 for _, _, w in miss if w >= 1),
                                           "q": sum(1 for _, _, w in miss if w < 1), "st": s, "att": a, "def": d,
                                           "names": names, "ok": bool(stats)}
        print(f"  {code} {team}: {len(miss)} eksik, ilk 11 {s}, hücum x{a}, savunma x{d} {names}")
    json.dump(cache, open(cp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    json.dump(res, open(rp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"Kullanılan istek: {used}")


if __name__ == "__main__":
    main()
