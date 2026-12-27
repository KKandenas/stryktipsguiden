"""Skott och röda kort för kupongens avgjorda matcher, till sidan Förra omgången.

Källan är football-data.co.uk, som vi redan läser för resultat och odds. Sajten tillåter vanlig hämtning men
spärrar AI i robots.txt (bl.a. Google-Extended). Uppgifterna visas därför bara som fakta i appen och får
aldrig hamna i underlaget till en AI-modell. Filerna uppdateras ett par gånger i veckan, så siffrorna kommer
oftast några dagar efter omgången.
"""
from __future__ import annotations

import logging
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from typing import Dict, List, Optional

from .http import HamtningsFel
from .sidomatcher import MIN_LIKHET, _samma
from .sources import footballdata
from .tid import parse_iso

log = logging.getLogger(__name__)

DAGAR = 14        # äldre omgångar än så fylls inte på


def uppdatera(conn: sqlite3.Connection, idag: Optional[date] = None) -> int:
    """Fyll på matchfakta för nyligen avgjorda matcher som saknar dem. Returnerar antal nya."""
    idag = idag or date.today()
    per_liga: Dict[tuple, List[tuple]] = defaultdict(list)
    for r in conn.execute("""SELECT m.id, m.hemmalag, m.bortalag, m.avspark, m.land, m.liga FROM matcher m
                             LEFT JOIN matchfakta f ON f.match_id = m.id
                             WHERE m.resultat IS NOT NULL AND f.match_id IS NULL AND m.avspark >= ?""",
                          ((idag - timedelta(days=DAGAR)).isoformat(),)):
        kod = footballdata.KOD.get((r[4], r[5]))
        if kod and kod not in footballdata.KALENDERAR:       # kalenderårsfilen saknar skott
            datum = parse_iso(r[3]).date()
            per_liga[(kod, footballdata.sasong(datum, kod))].append((r[0], r[1], r[2], datum))
    nya = 0
    for (kod, sasong), matcher in per_liga.items():
        try:
            rader = footballdata.hamta_fakta(kod, sasong)
        except HamtningsFel as e:
            log.warning("Matchfakta: football-data.co.uk %s: %s", kod, e)
            continue
        with conn:
            for mid, hemma, borta, datum in matcher:
                nara = [f for f in rader if abs((date.fromisoformat(f["datum"]) - datum).days) <= 1]
                bast = max(nara, key=lambda f: _samma(hemma, borta, f["hemma"], f["borta"]), default=None)
                if bast is None or _samma(hemma, borta, bast["hemma"], bast["borta"]) < MIN_LIKHET:
                    continue
                conn.execute("INSERT OR REPLACE INTO matchfakta VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (mid, *bast["skott"], *bast["pa_mal"], *bast["roda"]))
                nya += 1
    return nya


def for_export(conn: sqlite3.Connection, match_id: int) -> Optional[dict]:
    """{"skott": [h, b], "pa_mal": [h, b] | null, "roda": [h, b]} eller None."""
    r = conn.execute("SELECT skott_h, skott_b, pa_mal_h, pa_mal_b, roda_h, roda_b FROM matchfakta "
                     "WHERE match_id = ?", (match_id,)).fetchone()
    if r is None:
        return None
    return {"skott": [r[0], r[1]], "pa_mal": [r[2], r[3]] if r[2] is not None and r[3] is not None else None,
            "roda": [r[4], r[5]]}
