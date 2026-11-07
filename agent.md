# Guide technique pour agents

Ce document décrit les contrats stables utilisés par les agents de développement et d’automatisation.

## Schéma de composants

```text
UI Qt ── ApiClient ──> /api/v1 ──> routers ──> use cases ──> repositories ──> SQLite
                                      │             ├── AudioAnalyzer (worker)
                                      │             └── LibraryWatcher (events)
```

Les agents doivent modifier la couche la plus basse possible : la UI ne contient pas de logique SQL ; les routes orchestrent, les use cases décident, les repositories persistent.

## API REST interne

Base URL : `http://127.0.0.1:{port}/api/v1`. Header obligatoire : `X-Session-Token`.

| Méthode | Route | But |
|---|---|---|
| GET | `/health` | état du serveur et version de schéma |
| GET | `/tracks?query=&kind=&page=` | recherche paginée |
| GET | `/tracks/{id}` | détail d'une piste |
| PATCH | `/tracks/{id}`, `/tracks` | modifier les tags (titre, artiste, album, date) et `kind` ; `/tracks` prend `{ids, changes}` et renvoie `{tracks, failed}` ; les valeurs calculées sont refusées (422) |
| POST | `/tracks/{id}/analyze` | lancer/relancer analyse audio |
| GET/POST/PATCH/DELETE | `/milongas[/{id}]` | CRUD d’une milonga |
| POST | `/milongas/{id}/reorder` | réordonner les tandas |
| POST | `/milongas/{id}/export` | exporter M3U/JSON |
| POST | `/import` | importer projet JSON ou M3U |
| GET/PATCH | `/settings` | lire/modifier paramètres |
| GET | `/events` | événements récents de scan/analyse |

Exemple de réponse :

```json
{"data":{"id":"m-01","name":"Noche de viernes","status":"draft","tandas":[]},"request_id":"8a7..."}
```

Erreurs : `400` validation, `404` absent, `409` conflit métier, `422` schéma, `500` erreur inattendue. Chaque réponse d’erreur contient `code`, `message` et `request_id`.

## Base SQLite

```text
tracks(id UUID PK, path TEXT UNIQUE, title TEXT, artist TEXT, album TEXT,
       kind TEXT, duration_ms INTEGER, bpm REAL, energy REAL, key TEXT,
       fingerprint TEXT, analyzed_at DATETIME, created_at DATETIME)
milongas(id UUID PK, name TEXT, venue TEXT, starts_at DATETIME,
         language TEXT, notes TEXT, created_at DATETIME, updated_at DATETIME)
tandas(id UUID PK, milonga_id FK, position INTEGER, kind TEXT, label TEXT,
       color TEXT, duration_ms INTEGER)
tanda_tracks(tanda_id FK, track_id FK, position INTEGER, PK(tanda_id,track_id))
settings(key TEXT PK, value_json TEXT, updated_at DATETIME)
```

Contraintes : `tracks.path` unique, positions non négatives, une tanda doit avoir 1–5 pistes selon sa politique, suppression en cascade contrôlée. Les migrations sont versionnées et transactionnelles.

## Analyse audio

Pipeline asynchrone et idempotent :

```text
fichier stable → durée/codec → mono 22 050 Hz → tempo → énergie/key → hash → UPDATE tracks
```

- Ignorer un fichier modifié depuis moins de 2 secondes.
- Le BPM est une estimation ; conserver `bpm_confidence` dans les métadonnées extensibles.
- Ne jamais bloquer le thread UI : `QThreadPool`/executor côté backend.
- Rejouer si `mtime` ou empreinte change.

Règle indicative d’ordonnancement : grouper par `kind`, proximité de BPM et énergie ; laisser l’utilisateur valider chaque tanda.

## Écran satellite

`ui/satellite_model.py` calcule ce qui s'affiche (tanda courante, position `n/N`, prochaine tanda, auteurs) à
partir de la file du `PlayerController` ; `ui/satellite.py` le dessine ; `ui/screens.py` choisit l'écran
(`satellite.screen` : `auto`, `current` ou un nom d'écran). Le type de tanda vient du `kind` de chaque morceau.

## Couleurs et langues

Couleurs sémantiques (valeurs par défaut) : tango `#D65A4A`, vals `#4C8DCC`, milonga `#C89B3C`, cortina `#737B87`, sélection `#E8D7A8`. Contraste texte AA minimum ; le thème sombre ne doit pas dépendre d’une couleur seule (ajouter libellé/icône).

Catalogue initial : `fr`, `en`, `es`, `it`, `de`. Les clés sont stables (`milonga.create`, `track.analyze`) et les paramètres utilisateur stockent uniquement le code langue. Fallback : langue choisie → anglais → clé.

## Règles pour agents

- Ajouter une migration et un test pour tout changement de schéma.
- Ne pas exposer de route sans schéma Pydantic et test de statut.
- Ne pas réordonner implicitement les pistes sans événement d’audit.
- Documenter tout nouveau paramètre dans `parameters.md`.
