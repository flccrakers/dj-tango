# Stack technique recommandée

## Runtime et application

- **Python 3.11/3.12** : typage moderne, distribution uniforme.
- **PyQt6** : widgets et intégration Qt ; `QtMultimedia` pour la lecture.
- **FastAPI + Uvicorn** : API locale typée, OpenAPI utile au développement ; Uvicorn reste lié à localhost.
- **Pydantic v2** : validation des requêtes et paramètres.
- **SQLAlchemy 2 + Alembic** : accès SQLite et migrations versionnées.

## Audio et fichiers

`librosa` pour tempo/énergie, `soundfile` pour décodage simple, `mutagen` pour tags, `ffmpeg/ffprobe` comme dépendance optionnelle pour formats étendus. `watchdog` détecte les changements. Les analyses lourdes sont isolées dans un pool borné.

## Qualité

`pytest`, `pytest-qt`, `httpx`/`TestClient`, `ruff`, `mypy`, `coverage`. Tests : domain sans I/O, API avec SQLite temporaire, UI avec fixtures Qt, smoke tests sur artefact PyInstaller.

## Packaging

PyInstaller `onedir` est souvent plus robuste avec Qt et peut être livré comme un seul dossier ; pour respecter l’expérience « un seul exécutable », préférer `onefile` après validation des temps de démarrage. Chaque OS est construit nativement. NSIS pour Windows, `dpkg-deb`/fpm pour Debian, `codesign` + `hdiutil` pour macOS.

## Dépendances indicatives

```text
PyQt6
fastapi
uvicorn[standard]
pydantic
SQLAlchemy
alembic
watchdog
librosa
soundfile
mutagen
httpx
```

Épingler les versions dans un lockfile, scanner les licences et vulnérabilités, puis mettre à jour par lot. Ne pas exiger un serveur PostgreSQL, Node ou service audio externe : l’application doit rester autonome et hors ligne.

## Décisions d’architecture

Le REST local est préféré à des appels Python directs car il impose un contrat testable et sépare UI/services, tout en conservant un déploiement monolithique. Pour une future synchronisation distante, ajouter un adaptateur sans modifier le domaine ; ne pas exposer automatiquement l’API locale sur le réseau.
