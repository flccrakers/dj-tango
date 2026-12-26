# Spécifications backend

## Processus FastAPI embarqué

Le backend est une application FastAPI montée dans le même package que PyQt. Uvicorn est lancé dans un thread dédié avec boucle asyncio dédiée ; il est arrêté avant destruction de `QApplication`. Le port est choisi à `0`, puis transmis au client UI. Aucun bind public.

```python
config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
server = uvicorn.Server(config)
thread = threading.Thread(target=server.run, daemon=True)
thread.start()
# publier le port réellement lié via un objet StartupState
```

## Endpoints et logique métier

Les routes `/tracks` délèguent à `TrackService.search`, filtrent par texte, type, BPM et état d’analyse, puis renvoient pagination et `total`. Le tri est optionnel : `sort` (`title`, `artist`, `date`, `kind`, `bpm`, `energy`, `key`, `duration`, `lead`, `trail`, `status`) et `order` (`asc` par défaut, ou `desc`). Le texte se compare sans tenir compte de la casse, les valeurs vides sont toujours en dernier, et sans `sort` l'ordre reste celui d'ajout. Une colonne inconnue renvoie 400. `POST /tracks/delete` supprime d'abord le fichier (chemin résolu et vérifié sous `music_root`, un fichier déjà absent est toléré), puis dans une transaction les `tanda_tracks` concernés (positions recompactées) et la ligne `tracks` ; l'analyse en cours est annulée. `/milongas` utilise une transaction pour créer la milonga et ses tandas. `/reorder` vérifie qu’une permutation contient chaque position exactement une fois.

Les exports sont écrits dans un fichier temporaire du même volume, puis renommés. Les chemins M3U sont relatifs à la racine choisie quand cela est possible.

## Analyse audio

Implémentation recommandée : `soundfile`/`librosa` pour formats supportés ; `ffprobe` facultatif pour métadonnées complémentaires. Limiter la mémoire, traiter par lots, journaliser les erreurs par piste.

```python
async def analyze_track(track_id):
    track = repo.get(track_id)
    if not is_stable(track.path):
        return AnalysisResult.skipped("file_not_stable")
    samples, sr = load_mono(track.path, target_sr=22050)
    bpm, confidence = estimate_tempo(samples, sr)
    energy = rms_energy(samples)
    return repo.save_analysis(track_id, bpm=bpm, bpm_confidence=confidence,
                              energy=energy, analyzed_at=utcnow())
```

L’analyse est annulable, reprise après crash et limitée par un sémaphore configurable. Les exceptions n’arrêtent pas le scan global.

## SQLite et concurrence

Une connexion par thread, `PRAGMA foreign_keys=ON`, transactions courtes, WAL activé si supporté. Les workers écrivent par petits lots. Éviter de passer des objets SQLAlchemy entre threads. Une sauvegarde `.sqlite.bak` est créée avant migration.

## Watchdog

`Observer` surveille récursivement les répertoires configurés. Le handler met les événements dans une file dédupliquée par chemin ; un debouncer attend 500 ms puis vérifie taille et mtime avant d’insérer/mettre à jour la piste. Les extensions ignorées sont configurables (`.tmp`, fichiers cachés, playlists temporaires).

```text
created/modified → debounce → stable? → metadata → upsert track → queue analysis
moved            → update path
deleted          → mark missing (ne pas supprimer immédiatement)
```

Après un scan complet, marquer les pistes absentes et proposer une purge explicite. Les événements sont publiés au frontend via polling `/events` (SSE ultérieur possible).

## Configuration, logs et erreurs

Les paramètres sont validés au démarrage. Les logs rotatifs contiennent timestamp, niveau, composant et `request_id`, sans chemins sensibles si le mode confidentialité est actif. Les erreurs internes sont génériques côté UI mais détaillées dans le log local.
