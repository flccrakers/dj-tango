# Tango Milonga Manager

Application de gestion musicale pour milongas, distribuée comme **un seul exécutable par système d’exploitation**. L’architecture est unifiée : une interface PyQt6 lance un serveur FastAPI local embarqué dans le même processus applicatif (ou dans un thread contrôlé), sans service externe requis.

## Objectifs

- Organiser une bibliothèque tango, vals, milonga et cortinas.
- Composer, prévisualiser et piloter une milonga en temps réel.
- Analyser les fichiers audio pour accélérer le tri et la recherche.
- Importer/exporter des playlists M3U et des projets JSON.
- Fonctionner hors ligne et conserver toutes les données dans SQLite.

## Architecture cible

```text
┌─────────────────────────── Exécutable unique ───────────────────────────┐
│ PyQt6 UI ── HTTP/IPC localhost ── FastAPI embarqué ── Services métier  │
│   │                 (port éphémère)            │                         │
│ Audio player        ├── SQLAlchemy/SQLite      ├── Watchdog             │
│ QtMultimedia        ├── analyse audio         └── import/export         │
└─────────────────────────────────────────────────────────────────────────┘
          Fichiers musique + projet SQLite + préférences utilisateur
```

Le frontend ne lit jamais directement les tables : il consomme l’API interne. Le serveur écoute uniquement `127.0.0.1`, avec un jeton de session généré au démarrage.

## Stack technique

| Couche | Choix recommandé | Rôle |
|---|---|---|
| Langage | Python 3.11+ | code applicatif portable |
| UI | PyQt6, QtMultimedia | fenêtres, thème, lecture audio |
| API locale | FastAPI + Uvicorn | contrat entre UI et services |
| Données | SQLite + SQLAlchemy 2 | persistance embarquée |
| Validation | Pydantic v2 | DTO et paramètres |
| Fichiers | Watchdog | surveillance de la bibliothèque |
| Audio | librosa/soundfile, ffprobe optionnel | BPM, durée, caractéristiques |
| Packaging | PyInstaller | exécutable autonome |

## Installation rapide (développement)

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell : .venv\Scripts\Activate.ps1
pip install -r requirements.txt  # incl. PyQt6
python -m dj_tango
```

Au premier lancement, choisir le répertoire musical. La base est créée dans le dossier de données utilisateur de la plateforme.

## Construire les installeurs

Chaque installeur se construit **sur son propre système** (PyInstaller ne fait pas de compilation croisée). Dans tous les cas, depuis la racine du projet, avec un environnement virtuel contenant les dépendances et PyInstaller :

```bash
python -m venv .venv
source .venv/bin/activate            # Windows : .venv\Scripts\Activate.ps1
pip install -r requirements.txt pyinstaller
```

| Système | Prérequis | Commande | Résultat |
|---|---|---|---|
| Linux (Debian/Ubuntu) | `dpkg-deb` | `packaging/linux/build_deb.sh` | `dist/tango-milonga-manager_<version>_<arch>.deb` |
| Windows | [NSIS](https://nsis.sourceforge.io) (`winget install NSIS.NSIS`) | `packaging\windows\build_installer.ps1` | `dist\TangoMilongaManager-<version>-setup.exe` |
| macOS | outils en ligne de commande Xcode | `packaging/macos/build_dmg.sh` | `dist/TangoMilongaManager-<version>-<arch>.dmg` |

Chaque build écrit aussi un fichier `.sha256` à côté de l'installeur. La version est lue dans `pyproject.toml`.

### Linux : `.deb`

```bash
packaging/linux/build_deb.sh
sudo apt install ./dist/tango-milonga-manager_1.0.0_amd64.deb     # installer
sudo apt remove tango-milonga-manager                              # désinstaller
```

### Windows : `.exe` (installeur NSIS)

```powershell
packaging\windows\build_installer.ps1
```

### macOS : `.dmg`

```bash
packaging/macos/build_dmg.sh                                       # signature ad hoc (usage local)

# distribution publique (compte Apple Developer) : signature + notarisation
xcrun notarytool store-credentials AC_PROFILE --apple-id ... --team-id ... --password <mot de passe d'application>
SIGN_IDENTITY="Developer ID Application: Nom (TEAMID)" NOTARY_PROFILE=AC_PROFILE packaging/macos/build_dmg.sh
```

### Icône

L'image source est `packaging/assets/dj-tango.jpeg` (carrée, 512 px minimum). Après l'avoir changée, régénérer toutes les icônes (PNG, `.ico` multi-tailles, icône de fenêtre) avant de construire :

```bash
python packaging/make_icon.py
```

Détails (variables d'environnement, signature, validation de release) : `docs/installation.md`.

## Structure proposée

```text
src/dj_tango/
  __main__.py            # bootstrap, instance unique, arrêt propre
  app.py                 # composition PyQt + serveur embarqué
  api/                   # routes FastAPI et schémas Pydantic
  domain/                # milongas, tandas, cortinas, règles métier
  db/                    # modèles, migrations, repositories
  audio/                 # scan, métadonnées, analyse en arrière-plan
  watcher/               # Watchdog et file d’événements
  ui/                    # fenêtres, modèles Qt, lecteur
  i18n/                  # catalogues fr/en/es/it/de
resources/               # icônes, traductions, styles
tests/                   # tests unitaires, API et UI
packaging/               # .spec, NSIS, .deb, scripts macOS
```

## Flux de démarrage

1. Initialiser chemins et journalisation.
2. Ouvrir/migrer SQLite.
3. Démarrer les services métier et le watcher.
4. Démarrer Uvicorn sur un port local éphémère.
5. Créer `QApplication`, connecter le client API et afficher la fenêtre.
6. À la fermeture, arrêter le watcher, le serveur et les tâches audio.

## Qualité et sécurité

API limitée à localhost, validation stricte des chemins, pas d’exécution de commandes provenant des métadonnées, sauvegarde avant migration, et écriture atomique des exports. Voir `agent.md`, `backend.md` et `installation.md`.
