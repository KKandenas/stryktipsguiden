import json
import shutil
import smtplib
from datetime import datetime, timedelta, timezone

import pytest

from pipeline import export, halsa, mejl
from pipeline.__main__ import _satt_installning, steg_mejl
from pipeline.model.modeller import berakna_prognoser
from tests.test_export import INNAN, fyll

STOPP = datetime(2026, 10, 10, 13, 59, tzinfo=timezone.utc)
utan_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node saknas")
ADRESS, LOSEN = "hemlig.adress@example.com", "abcd efgh ijkl mnop"


class FalskSmtp:
    skickade, inloggad, fel = [], None, None

    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def login(self, anvandare, losen): FalskSmtp.inloggad = (anvandare, losen)

    def send_message(self, msg):
        if FalskSmtp.fel:
            raise FalskSmtp.fel
        FalskSmtp.skickade.append(msg)


@pytest.fixture
def smtp(monkeypatch):
    for k in ("MEJL_TILL", "MEJL_FORSLAG", "MEJL_RADER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MEJL_ANVANDARE", ADRESS)
    monkeypatch.setenv("MEJL_LOSENORD", LOSEN)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FalskSmtp)
    FalskSmtp.skickade, FalskSmtp.inloggad, FalskSmtp.fel = [], None, None
    return FalskSmtp


def test_installningar(smtp, monkeypatch):
    assert mejl.val() == ("lagkoll", "Lagkoll", 128)
    monkeypatch.setenv("MEJL_FORSLAG", "Skräll")
    monkeypatch.setenv("MEJL_RADER", "64")
    assert mejl.val() == ("skrall", "Skrällchans", 64)
    monkeypatch.setenv("MEJL_RADER", "100")
    with pytest.raises(mejl.MejlFel, match="MEJL_RADER"):
        mejl.val()
    monkeypatch.setenv("MEJL_FORSLAG", "av")
    assert not mejl.konfigurerat()
    monkeypatch.setenv("MEJL_FORSLAG", "")
    assert mejl.konfigurerat()
    monkeypatch.delenv("MEJL_LOSENORD")
    assert not mejl.konfigurerat()


def test_skickas_bara_i_fonstret_fore_spelstopp(conn):
    fyll(conn)
    for minuter, vantat in ((74, None), (60, None), (59, 4974), (28, 4974), (4, None), (-10, None)):
        assert mejl.att_skicka(conn, STOPP - timedelta(minutes=minuter)) == vantat, minuter


@utan_node
def test_mejlet_skickas_en_gang_med_ratt_rader(conn, smtp):
    fyll(conn)
    berakna_prognoser(conn)
    nu = STOPP - timedelta(minutes=57)
    assert mejl.kor(conn, nu, _satt_installning) == 4974
    assert mejl.kor(conn, nu + timedelta(minutes=15), _satt_installning) is None
    assert len(smtp.skickade) == 1 and smtp.inloggad == (ADRESS, "abcdefghijklmnop")
    msg = smtp.skickade[0]
    assert msg["To"] == ADRESS and "128 rader (Lagkoll), stänger 15:59" in msg["Subject"]
    assert msg["Date"] and msg["Message-ID"]
    text = msg.get_body(("plain",)).get_content()
    rader = [r.split() for r in text.splitlines() if r[:2].strip().isdigit() and r[2:3] == "."]
    antal = 1
    for r in rader:
        antal *= len(r[1])
    assert len(rader) == 13 and antal == 128
    assert "128 kr" in text and "Spelstopp lördag 15:59" in text and "0 av 13 matcher" in text
    # Adressen får inte hamna i den publika databasen
    assert ADRESS not in "\n".join(conn.iterdump())


@utan_node
@pytest.mark.parametrize("forslag", ["modell", "tips", "lagkoll", "skrall"])
def test_alla_forslag_gar_att_rakna(conn, forslag):
    fyll(conn)
    berakna_prognoser(conn)
    ut = mejl.rakna_rader(export.bygg_kupong(conn, 4974, nu=INNAN), forslag, 96)
    assert [v["nr"] for v in ut] == list(range(1, 14))


@utan_node
def test_fel_ger_larm_utan_adress_i_loggen_och_nytt_forsok(conn, smtp, monkeypatch, caplog):
    fyll(conn)
    berakna_prognoser(conn)
    nu = STOPP - timedelta(minutes=57)

    class Nu(datetime):
        @classmethod
        def now(cls, tz=None): return nu
    monkeypatch.setattr("pipeline.__main__.datetime", Nu)
    smtp.fel = smtplib.SMTPRecipientsRefused({ADRESS: (550, b"nej")})
    assert steg_mejl(conn) is True
    assert "kunde inte skickas" in caplog.text and ADRESS not in caplog.text and LOSEN not in caplog.text
    assert "mejl_fel" in {f["kod"] for f in halsa.kontrollera(conn, nu)}
    smtp.fel = None
    steg_mejl(conn)
    assert len(smtp.skickade) == 1
    assert "mejl_fel" not in {f["kod"] for f in halsa.kontrollera(conn, nu)}
