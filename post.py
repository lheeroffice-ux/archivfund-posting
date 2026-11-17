"""Postet das nächste fertige Archivfund-Reel auf Instagram (läuft in GitHub Actions).

Ordner (vom Workflow ausgecheckt):
  queue/  Branch "queue": je Folge ein Ordner NN_<id>/ mit folge.mp4, caption.txt, meta.json.
          Wird nur vom PC (tools/faceless/cloud.py sync) per Force-Push ersetzt.
  log/    Branch "log": gepostet.json. Wird nur von hier aus ergänzt.

Umgebung: IG_ACCESS_TOKEN, IG_USER_ID (GitHub-Secrets), TROCKEN=true (nur hochladen, nicht
veröffentlichen), MANUELL=true (Uhrzeit- und Einmal-pro-Tag-Prüfung überspringen).
Gepostet wird um 17 Uhr deutscher Zeit, höchstens eine Folge pro Tag.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

QUEUE = Path("queue")
LOG = Path("log") / "gepostet.json"
VER = "v23.0"
POST_STUNDE = 17
VORLAUF_AB = 30   # Upload ab 16:30, veröffentlicht wird um 17:00


def http(url, methode="GET", daten=None, roh=None, header=None, timeout=120):
    body = urllib.parse.urlencode(daten).encode() if daten is not None else roh
    h = {"User-Agent": "archivfund-posting/1.0"}
    h.update(header or {})
    if daten is not None:
        h["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=h, method=methode)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def api(methode, pfad, token, **daten):
    host = "graph.facebook.com" if token.startswith("EAA") else "graph.instagram.com"
    url = f"https://{host}/{VER}/{pfad}"
    if methode == "GET":
        st, inhalt = http(url + "?" + urllib.parse.urlencode({**daten, "access_token": token}))
    else:
        st, inhalt = http(url, "POST", daten={**daten, "access_token": token})
    d = json.loads(inhalt or b"{}")
    if st != 200 or "error" in d:
        sys.exit(f"Instagram-Fehler {st}: {json.dumps(d, ensure_ascii=False)[:500]}")
    return d


def kern(text):
    """Erste 80 Zeichen der Caption ohne Leerraum-Unterschiede, zum Wiedererkennen auch bei kleinen Änderungen."""
    return " ".join((text or "").split())[:80].lower()


def captions_auf_instagram(uid, token):
    d = api("GET", f"{uid}/media", token, fields="caption", limit="25")
    return {kern(m.get("caption")) for m in d.get("data", []) if m.get("caption")}


def heute_schon_auf_instagram(uid, token, heute, caption):
    """Fragt Instagram selbst, ob heute (deutsche Zeit) schon ein Beitrag online ist oder dieselbe Caption.

    Schutz gegen Doppelposts: Am 12.11. lief ein verspäteter GitHub-Lauf parallel zum Post vom PC und
    kannte dessen Eintrag noch nicht. Die eigenen Logs reichen deshalb nicht, Instagram ist die Wahrheit.
    """
    d = api("GET", f"{uid}/media", token, fields="caption,timestamp,permalink,media_type,media_product_type",
            limit="15")
    for m in d.get("data", []):
        zeit = datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z").astimezone(ZoneInfo("Europe/Berlin"))
        # nur Reels zählen fürs Tageslimit, ein Karussell am selben Tag ist erlaubt (seit 16.11.)
        reel = m.get("media_product_type") == "REELS" or m.get("media_type") == "VIDEO"
        if (zeit.date().isoformat() == heute and reel) or (m.get("caption") or "").strip() == caption.strip():
            return m.get("permalink") or m.get("id")
    return None



def warte_bis_post_zeit():
    """Hochgeladen wird ab 16:30 (Metas Upload lehnt oft zufällig ab, jeder Fehlversuch kostet Minuten),
    veröffentlicht erst um Punkt 17 Uhr deutscher Zeit (seit 17.11.)."""
    while True:
        jetzt = datetime.now(ZoneInfo("Europe/Berlin"))
        if jetzt.hour >= POST_STUNDE:
            return
        rest = (jetzt.replace(hour=POST_STUNDE, minute=0, second=0, microsecond=0) - jetzt).total_seconds()
        print(f"Fertig verarbeitet, warte bis {POST_STUNDE}:00 Uhr ({rest / 60:.0f} min).", flush=True)
        time.sleep(min(rest + 1, 60))


def main():
    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    uid = os.environ.get("IG_USER_ID", "").strip()
    trocken = os.environ.get("TROCKEN", "false").lower() == "true"
    manuell = os.environ.get("MANUELL", "false").lower() == "true"
    if not token or not uid:
        sys.exit("Secrets IG_ACCESS_TOKEN / IG_USER_ID fehlen.")

    jetzt = datetime.now(ZoneInfo("Europe/Berlin"))
    log = json.loads(LOG.read_text(encoding="utf-8")) if LOG.is_file() else []
    # was der PC selbst gepostet hat (von cloud.py sync mitgeschickt), zählt mit
    lokal_datei = QUEUE / "gepostet_lokal.json"
    lokal = json.loads(lokal_datei.read_text(encoding="utf-8")) if lokal_datei.is_file() else []
    heute = jetzt.date().isoformat()
    alle = log + lokal
    if not manuell:
        if (jetzt.hour, jetzt.minute) < (POST_STUNDE - 1, VORLAUF_AB):
            print(f"{jetzt:%H:%M} Uhr in Deutschland, gepostet wird ab {POST_STUNDE} Uhr.")
            return
        if any(e.get("datum_berlin") == heute or str(e.get("datum", "")).startswith(heute) for e in alle):
            print("Heute wurde schon gepostet.")
            return

    erledigt = {e["folge"] for e in alle}
    kandidaten = sorted(p for p in QUEUE.glob("*/meta.json")) if QUEUE.is_dir() else []
    # Folgen, die Lucas schon von Hand (z. B. in der Instagram-App eingeplant) gepostet hat, überspringen
    online = captions_auf_instagram(uid, token)
    folge = None
    for m in kandidaten:
        meta = json.loads(m.read_text(encoding="utf-8"))
        if meta["folge"] in erledigt or (m.parent / "STOPP.txt").exists():
            continue
        if kern((m.parent / "caption.txt").read_text(encoding="utf-8")) in online:
            print(f"{meta['folge']} ist schon auf Instagram (gleiche Caption), übersprungen.")
            continue
        folge = (m.parent, meta)
        break
    if not folge:
        # Fehlercode -> GitHub schickt eine Mail, damit Lucas merkt, dass der Vorrat leer ist
        sys.exit("Vorrat leer: keine fertige Folge in der Warteschlange. PC einschalten, damit neue produziert werden.")

    ordner, meta = folge
    video = ordner / "folge.mp4"
    caption = (ordner / "caption.txt").read_text(encoding="utf-8")
    schon = heute_schon_auf_instagram(uid, token, heute, caption)
    if schon:
        print(f"Nicht gepostet: heute ist schon etwas online bzw. dieselbe Caption existiert ({schon}).")
        return
    print(f"Folge {meta['folge']} ({meta.get('variante')}), {video.stat().st_size / 1e6:.1f} MB"
          + (" [TROCKEN: wird nicht veröffentlicht]" if trocken else ""))

    # Metas Upload-Server meldet oft "ProcessingFailedError" (400), verarbeitet das Video aber trotzdem
    # (am 12.11. so passiert). Deshalb auch nach einer Ablehnung bis 5 min auf FINISHED warten und erst
    # dann einen neuen Container versuchen, höchstens 4-mal.
    cid = None
    groesse = video.stat().st_size
    for versuch in range(1, 5):
        # Titelbild (seit 17.11.): sonst zeigt das Profil nur schwarze Kacheln (Video blendet aus Schwarz ein)
        extra = {"cover_url": meta["cover_url"]} if meta.get("cover_url") else {}
        kandidat = api("POST", f"{uid}/media", token, media_type="REELS", upload_type="resumable",
                       caption=caption, share_to_feed="true", **extra)["id"]
        st, inhalt = http(f"https://rupload.facebook.com/ig-api-upload/{VER}/{kandidat}", "POST",
                          roh=video.read_bytes(), timeout=600,
                          header={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(groesse),
                                  "Content-Type": "application/octet-stream"})
        ok = st == 200
        print(f"Versuch {versuch}: Upload {'ok' if ok else f'abgelehnt ({st})'}")
        if not ok:
            print(f"  Antwort: {inhalt[:300]!r}")
        for _ in range(60 if ok else 30):
            s = api("GET", kandidat, token, fields="status_code,status")
            if s.get("status_code") == "FINISHED":
                cid = kandidat
                break
            if s.get("status_code") in ("ERROR", "EXPIRED"):
                print(f"Verarbeitung fehlgeschlagen: {s.get('status')}")
                break
            time.sleep(10)
        if cid:
            break
        time.sleep(15)
    if not cid:
        sys.exit("Upload nach 4 Versuchen nicht geklappt.")

    if trocken:
        print("Upload und Verarbeitung ok. TROCKEN: media_publish nicht aufgerufen, nichts veröffentlicht.")
        return
    # Der Upload dauert Minuten, in der Zeit kann woanders gepostet worden sein: direkt davor nochmal prüfen.
    if not manuell:
        warte_bis_post_zeit()
    schon = heute_schon_auf_instagram(uid, token, heute, caption)
    if schon:
        print(f"Nicht veröffentlicht: inzwischen ist heute schon etwas online ({schon}).")
        return
    m = api("POST", f"{uid}/media_publish", token, creation_id=cid)
    info = api("GET", m["id"], token, fields="permalink,timestamp")
    log.append({"folge": meta["folge"], "variante": meta.get("variante"), "media_id": m["id"],
                "permalink": info.get("permalink"), "datum": info.get("timestamp"),
                "datum_berlin": heute, "quelle": "github"})
    LOG.parent.mkdir(exist_ok=True)
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Gepostet: {info.get('permalink')}")


if __name__ == "__main__":
    main()
