"""Yarılanma süresi (eski maçların ağırlığı) testi: hangi değer gelecek maçları daha iyi tahmin ediyor?
Her 21 günde bir, o güne kadarki maçlarla modeli kur, sonraki 21 günün maçlarını tahmin et; log-kayıp ölç."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "model")
from build_ratings import download, WINDOW
from dixon_coles import DixonColes

LEAGUES = sys.argv[1].split(",") if len(sys.argv) > 1 else ["T1", "E0", "SP1", "I1", "D1", "F1"]
HLS = [(365, 1), (99999, "sezon"), (120, "sezon")]  # (yarılanma, bu sezona çarpan)
today = pd.Timestamp.today().normalize()
res = {hl: [0.0, 0.0, 0] for hl in HLS}  # 1X2 log-kayıp, 2.5 Ü/A log-kayıp, maç sayısı
for code in LEAGUES:
    d = download(code, today)
    if d is None: continue
    d = d.dropna(subset=["FTHG", "FTAG"]).sort_values("Date")
    per = {hl: [0.0, 0.0, 0] for hl in HLS}
    cut = pd.Timestamp("2025-09-01")
    while cut < today:
        test = d[(d.Date >= cut) & (d.Date < cut + pd.Timedelta(days=21))]
        train = d[(d.Date < cut) & (d.Date >= cut - pd.Timedelta(days=WINDOW))]
        ss0 = pd.Timestamp(cut.year if cut.month >= 7 else cut.year - 1, 7, 1)
        train = train  # sadece-sezon ayarında eski maçlar ağırlık 0 alır
        if len(test) and len(train) > 200:
            for hl in HLS:
                ss = pd.Timestamp(cut.year if cut.month >= 7 else cut.year - 1, 7, 1)
                w = 0.5 ** ((cut - train.Date).dt.days / hl[0]) * (np.where(train.Date >= ss, 1.0, 0.0) if hl[1] == "sezon" else 1.0)
                m = DixonColes().fit(train.HomeTeam, train.AwayTeam, train.FTHG, train.FTAG, w)
                for r in test.itertuples():
                    if r.HomeTeam not in m.att or r.AwayTeam not in m.att: continue
                    M = m.score_matrix(r.HomeTeam, r.AwayTeam)
                    ph, pd_, pa = np.tril(M, -1).sum(), np.trace(M), np.triu(M, 1).sum()
                    o = ph if r.FTHG > r.FTAG else pd_ if r.FTHG == r.FTAG else pa
                    tot = np.add.outer(np.arange(M.shape[0]), np.arange(M.shape[1]))
                    pu = M[tot > 2.5].sum(); ou = pu if r.FTHG + r.FTAG > 2.5 else 1 - pu
                    for acc in (per[hl], res[hl]):
                        acc[0] -= np.log(max(o, 1e-9)); acc[1] -= np.log(max(ou, 1e-9)); acc[2] += 1
        cut += pd.Timedelta(days=21)
    print(code, {hl: (round(v[0] / max(v[2], 1), 4), round(v[1] / max(v[2], 1), 4), v[2]) for hl, v in per.items()}, flush=True)
print("TOPLAM (1X2 kaybı, 2.5 kaybı, maç) — düşük daha iyi")
for hl, v in res.items(): print(hl, round(v[0] / v[2], 4), round(v[1] / v[2], 4), v[2])
