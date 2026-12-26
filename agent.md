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
| GET | `/tracks/year-suggestions` | morceaux sans date pour lesquels Discogs ne propose qu'un autre orchestre / un titre proche : `{items:[{id,title,artist,path,candidates:[{artist,title,year,score,same_artist}]}]}` |
| POST | `/tracks/year-suggestions/dismiss` | `{ids}` : abandonne les propositions ; les accepter = `PATCH /tracks` avec `date` (et `artist`) |
| GET | `/tracks/year-suggestions` | morceaux sans date pour lesquels Discogs ne propose qu'un autre orchestre / un titre proche : `{items:[{id,title,artist,path,candidates:[{artist,title,year,score,same_artist}]}]}` |
| POST | `/tracks/year-suggestions/dismiss` | `{ids}` : abandonne les propositions ; les accepter = `PATCH /tracks` avec `date` (et `artist`) |
| POST | `/tracks/delete` | `{ids}` : supprime les fichiers du disque (uniquement sous `music_root`, sans corbeille) puis les lignes `tracks` et leurs entrées de tandas ; renvoie `{deleted, failed:[{id, reason}]}` (`not_found`, `path_outside_root`, `delete_failed`) |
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

- Si `discogs.token` est défini et que le morceau n'a pas de date, l'année est cherchée sur Discogs (voir `docs/parameters.md`) ; un échec n'invalide pas l'analyse.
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

## Numéro de version

- La version de l'application est affichée dans le titre de la fenêtre (`Milongería v<version>`), renvoyée par `GET /health` et utilisée par les installeurs.
- Source unique : `version` de `pyproject.toml`. `src/dj_tango/__init__.py` (`__version__`) et l'exemple de `packaging/windows/installer.nsi` doivent porter la même valeur ; un test (`tests/test_version.py`) échoue sinon.
- **À chaque demande de modification de l'utilisateur, l'agent augmente la version avant de terminer** : `1.N.0` → `1.(N+1).0` pour une évolution ou une correction (changement de comportement, nouvelle fonction, bug), `X.0.0` seulement si l'utilisateur annonce une rupture majeure. Les questions, analyses et explications sans modification de fichier ne changent pas la version.
- Ajouter dans la même passe une entrée en tête de `CHANGELOG.md` (section `## <nouvelle version>`) qui décrit la modification en une ou deux lignes.

## Nom du logiciel

- Nom affiché à l'utilisateur : **Milongería** (avec l'accent sur le « i » : titre de fenêtre, `app.title`, nom d'application Qt, `Name=` du `.desktop`, `CFBundleDisplayName`).
- Nom technique, sans accent : **Milongeria** (exécutable, paquet `.deb`, installeurs, fichiers `.desktop`, documentation, User-Agent, identifiants système).
- Identifiant du bundle macOS : `org.milongeria.app`. Ne plus le modifier une fois un build macOS distribué (les préférences système y sont attachées).
- Ne pas renommer le paquet Python `dj_tango`, le projet `dj-tango` de `pyproject.toml` ni le dossier de données `dj-tango` : cela casserait les installations existantes.

## Commits

- **À chaque modification demandée, l'agent crée un commit** une fois les tests passés, avec le changement de version et l'entrée du `CHANGELOG.md` dans le même commit.
- Message court, à l'impératif, en anglais comme l'historique (`Add ...`, `Fix ...`), qui décrit la modification et non la version.
- Ne stager que les fichiers de la modification (pas de `git add -A` aveugle) ; ne jamais committer `dist/`, `build/` ni de secret (jeton Discogs). Pas de `--amend`, de force-push ni de push sans demande explicite.
