"""Mejl till ägaren med veckans rader, 59 minuter före spelstopp (samma tid som uppdateringen strax efter 15:00).

Inställningar i GitHub under Settings → Secrets and variables → Actions:
- Secrets: MEJL_ANVANDARE (Gmail-adressen som skickar), MEJL_LOSENORD (applösenord) och valfritt MEJL_TILL
  (mottagaren, annars samma adress). Saknas de är mejlet avstängt.
- Variables: MEJL_FORSLAG (odds, experter, lagkoll, skräll eller av) och MEJL_RADER.

Repot och loggarna är publika: adresserna får aldrig loggas eller sparas i databasen, inte heller via
feltexter från smtplib.
"""
from __future__ import annotations

import json
import logging
import os
import smtplib
import sqlite3
import subprocess
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape
from pathlib import Path
from typing import List, Optional, Tuple

from . import export
from .schema import SVENSK_TID
from .tid import parse_iso

log = logging.getLogger(__name__)

TIDIGAST = timedelta(minutes=59)     # samma som i schema.RELATIVA, så att mejlet går efter den uppdateringen
SENAST = timedelta(minutes=5)        # närmare spelstopp än så är det för sent att lämna in
APPEN = "https://kkandenas.github.io/stryktipsguiden/"
BUDGETAR = (1, 16, 32, 48, 64, 96, 128, 144, 192, 256, 384, 576)
FORSLAG = {"odds": ("modell", "Oddsen"), "oddsen": ("modell", "Oddsen"), "experter": ("tips", "Med experter"),
           "lagkoll": ("lagkoll", "Lagkoll"), "skräll": ("skrall", "Skrällchans"), "skrall": ("skrall", "Skrällchans")}
DAGAR = ("måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag")


class MejlFel(Exception):
    """Texten är alltid fri från adresser och lösenord."""


def _env(namn: str) -> str:
    return os.environ.get(namn, "").strip()


def konfigurerat() -> bool:
    return bool(_env("MEJL_ANVANDARE") and _env("MEJL_LOSENORD")) and _env("MEJL_FORSLAG").lower() != "av"


def val() -> Tuple[str, str, int]:
    """(appens nyckel för förslaget, namnet, antal rader) ur inställningarna. Standard: Lagkoll, 128 rader."""
    forslag, rader = _env("MEJL_FORSLAG").lower() or "lagkoll", _env("MEJL_RADER") or "128"
    if forslag not in FORSLAG:
        raise MejlFel("MEJL_FORSLAG ska vara odds, experter, lagkoll, skräll eller av")
    if not rader.isdigit() or int(rader) not in BUDGETAR:
        raise MejlFel(f"MEJL_RADER ska vara något av {', '.join(map(str, BUDGETAR))}")
    return (*FORSLAG[forslag], int(rader))


def rakna_rader(kupong: dict, forslag: str, rader: int) -> List[dict]:
    """Samma beräkning som i appen (docs/forslag.js), körd med Node."""
    try:
        r = subprocess.run(["node", str(Path(__file__).with_name("rader.mjs")), forslag, str(rader)],
                           input=json.dumps(kupong), capture_output=True, encoding="utf-8", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise MejlFel(f"raderna kunde inte räknas fram ({type(e).__name__})") from None
    if r.returncode:
        raise MejlFel(f"raderna kunde inte räknas fram: {r.stderr.strip()[-300:]}")
    return json.loads(r.stdout)


def bygg(kupong: dict, forslag: str, namn: str, rader: int, nu: datetime) -> Tuple[str, str, str]:
    """(ämne, text, html)."""
    tecken = {v["nr"]: v for v in rakna_rader(kupong, forslag, rader)}
    omg = kupong["omgang"]
    stopp, lokal = parse_iso(omg["spelstopp"]).astimezone(SVENSK_TID), nu.astimezone(SVENSK_TID)
    kostnad = rader * (omg.get("radpris") or 1)
    antal = lambda n: sum(len(v["tecken"]) == n for v in tecken.values())  # noqa: E731
    amne = f"Stryktipset v. {stopp.isocalendar()[1]}: {rader} {'rad' if rader == 1 else 'rader'} ({namn}), stänger {stopp:%H:%M}"
    ingress = (f"{namn} · {rader} {'rad' if rader == 1 else 'rader'} · {kostnad} kr "
               f"({antal(3)} hel, {antal(2)} halv, {antal(1)} spik)")
    tid = f"Spelstopp {DAGAR[stopp.weekday()]} {stopp:%H:%M}. Raderna räknades fram {lokal:%H:%M}."

    text, tabell = [], []
    for m in kupong["matcher"]:
        v = tecken[m["nr"]]
        noter = [f"AI {x['riktning']} {m['hemmalag'] if x['lag'] == 'hemma' else m['bortalag']}"
                 for x in m.get("ai_marken") or []]
        if v["skrall"]:
            noter.insert(0, f"Skräll {v['skrall']}")
        lag = f"{m['hemmalag'].strip()} – {m['bortalag'].strip()}"
        text.append(f"{m['nr']:>2}. {v['tecken']:<4}{lag}" + (f"  ({', '.join(noter)})" if noter else ""))
        rutor = "".join(
            f'<td style="width:30px;text-align:center;font-weight:bold;padding:8px 0;border-bottom:1px solid #dde2ec;'
            f'{"background:#2a52be;color:#ffffff" if t in v["tecken"] else "color:#b4bccb"}">{t}</td>' for t in "1X2")
        not_ = f'<br><span style="font-size:12px;color:#5b667d">{escape(", ".join(noter))}</span>' if noter else ""
        tabell.append(f'<tr><td style="padding:8px 6px 8px 0;border-bottom:1px solid #dde2ec;color:#5b667d">{m["nr"]}</td>'
                      f'<td style="padding:8px 8px 8px 0;border-bottom:1px solid #dde2ec">{escape(lag)}{not_}</td>{rutor}</tr>')

    noteringar = ["Sista uppdateringen före spelstopp kan ändra något tecken. Titta i appen om du vill ha de allra senaste raderna."]
    if forslag == "lagkoll":
        n = sum(bool(m.get("lagkoll")) for m in kupong["matcher"])
        if n < 13:
            noteringar.insert(0, f"Lagkoll har analyserat {n} av 13 matcher. Övriga följer Oddsen.")
    if forslag == "tips" and not any(m.get("chans_tips") for m in kupong["matcher"]):
        noteringar.insert(0, "Inga experttips finns än, så raderna följer Oddsen.")
    fot = "Raderna är inte inlämnade. Det gör du själv hos Svenska Spel."
    ren = "\n".join([ingress, tid, "", *text, "", *noteringar, fot, "", APPEN])
    html = (f'<div style="font-family:Arial,sans-serif;font-size:15px;color:#111a33;max-width:480px">'
            f'<p style="margin:0 0 4px"><b>{escape(ingress)}</b></p><p style="margin:0 0 14px">{escape(tid)}</p>'
            f'<table cellpadding="0" cellspacing="0" style="border-collapse:collapse;width:100%;font-size:15px">{"".join(tabell)}</table>'
            f'<p style="margin:14px 0"><a href="{APPEN}">Öppna kupongen i appen</a></p>'
            + "".join(f'<p style="margin:0 0 6px;font-size:13px;color:#5b667d">{escape(x)}</p>' for x in [*noteringar, fot]) + "</div>")
    return amne, ren, html


def skicka(amne: str, text: str, html: str) -> None:
    anvandare = _env("MEJL_ANVANDARE")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = amne, f"Stryktipsguiden <{anvandare}>", _env("MEJL_TILL") or anvandare
    msg["Date"], msg["Message-ID"] = formatdate(), make_msgid(domain="gmail.com")
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
            s.login(anvandare, "".join(_env("MEJL_LOSENORD").split()))      # Google visar lösenordet med mellanslag
            s.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise MejlFel("Gmail godkände inte inloggningen (fel eller återkallat applösenord)") from None
    except (smtplib.SMTPException, OSError, ValueError) as e:
        raise MejlFel(f"mejlet kunde inte skickas ({type(e).__name__})") from None


def _las(conn: sqlite3.Connection, nyckel: str) -> Optional[str]:
    r = conn.execute("SELECT varde FROM installningar WHERE nyckel = ?", (nyckel,)).fetchone()
    return r[0] if r else None


def att_skicka(conn: sqlite3.Connection, nu: datetime) -> Optional[int]:
    """Omgången som ska mejlas nu: spelstopp om 5–59 minuter och inte redan skickad."""
    iso = lambda d: (nu + d).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    r = conn.execute("SELECT id FROM omgangar WHERE installd = 0 AND spelstopp BETWEEN ? AND ? ORDER BY spelstopp LIMIT 1",
                     (iso(SENAST), iso(TIDIGAST))).fetchone()
    return r[0] if r and _las(conn, "mejl_skickat") != str(r[0]) else None


def kor(conn: sqlite3.Connection, nu: datetime, satt) -> Optional[int]:
    """Skicka veckans mejl om det är dags. Returnerar omgången om ett mejl skickades. satt(conn, nyckel, värde)
    sparar en inställning. Vid fel sparas omgången i mejl_fel, som ger ett driftlarm, och nästa start försöker igen."""
    if not konfigurerat():
        return None
    omgang_id = att_skicka(conn, nu)
    if omgang_id is None:
        return None
    try:
        forslag, namn, rader = val()
        kupong = export.bygg_kupong(conn, omgang_id, nu.strftime("%Y-%m-%dT%H:%M:%SZ"))
        skicka(*bygg(kupong, forslag, namn, rader, nu))
    except Exception:
        satt(conn, "mejl_fel", str(omgang_id))
        raise
    satt(conn, "mejl_skickat", str(omgang_id))
    satt(conn, "mejl_fel", "")
    return omgang_id


def testa(conn: sqlite3.Connection, nu: datetime) -> bool:
    """Skicka ett testmejl med den omgång som visas i appen. Returnerar False om nycklarna saknas."""
    forslag, namn, rader = val()
    iso = nu.strftime("%Y-%m-%dT%H:%M:%SZ")
    amne, text, html = bygg(export.bygg_kupong(conn, export.valj_omgang(conn, iso), iso), forslag, namn, rader, nu)
    log.info("Mejl: raderna är framräknade (%s, %d rader)", namn, rader)
    if not konfigurerat():
        return False
    # Klockslaget gör ämnet unikt; annars kan Gmail lägga ihop flera testmejl till en konversation
    skicka(f"Test {nu.astimezone(SVENSK_TID):%H:%M}: {amne}", text, html)
    return True
