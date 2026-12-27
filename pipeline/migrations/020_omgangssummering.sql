-- 020: AI-summering av en avgjord omgång ("Varför gick det som det gick?") och matchfakta (skott och röda
-- kort). Matchfakta kommer från football-data.co.uk, som spärrar AI i robots.txt: de visas i appen men får
-- aldrig skickas till AI:n (se pipeline/matchfakta.py).
CREATE TABLE omgangssummeringar (
    omgang_id INTEGER PRIMARY KEY REFERENCES omgangar(id),
    svar      TEXT NOT NULL,          -- JSON: {"rubrik", "sammanfattning", "matcher": [{"nr", "text"}]}
    modell    TEXT,
    skapad    TEXT NOT NULL
);
CREATE TABLE matchfakta (
    match_id   INTEGER PRIMARY KEY REFERENCES matcher(id),
    skott_h    INTEGER NOT NULL,
    skott_b    INTEGER NOT NULL,
    pa_mal_h   INTEGER,
    pa_mal_b   INTEGER,
    roda_h     INTEGER NOT NULL DEFAULT 0,
    roda_b     INTEGER NOT NULL DEFAULT 0
);
