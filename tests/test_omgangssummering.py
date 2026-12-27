import json
from datetime import date

import pytest

from pipeline import export, lagkoll, lagring, matchfakta
from pipeline.ai import omgangssummering as os_
from pipeline.ai.klient import AiFel
from pipeline.sources import footballdata
from pipeline.sources.svenskaspel import tolka_kupong, tolka_resultat
from tests.conftest import las_fixture

EFTER = "2026-10-04T08:00:00Z"
SVAR = {"rubrik": "Favoriterna föll", "sammanfattning": "En svår omgång.",
        "matcher": [{"matchnr": 1, "text": "Oväntat."}, {"matchnr": 1, "text": "Dubblett."}, {"matchnr": 44, "text": "Fel."}]}


def avgjord(conn):
    draw = las_fixture("svs_draw_4974.json")["draw"]
    draw["drawNumber"] = 4973
    lagring.spara_kupong(conn, tolka_kupong(draw, "2026-10-03T11:00:00Z"))
    conn.execute("UPDATE omgangar SET spelstopp = '2026-10-03T13:59:00Z'")
    conn.execute("UPDATE streck SET tidpunkt = '2026-10-03T13:00:00Z'")
    conn.execute("UPDATE matcher SET avspark = '2026-10-03T14:00:00Z'")
    lagring.spara_resultat(conn, tolka_resultat(las_fixture("svs_result_4973.json")["result"]))


def test_summeringen_skrivs_en_gang_och_exporteras(conn):
    avgjord(conn)
    assert os_.saknar_summering(conn, "2026-10-03T12:00:00Z") is None        # före spelstopp
    assert os_.saknar_summering(conn, EFTER) == 4973
    fragor = []
    os_.skriv(conn, lambda s, f, *_: fragor.append(f) or SVAR, export.bygg_kupong(conn, 4973, nu=EFTER))
    assert os_.saknar_summering(conn, EFTER) is None
    k = export.bygg_kupong(conn, 4973, nu=EFTER)
    assert os_.saknar_summering(conn, EFTER, tvinga=True) == 4973
    assert k["summering"]["rubrik"] == "Favoriterna föll"
    assert k["summering"]["matcher"] == [{"nr": 1, "text": "Oväntat."}]
    u = json.loads(fragor[0].split("\n", 1)[1])
    assert len(u["avgorande"]) == 5 and len(u["ovriga_matcher"]) == 8
    assert export.bygg_kupong(conn, 4973, nu=EFTER, dolj_resultat=True)["summering"] is None


def test_omgang_utan_resultat_summeras_inte(conn):
    avgjord(conn)
    conn.execute("UPDATE omgangar SET utdelning_13 = NULL")
    assert os_.saknar_summering(conn, EFTER) is None


def test_trasigt_svar_sparas_inte(conn):
    avgjord(conn)
    with pytest.raises(AiFel):
        os_.skriv(conn, lambda *a: {"rubrik": "x", "sammanfattning": " ", "matcher": []},
                  export.bygg_kupong(conn, 4973, nu=EFTER))
    assert os_.saknar_summering(conn, EFTER) == 4973


CSV = ("\ufeffDiv,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HS,AS,HST,AST,HR,AR\n"
       "E0,{d},15:00,{h},{b},0,7,A,19,8,5,3,0,1\n"
       "E0,{d},15:00,Annat Lag,Okänt Lag,0,0,D,,,,,,\n")


def test_matchfakta_visas_men_gar_aldrig_till_ai(conn, monkeypatch):
    avgjord(conn)
    mid, h, b = conn.execute("SELECT id, hemmalag, bortalag FROM matcher WHERE matchnr = 1").fetchone()
    conn.execute("UPDATE matcher SET land = 'England', liga = 'Premier League'")
    monkeypatch.setattr(footballdata, "hamta_sida", lambda *a, **k: CSV.format(d="03/10/2026", h=h, b=b))
    assert matchfakta.uppdatera(conn, date(2026, 10, 5)) == 1
    assert matchfakta.uppdatera(conn, date(2026, 10, 5)) == 0
    k = export.bygg_kupong(conn, 4973, nu=EFTER)
    assert k["matcher"][0]["matchfakta"] == {"skott": [19, 8], "pa_mal": [5, 3], "roda": [0, 1]}
    assert k["matcher"][1]["matchfakta"] is None
    # football-data.co.uk spärrar AI i robots.txt
    text = json.dumps(os_.underlag(conn, k))
    assert "skott" not in text and "matchfakta" not in text and "roda" not in text


def test_ai_marken():
    delar = [{"typ": "form", "lag": "hemma", "gynnar": "2", "procentenheter": 1.0},
             {"typ": "nyckelspelare_borta", "lag": "hemma", "gynnar": "2", "procentenheter": 3.0},
             {"typ": "tabell", "lag": "hemma", "gynnar": "1", "procentenheter": 1.0}]
    ut = lagkoll.markning([0.45, 0.27, 0.28], (0.41, 0.28, 0.31), delar)
    assert ut == [
        {"lag": "hemma", "riktning": "ner", "fore": 0.45, "efter": 0.41, "skal": ["nyckelspelare_borta", "form"]},
        {"lag": "borta", "riktning": "upp", "fore": 0.28, "efter": 0.31, "skal": ["nyckelspelare_borta", "form"]}]
    assert lagkoll.markning([0.45, 0.27, 0.28], (0.43, 0.28, 0.29)) == []       # under gränsen
    assert lagkoll.markning(None, (0.4, 0.3, 0.3)) == []


def test_ai_marken_i_statistik_och_export(conn):
    avgjord(conn)
    assert lagkoll.markningsstatistik(conn) is None
    mid = conn.execute("SELECT id FROM matcher WHERE matchnr = 1").fetchone()[0]     # resultat 2
    conn.execute("INSERT INTO lagkoll (match_id, tidpunkt, underlag_hash, p1, px, p2, odds) "
                 "VALUES (?, '2026-10-03T10:00:00Z', 'x', 0.40, 0.26, 0.34, '[0.45, 0.25, 0.30]')", (mid,))
    assert lagkoll.markningsstatistik(conn) == {"upp": {"antal": 1, "vann": 1, "vantat": 0.3},
                                                "ner": {"antal": 1, "vann": 0, "vantat": 0.5}}
    k = export.bygg_kupong(conn, 4973, nu=EFTER)
    assert [x["riktning"] for x in k["matcher"][0]["ai_marken"]] == ["ner", "upp"]


def test_avgorande_matcher_och_lagfaktas_riktning(conn):
    avgjord(conn)
    k = export.bygg_kupong(conn, 4973, nu=EFTER)
    ratt = {m["nr"]: m["streck"][m["resultat"]] for m in k["matcher"]}
    nrs = os_.avgorande(k)
    assert len(nrs) == 5 and max(ratt[n] for n in nrs) <= min(v for n, v in ratt.items() if n not in nrs)
    for nr, odds, p in ((nrs[0], "[0.4, 0.3, 0.3]", None), (nrs[1], "[0.4, 0.3, 0.3]", 1)):
        mid, res = conn.execute("SELECT id, resultat FROM matcher WHERE matchnr = ?", (nr,)).fetchone()
        ny = [0.4, 0.3, 0.3]
        i = "1X2".index(res)
        ny[i] += 0.03 if p is None else -0.03
        ny[(i + 1) % 3] -= 0.03 if p is None else -0.03
        conn.execute("INSERT INTO lagkoll (match_id, tidpunkt, underlag_hash, p1, px, p2, odds, faktorer) "
                     "VALUES (?, '2026-10-03T10:00:00Z', 'x', ?, ?, ?, ?, '[\"Skada\"]')", (mid, *ny, odds))
    u = os_.underlag(conn, export.bygg_kupong(conn, 4973, nu=EFTER))
    assert [r["matchnr"] for r in u["avgorande"]] == nrs
    assert u["avgorande"][0]["kant_i_forvag"] == ["Skada"]
    assert u["avgorande"][1]["kant_i_forvag"].startswith("Skador och form talade för")
    assert os_._kr(4333333) == "4,3 miljoner kronor" and os_._kr(312207) == "312 000 kronor"
