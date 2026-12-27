"""Holt die Spielpläne beider White-Tigers-Mannschaften (und die Tabelle der zweiten) von der BDL.

Aufruf:  python spielplan_holen.py
Schreibt spielplan.json. daten.json wird nie angefasst.
"""
import html
import json
import re
import time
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


# Was auf dem Papierbogen steht, aber online fehlt. Der Bogen gilt.
# (Spielnummer, Partie 1-12, Spieler): Werte
KORREKTUREN = {
    ("268299", 6, "Manuel Schmidt"): {"hf": 1},  # 27.11. Connect Panthers, Doppel: 120
}


# Falsch geschriebene Namen im Online-Spielbericht; auf den Papierbögen steht es richtig.
NAMEN = {"Lucas Stugard": "Luca Stugard"}


def laden(url):
    """Die BDL bricht Verbindungen gelegentlich ab, deshalb bis zu drei Versuche."""
    for versuch in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                return r.read().decode("utf-8", "replace")
        except OSError:
            if versuch == 2:
                raise
            time.sleep(2 + 3 * versuch)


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


def anzahl(zelle):
    """"17, 18" sind zwei Short Legs, eine leere Zelle keins."""
    return len(re.findall(r"\d+", zelle))


def bericht_lesen(seite, name):
    """Die 12 Partien eines BDL-Spielberichts aus Sicht von `name`; None, wenn er nicht vollständig ist."""
    kopf = [text(z) for z in re.findall(r"<td[^>]*>(.*?)</td>", seite.split("</thead>")[0], re.S)]
    heim = name in kopf and kopf.index(name) < kopf.index("GAST:")
    koerper = seite.split("<tbody>", 1)[-1].split("</tbody>")[0]
    partien = []
    for klasse, inhalt in re.findall(r'<tr class="(einzel|doppel)block\w+">(.*?)</tr>', koerper, re.S):
        z = [text(td) for td in re.findall(r"<td[^>]*>(.*?)</td>", inhalt, re.S)]
        if len(z) == 9:  # Einzel oder erste Zeile eines Doppels
            erg = re.fullmatch(r"(\d+) ?: ?(\d+)", z[4])
            if not erg:
                return None
            links = {"name": NAMEN.get(z[3], z[3]), "sl": anzahl(z[0]), "hf": anzahl(z[1]), "a180": anzahl(z[2])}
            rechts = {"name": NAMEN.get(z[5], z[5]), "a180": anzahl(z[6]), "hf": anzahl(z[7]), "sl": anzahl(z[8])}
            a, b = int(erg[1]), int(erg[2])
            partien.append({"doppel": klasse == "doppel", "a": a if heim else b, "b": b if heim else a,
                            "wir": [links if heim else rechts]})
        elif len(z) == 6 and partien:  # zweite Zeile: der Doppelpartner
            links = {"name": NAMEN.get(z[2], z[2]), "hf": anzahl(z[0]), "a180": anzahl(z[1]), "sl": 0}
            rechts = {"name": NAMEN.get(z[3], z[3]), "a180": anzahl(z[4]), "hf": anzahl(z[5]), "sl": 0}
            partner = links if heim else rechts
            partner["sl"] = partien[-1]["wir"][0]["sl"]  # ein Short Leg im Doppel zählt für beide
            partien[-1]["wir"].append(partner)
    return partien if len(partien) == 12 else None


def statistik(spiele, name):
    """Ergänzt jedes Spiel um Verlauf, Legs und Doppel und zählt die Werte je Spieler zusammen."""
    def holen(s):
        try:
            return bericht_lesen(laden(f"{BASIS}gameResult_{s['id']}.html"), name)
        except Exception:  # ein kaputter Bericht darf nicht alles aufhalten
            return None

    gespielt = [s for s in spiele if "sa" in s and "id" in s]
    with ThreadPoolExecutor(6) as pool:
        berichte = list(pool.map(holen, gespielt))
    spieler = {}
    for spiel, partien in zip(gespielt, berichte):
        if not partien or sum(p["a"] > p["b"] for p in partien) != spiel["sa"]:
            continue  # Bericht fehlt oder passt nicht zum Ergebnis
        spiel["g"] = "".join("1" if p["a"] > p["b"] else "0" for p in partien)
        spiel["la"] = sum(p["a"] for p in partien)
        spiel["lb"] = sum(p["b"] for p in partien)
        spiel["dbl"] = [[p["wir"][0]["name"], p["wir"][1]["name"], int(p["a"] > p["b"])]
                        for p in partien if p["doppel"] and len(p["wir"]) == 2]
        for nr, p in enumerate(partien, 1):
            for w in p["wir"]:
                for k, wert in KORREKTUREN.get((spiel["id"], nr, w["name"]), {}).items():
                    w[k] = max(w[k], wert)  # nicht doppelt zählen, falls die BDL es nachträgt
                if not w["name"]:
                    continue
                s = spieler.setdefault(w["name"], dict.fromkeys(("ew", "el", "dw", "dl", "a180", "hf", "sl"), 0))
                s[("d" if p["doppel"] else "e") + ("w" if p["a"] > p["b"] else "l")] += 1
                for k in ("a180", "hf", "sl"):
                    s[k] += w[k]
    return [{"name": n, "str": "3", "s": s} for n, s in spieler.items()]


def behalten(spiele, vorher):
    """Was diesmal nicht abrufbar war, bleibt wie beim letzten Lauf. True, wenn ein Spielbericht fehlte."""
    alt = {s["sp"]: s for s in vorher}
    bericht_fehlt = False
    for s in spiele:
        a = alt.get(s["sp"])
        if not a or a.get("opp") != s["opp"]:
            continue
        if not s["loc"] and a.get("loc"):
            s["loc"] = a["loc"]
            if a.get("date") == s["date"]:
                s["time"] = a["time"]
        if "g" in a and "g" not in s and (a.get("sa"), a.get("sb")) == (s.get("sa"), s.get("sb")):
            s.update({k: a[k] for k in ("g", "la", "lb", "dbl") if k in a})
            bericht_fehlt = True
    return bericht_fehlt


def team_holen(nr, vorher):
    t = TEAMS[nr]
    spiele = spiele_lesen(laden(f"{BASIS}gameOverview_{t['kurz']}.html"), t["name"])
    if not spiele:
        raise ValueError("kein Spiel gefunden - hat sich die BDL-Seite geändert?")
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(ort_und_zeit, [s for s in spiele if "id" in s and not s.get("bye")]))
    daten = {"liga": t["liga"], "games": spiele}
    if nr != "1":  # die Tabelle der Ersten steht schon in tabelle.json
        daten["rows"] = tabelle_holen.holen(f"{BASIS}leagueTable_{t['kurz']}.html")
        daten["players"] = statistik(spiele, t["name"])
    if behalten(spiele, vorher.get("games", [])) and vorher.get("players"):
        daten["players"] = vorher["players"]  # sonst fehlten die Werte aus diesem Bericht
    return daten


def main():
    alt = json.loads(DATEI.read_text(encoding="utf-8")) if DATEI.exists() else {"teams": {}}
    teams, fehler = dict(alt["teams"]), 0
    for nr in TEAMS:
        try:
            teams[nr] = team_holen(nr, teams.get(nr, {}))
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
