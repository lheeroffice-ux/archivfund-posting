"""Archivfund: ein Karussell (Bildpost) pro Tag aus der Warteschlange posten (läuft in GitHub Actions).

Warteschlange: queue/posts/NN_<id>/meta.json  {"post": "<id>", "folien": ["https://…/folie_01.jpg", …]}
               queue/posts/NN_<id>/caption.txt
Die Folien liegen öffentlich im Repo archivfund-medien (Instagram nimmt Bilder nur per URL).
Log: log/gepostet_posts.json. Was der PC selbst gepostet hat: queue/gepostet_posts_lokal.json.
"""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from post import POST_STUNDE, VORLAUF_AB, api, kern

QUEUE = Path("queue") / "posts"
LOKAL = Path("queue") / "gepostet_posts_lokal.json"
LOG = Path("log") / "gepostet_posts.json"


def warte_fertig(token, cid, versuche=36):
    for _ in range(versuche):
        s = api("GET", cid, token, fields="status_code,status")
        if s.get("status_code") == "FINISHED":
            return True
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            print(f"Verarbeitung fehlgeschlagen: {s.get('status')}")
            return False
        time.sleep(5)
    return False


def heute_karussell_oder_caption(uid, token, heute, caption=None):
    """Ist heute (deutsche Zeit) schon ein Karussell online? Mit caption: existiert sie schon irgendwo?"""
    d = api("GET", f"{uid}/media", token, fields="caption,timestamp,permalink,media_type", limit="25")
    for m in d.get("data", []):
        zeit = datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z").astimezone(ZoneInfo("Europe/Berlin"))
        if zeit.date().isoformat() == heute and m.get("media_type") == "CAROUSEL_ALBUM":
            return m.get("permalink") or m.get("id")
        if caption is not None and kern(m.get("caption")) == kern(caption):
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
    heute = jetzt.date().isoformat()
    if not manuell and (jetzt.hour, jetzt.minute) < (POST_STUNDE - 1, VORLAUF_AB):
        print(f"{jetzt:%H:%M} Uhr in Deutschland, Karussells ab {POST_STUNDE} Uhr.")
        return
    log = json.loads(LOG.read_text(encoding="utf-8")) if LOG.is_file() else []
    lokal = json.loads(LOKAL.read_text(encoding="utf-8")) if LOKAL.is_file() else []
    erledigt = {e["post"] for e in log + lokal}

    schon = heute_karussell_oder_caption(uid, token, heute)
    if schon:
        print(f"Heute ist schon ein Karussell online ({schon}).")
        return

    kandidat = None
    for m in sorted(QUEUE.glob("*/meta.json")) if QUEUE.is_dir() else []:
        meta = json.loads(m.read_text(encoding="utf-8"))
        if meta["post"] in erledigt or (m.parent / "STOPP.txt").exists():
            continue
        caption = (m.parent / "caption.txt").read_text(encoding="utf-8")
        if heute_karussell_oder_caption(uid, token, "-", caption):
            print(f"{meta['post']} ist schon auf Instagram (gleiche Caption), übersprungen.")
            continue
        kandidat = (meta, caption)
        break
    if not kandidat:
        print("Kein Karussell in der Warteschlange.")
        return

    meta, caption = kandidat
    print(f"Karussell {meta['post']}, {len(meta['folien'])} Folien" + (" [TROCKEN]" if trocken else ""))
    kinder = [api("POST", f"{uid}/media", token, image_url=url, is_carousel_item="true")["id"]
              for url in meta["folien"]]
    if not all(warte_fertig(token, k) for k in kinder):
        sys.exit("Eine Folie wurde nicht verarbeitet (URL öffentlich erreichbar?).")
    eltern = api("POST", f"{uid}/media", token, media_type="CAROUSEL", children=",".join(kinder),
                 caption=caption)["id"]
    if not warte_fertig(token, eltern):
        sys.exit("Karussell wurde nicht verarbeitet.")
    if trocken:
        print("TROCKEN: verarbeitet, nicht veröffentlicht.")
        return
    if not manuell:
        warte_bis_post_zeit()
    schon = heute_karussell_oder_caption(uid, token, heute)
    if schon:
        print(f"Nicht veröffentlicht: inzwischen ist heute schon ein Karussell online ({schon}).")
        return
    m = api("POST", f"{uid}/media_publish", token, creation_id=eltern)
    info = api("GET", m["id"], token, fields="permalink,timestamp")
    log.append({"post": meta["post"], "media_id": m["id"], "permalink": info.get("permalink"),
                "datum": info.get("timestamp"), "datum_berlin": heute, "quelle": "github"})
    LOG.parent.mkdir(exist_ok=True)
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Gepostet: {info.get('permalink')}")


if __name__ == "__main__":
    main()
