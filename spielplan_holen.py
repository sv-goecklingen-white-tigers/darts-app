"""Holt die Spielpläne beider White-Tigers-Mannschaften (und die Tabelle der zweiten) von der BDL.

Aufruf:  python spielplan_holen.py
Schreibt spielplan.json. daten.json wird nie angefasst.
"""
import html
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import tabelle_holen

BASIS = "https://www.badischedartliga.de/results/"
ICS = "https://spielbericht.badischedartliga.de/api/public/1.0/season/current/game/{}/ics"
DATEI = Path(__file__).with_name("spielplan.json")
TEAMS = {
    "1": {"name": "SV Göcklingen White Tigers 1", "liga": "Bezirksoberliga 1", "kurz": "bzo1"},
    "2": {"name": "SV Göcklingen White Tigers 2", "liga": "Kreisbezirksliga 1", "kurz": "kbz1"},
}


def laden(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def text(s):
    return " ".join(html.unescape(re.sub(r"<!--.*?-->|<[^>]+>", "", s, flags=re.S)).split())


def ort_und_zeit(spiel):
    """Anwurf und Spielort stehen nur im Kalendereintrag. Fehlt er, bleibt es bei 20 Uhr."""
    try:
        ics = laden(ICS.format(spiel["id"])).replace("\r\n ", "")
    except OSError:
        return
    zeit = re.search(r"BEGIN:VEVENT.*?^DTSTART[^:\n]*:\d{8}T(\d\d)(\d\d)", ics, re.S | re.M)
    ort = re.search(r"^LOCATION:(.*)$", ics, re.M)
    if zeit:
        spiel["time"] = f"{zeit[1]}:{zeit[2]}"
    if ort:
        spiel["loc"] = ort[1].strip().replace("\\,", ",").replace("\\;", ";")


def spiele_lesen(seite, name):
    """Alle Spiele eines Teams; das Ergebnis immer aus Sicht dieses Teams."""
    spiele = []
    for tag, tabelle in re.findall(r'<table id="gameDay(\d+)"(.*?)</table>', seite, re.S):
        for zeile in re.findall(r"<tr[^>]*>(.*?)</tr>", tabelle, re.S):
            roh = re.findall(r"<td[^>]*>(.*?)</td>", zeile, re.S)
            z = [text(td) for td in roh]
            if len(z) < 4 or name not in (z[1], z[3]):
                continue
            heim = z[1] == name
            gegner = z[3] if heim else z[1]
            datum = datetime.strptime(z[0].split()[-1], "%d.%m.%Y").strftime("%Y-%m-%d")
            spiel = {"sp": int(tag), "date": datum, "time": "20:00", "home": heim, "opp": gegner, "loc": ""}
            if "SPIELFREI" in gegner:
                spiel.update(opp="SPIELFREI", bye=True, home=True)
            erg = re.fullmatch(r"(\d+) ?: ?(\d+)", z[2])
            if erg and not spiel.get("bye"):
                a, b = int(erg[1]), int(erg[2])
                spiel["sa"], spiel["sb"] = (a, b) if heim else (b, a)
            nr = re.search(r"/game/(\d+)/ics|gameResult_(\d+)", zeile)
            if nr:
                spiel["id"] = nr[1] or nr[2]
            spiele.append(spiel)
    return sorted(spiele, key=lambda s: s["sp"])


def team_holen(nr):
    t = TEAMS[nr]
    spiele = spiele_lesen(laden(f"{BASIS}gameOverview_{t['kurz']}.html"), t["name"])
    if not spiele:
        raise ValueError("kein Spiel gefunden - hat sich die BDL-Seite geändert?")
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(ort_und_zeit, [s for s in spiele if "id" in s and not s.get("bye")]))
    daten = {"liga": t["liga"], "games": spiele}
    if nr != "1":  # die Tabelle der Ersten steht schon in tabelle.json
        daten["rows"] = tabelle_holen.holen(f"{BASIS}leagueTable_{t['kurz']}.html")
    return daten


def main():
    alt = json.loads(DATEI.read_text(encoding="utf-8")) if DATEI.exists() else {"teams": {}}
    teams, fehler = dict(alt["teams"]), 0
    for nr in TEAMS:
        try:
            teams[nr] = team_holen(nr)
            print(f"Team {nr}: {len(teams[nr]['games'])} Spiele")
        except (Exception, SystemExit) as e:  # bei Fehlern den alten Stand behalten
            fehler += 1
            print(f"Team {nr} fehlgeschlagen: {e}")
    if fehler == len(TEAMS):
        raise SystemExit("Kein Spielplan geholt.")
    plan = {"stand": datetime.now().strftime("%d.%m.%Y, %H:%M Uhr"), "quelle": BASIS, "teams": teams}
    DATEI.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
