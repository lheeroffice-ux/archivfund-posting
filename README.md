# archivfund-posting

Postet jeden Tag um 17 Uhr (deutsche Zeit) das nächste fertige Reel von @archivfund, auch wenn Lucas' PC aus ist.

- **main:** `post.py` und der Zeitplan (`.github/workflows/posten.yml`)
- **queue:** fertige, vom Prüfer freigegebene Folgen. Wird vom PC mit `python tools/faceless/cloud.py sync` ersetzt.
- **log:** `gepostet.json`, wird nach jedem Post ergänzt.

Test ohne Veröffentlichung: Actions → „Archivfund posten“ → „Run workflow“ (Häkchen „Nur testen“ bleibt an).
Ist der Vorrat leer, schlägt der Lauf fehl und GitHub schickt eine Mail.
Secrets: `IG_ACCESS_TOKEN`, `IG_USER_ID`.
