"""Tahminci veri hazirlayici.
football-data.co.uk'tan son sezonlarin CSV'lerini indirir (ya da data/ klasorunu okur),
her lig icin takim guclerini hesaplar ve uygulamanin okudugu ratings.json'u yazar.

  python3 model/build_ratings.py --download  out/ratings.json   (GitHub Actions)
  python3 model/build_ratings.py --local data out/ratings.json  (yerel deneme, sadece Super Lig)
"""
import io, sys, json, glob, datetime as dt, urllib.request
import numpy as np, pandas as pd
from scipy.optimize import minimize
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from dixon_coles import DixonColes

LEAGUES = {  # football-data.co.uk kodu: uygulamadaki adi
    "T1": "Türkiye Süper Lig", "E0": "İngiltere Premier Lig", "SP1": "İspanya La Liga",
    "I1": "İtalya Serie A", "D1": "Almanya Bundesliga", "F1": "Fransa Ligue 1",
    "E1": "İngiltere Championship", "E2": "İngiltere League One", "E3": "İngiltere League Two",
    "D2": "Almanya 2. Bundesliga", "I2": "İtalya Serie B", "SP2": "İspanya La Liga 2", "F2": "Fransa Ligue 2",
    "N1": "Hollanda Eredivisie", "B1": "Belçika Pro Lig", "P1": "Portekiz Liga", "G1": "Yunanistan Süper Lig",
    "SC0": "İskoçya Premiership",
}
HALF_LIFE, WINDOW = 365, 365 * 3
# ESPN'in ücretsiz maç programı servisi: lig kodu -> ESPN kısa adı
ESPN = {"T1": "tur.1", "E0": "eng.1", "E1": "eng.2", "E2": "eng.3", "E3": "eng.4", "SP1": "esp.1", "SP2": "esp.2",
        "I1": "ita.1", "I2": "ita.2", "D1": "ger.1", "D2": "ger.2", "F1": "fra.1", "F2": "fra.2", "N1": "ned.1",
        "B1": "bel.1", "P1": "por.1", "G1": "gre.1", "SC0": "sco.1"}
# ESPN adı -> football-data adı (benzerlikle bulunamayanlar)
FIX_ALIAS = {"athletic club": "Ath Bilbao", "stade rennais": "Rennes", "sporting gijon": "Sp Gijon", "real sporting gijon": "Sp Gijon", "manchester united": "Man United", "manchester city": "Man City", "nottingham forest": "Nott'm Forest",
    "wolverhampton wanderers": "Wolves", "atletico madrid": "Ath Madrid", "athletic club": "Ath Bilbao", "real sociedad": "Sociedad",
    "real betis": "Betis", "rayo vallecano": "Vallecano", "espanyol": "Espanol", "borussia monchengladbach": "M'gladbach",
    "eintracht frankfurt": "Ein Frankfurt", "fc cologne": "FC Koln", "1 fc koln": "FC Koln", "paris saint germain": "Paris SG",
    "saint etienne": "St Etienne", "sporting cp": "Sp Lisbon", "istanbul basaksehir": "Buyuksehyr", "basaksehir": "Buyuksehyr",
    "goztepe": "Goztep", "fatih karagumruk": "Karagumruk", "sheffield wednesday": "Sheffield Weds", "queens park rangers": "QPR",
    "west bromwich albion": "West Brom", "bayern munich": "Bayern Munich", "bayer leverkusen": "Leverkusen", "inter milan": "Inter",
    "internazionale": "Inter", "ac milan": "Milan", "hellas verona": "Verona", "psv eindhoven": "PSV Eindhoven", "az alkmaar": "AZ Alkmaar",
    "olympiacos": "Olympiakos", "aek athens": "AEK", "heart of midlothian": "Hearts", "union st gilloise": "St. Gilloise",
    "royal antwerp": "Antwerp", "amed sfk": "Amedspor", "fc cologne": "FC Koln", "cologne": "FC Koln", "kv mechelen": "Mechelen", "waasland beveren": "Waasland-Beveren", "amed": "Amedspor", "oh leuven": "Oud-Heverlee Leuven", "oud heverlee leuven": "Oud-Heverlee Leuven", "vitoria guimaraes": "Guimaraes", "sc braga": "Braga", "milton keynes dons": "Milton Keynes Dons"}

COUNTRY = {"T1": "TUR", "E0": "ENG", "E1": "ENG", "E2": "ENG", "E3": "ENG", "SP1": "ESP", "SP2": "ESP", "I1": "ITA", "I2": "ITA",
           "D1": "GER", "D2": "GER", "F1": "FRA", "F2": "FRA", "N1": "NED", "B1": "BEL", "P1": "POR", "G1": "GRE", "SC0": "SCO"}
# Kupa / Avrupa maçları (ESPN kısa adı: uygulamadaki adı). Bilinmeyen adresler sessizce atlanır.
CUPS = {"uefa.champions": "Şampiyonlar Ligi", "uefa.europa": "Avrupa Ligi", "uefa.europa.conf": "Konferans Ligi",
        "eng.league_cup": "İngiltere Lig Kupası", "eng.fa": "FA Cup", "esp.copa_del_rey": "İspanya Kral Kupası",
        "ita.coppa_italia": "İtalya Kupası", "ger.dfb_pokal": "Almanya Kupası", "fra.coupe_de_france": "Fransa Kupası",
        "tur.cup": "Türkiye Kupası", "tur.turkish_cup": "Türkiye Kupası", "tur.2.cup": "Türkiye Kupası",
        "ned.cup": "Hollanda Kupası", "por.taca.portugal": "Portekiz Kupası", "sco.tennents": "İskoçya Kupası"}

def fetch_elo(today):
    """ClubElo: Avrupa'daki tüm kulüpler aynı ölçekte (farklı liglerin takımlarını karşılaştırmak için)."""
    for d in (today, today - dt.timedelta(days=1)):
        for base in ("http://api.clubelo.com/", "https://api.clubelo.com/"):
            try:
                raw = urllib.request.urlopen(urllib.request.Request(base + d.isoformat(), headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()
                df = pd.read_csv(io.BytesIO(raw))
                df = df[df.Elo.notna()]
                print(f"ClubElo: {len(df)} kulüp ({d})")
                return {r.Club: [round(float(r.Elo)), r.Country] for r in df.itertuples()}
            except Exception as e:
                print(f"ClubElo {base}{d} alınamadı: {e}")
    return {}

def _n(s):
    import unicodedata, re
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower().replace("'", "")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    stop = {"fc", "afc", "cf", "sc", "ac", "cd", "ud", "sd", "rc", "us", "ss", "ssc", "as", "fk", "sk", "jk", "the", "club", "de", "1"}
    return " ".join(w for w in s.split() if w not in stop)

def match_team(names, teams):
    """ESPN adını (uzun/kısa) lig takımlarından biriyle eşleştir; bulamazsa None."""
    import difflib
    tn = {t: _n(t) for t in teams}
    for nm in names:
        a = FIX_ALIAS.get(_n(nm))
        if a in teams: return a
    best, bs = None, 0
    for nm in names:
        n = _n(nm)
        for t, x in tn.items():
            if n == x: return t
            s = difflib.SequenceMatcher(None, n, x).ratio()
            if n.startswith(x) or x.startswith(n): s = max(s, 0.85)
            elif n.split()[0] == x.split()[0] and len(x.split()[0]) > 3: s = max(s, 0.75)
            if s > bs: bs, best = s, t
    return best if bs >= 0.7 else None

def match_cup(names, teams, loose):
    """Kupa eşleştirmesi: alt lig/amatör takımlar yanlışlıkla bizim takımlara bağlanmasın diye sıkı."""
    import difflib
    if any(w in ("ii", "b", "u19", "u21", "u23", "reserves", "youth") for nm in names if nm for w in _n(nm).split()): return None
    tn = {t: _n(t) for t in teams}
    for nm in names:
        a = FIX_ALIAS.get(_n(nm))
        if a in teams: return a
    for nm in names:
        n = _n(nm)
        for t, x in tn.items():
            if n == x: return t
    best, bs = None, 0
    for nm in names:
        n = _n(nm)
        for t, x in tn.items():
            r = difflib.SequenceMatcher(None, n, x).ratio()
            if loose and (n.startswith(x + " ") or x.startswith(n + " ")): r = max(r, 0.9)
            # "AJ Auxerre" -> Auxerre, "NEC Nijmegen" -> Nijmegen; ama "Excelsior '31" (amatör) -> değil
            nw, xw = n.split(), x.split()
            if len(x) >= 5 and len(nw) > len(xw) and not any(w.isdigit() or w in ("ii", "b", "u19", "u21", "u23", "reserves", "youth") for w in nw) and any(nw[i:i + len(xw)] == xw for i in range(len(nw))):
                r = max(r, 0.9)
            if r > bs: bs, best = r, t
    return best if bs >= 0.88 else None

def fixtures(code, teams, today):
    import json as _j
    if code not in ESPN: return []
    events = []
    for k in range(4):  # bugün + 3 gün, her gün ayrı istek
        d = (today + dt.timedelta(days=k)).strftime("%Y%m%d")
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{ESPN[code]}/scoreboard?dates={d}"
        try:
            j = _j.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=40).read())
            events += j.get("events", [])
        except Exception as e:
            print(f"  {code} {d} program alınamadı: {e}")
    j = {"events": events}
    out = []
    for ev in j.get("events", []):
        comp = ev["competitions"][0]
        side = {c["homeAway"]: c["team"] for c in comp["competitors"]}
        h = match_team([side["home"].get("displayName"), side["home"].get("shortDisplayName")], teams)
        a = match_team([side["away"].get("displayName"), side["away"].get("shortDisplayName")], teams)
        if not h or not a or h == a:
            print(f"  {code} eşleşmedi: {side['home'].get('displayName')} - {side['away'].get('displayName')} -> {h} / {a}"); continue
        out.append([ev["date"], h, a])
    print(f"  {code}: {len(out)} maç programda")
    return out


def season_codes(today, n=4):
    y = today.year if today.month >= 7 else today.year - 1
    return [f"{(y - k) % 100:02d}{(y - k + 1) % 100:02d}" for k in range(n)]

def read_csv(raw):
    d = pd.read_csv(io.BytesIO(raw) if isinstance(raw, bytes) else raw, encoding="latin1", on_bad_lines="skip")
    d = d.dropna(subset=["HomeTeam", "AwayTeam", "FTHG", "FTAG"])
    d["Date"] = pd.to_datetime(d["Date"], dayfirst=True, format="mixed")
    return d

def download(code, today):
    frames = []
    for s in season_codes(today):
        url = f"https://www.football-data.co.uk/mmz4281/{s}/{code}.csv"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 tahminci"})
            raw = urllib.request.urlopen(req, timeout=60).read()
            frames.append(read_csv(raw)); print(f"  {code} {s}: {len(frames[-1])} mac")
        except Exception as e:
            print(f"  {code} {s}: yok ({e})")
    return pd.concat(frames) if frames else None

def fit_poisson(d, hcol, acol, ridge=1.0):
    """log(mu) = c + ev*h + hucum[takim] + savunma[rakip]; zaman agirlikli, hafif ridge cezali."""
    d = d.dropna(subset=[hcol, acol])
    teams = sorted(set(d.HomeTeam) | set(d.AwayTeam)); idx = {t: i for i, t in enumerate(teams)}; n = len(teams)
    hi = d.HomeTeam.map(idx).values; ai = d.AwayTeam.map(idx).values
    y = np.concatenate([d[hcol].values, d[acol].values]).astype(float)
    att = np.concatenate([hi, ai]); de = np.concatenate([ai, hi])
    home = np.concatenate([np.ones(len(d)), np.zeros(len(d))]); w = np.concatenate([d.w.values, d.w.values])
    def f(p):
        c, h, A, D = p[0], p[1], p[2:2 + n], p[2 + n:]
        eta = c + h * home + A[att] + D[de]; mu = np.exp(eta)
        nll = (w * (mu - y * eta)).sum() + ridge * ((A ** 2).sum() + (D ** 2).sum())
        r = w * (mu - y)
        g = np.zeros_like(p); g[0] = r.sum(); g[1] = (r * home).sum()
        g[2:2 + n] = np.bincount(att, r, n) + 2 * ridge * A; g[2 + n:] = np.bincount(de, r, n) + 2 * ridge * D
        return nll, g
    p0 = np.zeros(2 + 2 * n); p0[0] = np.log(max(y.mean(), 0.05))
    p = minimize(f, p0, jac=True, method="L-BFGS-B").x
    return {"c": round(p[0], 4), "h": round(p[1], 4),
            "att": {t: round(p[2 + i], 4) for t, i in idx.items()}, "def": {t: round(p[2 + n + i], 4) for t, i in idx.items()}}

def league_model(d, today):
    d = d.sort_values("Date")
    d = d[d.Date >= d.Date.max() - pd.Timedelta(days=WINDOW)].copy()
    d["w"] = 0.5 ** ((d.Date.max() - d.Date).dt.days / HALF_LIFE)
    d["H2G"] = d.FTHG - d.HTHG; d["A2G"] = d.FTAG - d.HTAG
    dc = DixonColes().fit(d.HomeTeam, d.AwayTeam, d.FTHG, d.FTAG, d.w)
    last = d[d.Date >= d.Date.max() - pd.Timedelta(days=60)]
    cur = sorted(set(last.HomeTeam) | set(last.AwayTeam))
    out = {
        "teams": cur, "matches": int(len(d)), "last_match": d.Date.max().strftime("%Y-%m-%d"),
        "dc": {"home": round(dc.home_adv, 4), "rho": round(dc.rho, 4),
               "att": {t: round(v, 4) for t, v in dc.att.items()}, "def": {t: round(v, 4) for t, v in dc.de.items()}},
        "ht": fit_poisson(d, "HTHG", "HTAG"), "h2": fit_poisson(d, "H2G", "A2G"),
    }
    if d.HC.notna().sum() > 100: out["corner"] = fit_poisson(d, "HC", "AC", ridge=2.0)
    if d.HY.notna().sum() > 100: out["yellow"] = fit_poisson(d, "HY", "AY", ridge=2.0)
    # Son 6 mac formu (bilgi amacli)
    form = {}
    for t in cur:
        m = d[(d.HomeTeam == t) | (d.AwayTeam == t)].tail(6)
        form[t] = "".join("G" if (r.HomeTeam == t and r.FTR == "H") or (r.AwayTeam == t and r.FTR == "A")
                          else "B" if r.FTR == "D" else "M" for r in m.itertuples())
    out["form"] = form
    # Bu sezon (1 Temmuz'dan beri) maç, attığı gol, yediği gol: eksik oyuncunun takımdaki payını hesaplamak için
    ss = dt.date(d.Date.max().year if d.Date.max().month >= 7 else d.Date.max().year - 1, 7, 1)
    cs = d[d.Date >= pd.Timestamp(ss)]
    season = {}
    for t in cur:
        h_, a_ = cs[cs.HomeTeam == t], cs[cs.AwayTeam == t]
        season[t] = [int(len(h_) + len(a_)), int(h_.FTHG.sum() + a_.FTAG.sum()), int(h_.FTAG.sum() + a_.FTHG.sum())]
    out["season"] = season
    # Son 30 günün sonuçları: uygulamadaki "karne" önerilerin tutup tutmadığını buradan işaretler
    rec = d[d.Date >= d.Date.max() - pd.Timedelta(days=30)]
    iv = lambda v: None if pd.isna(v) else int(v)
    out["recent"] = [[r.Date.strftime("%Y-%m-%d"), r.HomeTeam, r.AwayTeam, iv(r.FTHG), iv(r.FTAG), iv(r.HTHG), iv(r.HTAG),
                      iv(getattr(r, "HC", None)), iv(getattr(r, "AC", None))] for r in rec.itertuples()]
    return out

def main():
    mode, outp = sys.argv[1], sys.argv[-1]
    today = dt.date.today()
    res = {"generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "leagues": {}}
    elo = {}  # ClubElo GitHub'dan erişilemiyor; ligler arası karşılaştırma uygulamadaki lig katsayılarıyla yapılıyor
    for code, name in LEAGUES.items():
        if mode == "--download":
            d = download(code, today)
        else:
            files = glob.glob(f"{sys.argv[2]}/*{code}*.csv")
            d = pd.concat([read_csv(f) for f in files]) if files else None
        if d is None or len(d) < 200: continue
        m = league_model(d, today); m["name"] = name
        if mode == "--download":
            # programdaki takım eşleşmesi için ligdeki tüm takımlar (yeni çıkanlar dahil)
            m["fixtures"] = fixtures(code, sorted(set(m["dc"]["att"].keys())), today)
        if elo:  # takımın ClubElo adı ve puanı
            pool = [c for c, v in elo.items() if v[1] == COUNTRY.get(code)]
            m["elo"] = {}
            for t in m["teams"]:
                e = match_team([t], pool)
                if e: m["elo"][t] = [elo[e][0], e]
                else: print(f"  {code} Elo eşleşmedi: {t}")
        res["leagues"][code] = m
        print(f"{code}: {len(m['teams'])} takim, {m['matches']} mac, rho={m['dc']['rho']}")
    if mode == "--download":
        # Kupa / Avrupa maçları: iki takım da bizim liglerimizdeyse
        allteams = {}
        # Yalnızca takımın ŞU AN oynadığı lig (son 60 gün); küme düşen/çıkan takım eski ligine eşlenmesin
        for code, L in res["leagues"].items():
            for t in L["teams"]: allteams.setdefault(t, code)
        names = list(allteams.keys())
        cups, cupres = [], []
        import json as _j
        SECOND = {"E1", "E2", "E3", "D2", "I2", "SP2", "F2"}
        names_top = [t for t in names if allteams[t] not in SECOND]
        for slug, cname in CUPS.items():
            n_ok = 0
            # Avrupa kupalarında 2. lig takımı olmaz: "Red Star Belgrade" Paris'in Red Star'ı ile eşleşmesin
            uefa = slug.startswith("uefa")
            ctry = {"eng": "ENG", "esp": "ESP", "ita": "ITA", "ger": "GER", "fra": "FRA", "tur": "TUR", "ned": "NED", "por": "POR", "sco": "SCO"}.get(slug.split(".")[0])
            # Yerel kupada sadece o ülkenin takımları aday (Valenciennes -> Valencia olmasın)
            cand = names_top if uefa else [t for t in names if COUNTRY[allteams[t]] == ctry]
            for k in range(-7, 4):
                d = (today + dt.timedelta(days=k)).strftime("%Y%m%d")
                url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d}"
                try:
                    j = _j.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=40).read())
                except Exception as e:
                    if k == -7: print(f"  {slug}: adres yok ({e})")
                    break
                for ev in j.get("events", []):
                    comp = ev["competitions"][0]
                    side = {c["homeAway"]: c for c in comp["competitors"]}
                    hn, an = side["home"]["team"], side["away"]["team"]
                    h = match_cup([hn.get("displayName"), hn.get("shortDisplayName")], cand, uefa)
                    a = match_cup([an.get("displayName"), an.get("shortDisplayName")], cand, uefa)
                    if not h or not a or h == a: continue   # en az bir takım bizim liglerde değil
                    st = comp.get("status", {}).get("type", {})
                    if k >= 0 and st.get("state") == "pre":
                        cups.append([ev["date"], cname, allteams[h], h, allteams[a], a]); n_ok += 1
                        print(f"    {hn.get('displayName')} -> {h} ({allteams[h]}) | {an.get('displayName')} -> {a} ({allteams[a]})")
                    elif st.get("completed"):
                        try: cupres.append([ev["date"][:10], h, a, int(side["home"]["score"]), int(side["away"]["score"])])
                        except Exception: pass
            if n_ok: print(f"  {slug}: {n_ok} maç programda")
        res["cups"], res["cupRecent"] = cups, cupres
        print(f"Kupa: {len(cups)} yaklaşan, {len(cupres)} sonuç")
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))

if __name__ == "__main__":
    main()
