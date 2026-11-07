# Installation et distribution

## Prérequis de développement

Python 3.10+ (3.11+ recommandé), Git, outils de compilation des dépendances audio si nécessaires. Installer les dépendances :

```bash
python -m venv .venv
source .venv/bin/activate       # macOS/Linux
# .venv\Scripts\Activate.ps1 # Windows
pip install -r requirements.txt
python -m dj_tango              # interface graphique
python -m dj_tango --headless   # API seule (affiche port et jeton)
```

## Principe du packaging

PyInstaller n'est pas un cross-compiler : chaque installeur se construit **sur son OS cible**. Tous les builds partagent les mêmes fichiers, dans `packaging/` :

| Fichier | Rôle |
|---|---|
| `launcher.py` | Point d'entrée PyInstaller (import absolu du paquet, sortie nulle si pas de console) |
| `dj_tango.spec` | Spec PyInstaller onedir, commun aux 3 OS (migrations Alembic, ressources, bundle `.app` macOS) |
| `assets/dj-tango.jpeg` | Image source de l'icône (carrée, 512 px minimum) |
| `assets/dj-tango.png` / `-1024.png` / `.ico` | Icônes générées par `make_icon.py` (le `.icns` est généré sur macOS par `build_dmg.sh`) |
| `linux/`, `windows/`, `macos/` | Scripts et ressources de chaque installeur |

Pour changer l'icône, remplacer `packaging/assets/dj-tango.jpeg` puis régénérer toutes les icônes (le disque est détouré de son fond blanc automatiquement) :

```bash
python packaging/make_icon.py
```

Installer PyInstaller dans le venv avant tout build :

```bash
pip install pyinstaller
```

Le mode **onedir** est utilisé (plus robuste avec Qt que onefile). L'icône de fenêtre est `src/dj_tango/ui/resources/dj-tango.png`. La base utilisateur est créée hors du bundle, dans le répertoire de données de l'OS (surchargeable avec `DJ_TANGO_DATA_DIR`) :

- Linux : `$XDG_DATA_HOME` ou `~/.local/share/dj-tango`
- Windows : `%APPDATA%\dj-tango`
- macOS : `~/Library/Application Support/dj-tango`

Les installeurs et désinstalleurs ne suppriment jamais ce répertoire.

Pour produire uniquement l'application sans installeur :

```bash
pyinstaller packaging/dj_tango.spec --clean --noconfirm
# résultat : dist/TangoMilongaManager/ (Linux, Windows) ou dist/TangoMilongaManager.app (macOS)
```

## Linux : .deb

Prérequis : Linux avec `dpkg-deb` (Debian/Ubuntu). Construire sur la plus ancienne distribution supportée : le binaire dépend de la glibc de la machine de build.

```bash
packaging/linux/build_deb.sh
# résultat : dist/tango-milonga-manager_<version>_<arch>.deb (+ .sha256)
```

Variable optionnelle : `PYTHON` (défaut `.venv/bin/python`). Le script lit la version dans `pyproject.toml`, lance PyInstaller, puis assemble le paquet :

- application dans `/opt/tango-milonga-manager/`, lien `/usr/bin/tango-milonga-manager`
- entrée de menu `/usr/share/applications/tango-milonga-manager.desktop`
- icône `/usr/share/icons/hicolor/512x512/apps/tango-milonga-manager.png`
- dépendances système déclarées : `libgl1`, `libxkbcommon-x11-0`, `libxcb-cursor0`, `libpulse0`

```bash
sudo apt install ./dist/tango-milonga-manager_1.0.0_amd64.deb
sudo apt remove tango-milonga-manager
```

## Windows : NSIS

Prérequis : Windows, venv avec dépendances et PyInstaller, [NSIS](https://nsis.sourceforge.io) (`winget install NSIS.NSIS`).

```powershell
packaging\windows\build_installer.ps1
# résultat : dist\TangoMilongaManager-<version>-setup.exe (+ .sha256)
```

Variable optionnelle : `PYTHON` (défaut `.venv\Scripts\python.exe`). Le script NSIS `packaging/windows/installer.nsi` installe dans `Program Files\Tango Milonga Manager`, crée les raccourcis (menu Démarrer, bureau), enregistre la désinstallation (Ajout/Suppression de programmes) et propose l'assistant en fr, en, es, it et de.

Signature en publication (sinon avertissement SmartScreen) :

```powershell
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a dist\TangoMilongaManager-<version>-setup.exe
```

## macOS : .app/.dmg

Prérequis : macOS, venv avec dépendances et PyInstaller, outils en ligne de commande Xcode (`sips`, `iconutil`, `codesign`, `hdiutil`).

```bash
packaging/macos/build_dmg.sh
# résultat : dist/TangoMilongaManager-<version>-<arch>.dmg (+ .sha256)
```

Variables optionnelles :

| Variable | Effet |
|---|---|
| `PYTHON` | Interpréteur (défaut `.venv/bin/python`) |
| `TARGET_ARCH` | `arm64`, `x86_64` ou `universal2` (défaut : natif ; `universal2` exige des wheels universels, non garanti pour numba/librosa) |
| `SIGN_IDENTITY` | Identité `Developer ID Application: Nom (TEAMID)` ; par défaut signature ad-hoc |
| `NOTARY_PROFILE` | Profil trousseau `notarytool` ; active la notarisation et l'agrafage |

Distribution publique (compte Apple Developer requis) :

```bash
xcrun notarytool store-credentials AC_PROFILE --apple-id ... --team-id ... --password <mot de passe d'application>
SIGN_IDENTITY="Developer ID Application: Nom (TEAMID)" NOTARY_PROFILE=AC_PROFILE packaging/macos/build_dmg.sh
```

Sans signature Developer ID, Gatekeeper bloque l'application : l'utilisateur doit faire clic droit puis « Ouvrir ». Les droits du hardened runtime (JIT, mémoire exécutable, bibliothèques non signées) sont dans `packaging/macos/entitlements.plist`. Construire séparément sur Apple Silicon et Intel si `universal2` n'est pas possible.

## Validation de release

Lancer les smoke tests sur une machine sans Python : démarrage, création de la DB, health, scan, lecture, export. Vérifier :

- le mode `--headless` (API, base créée dans le répertoire de données, migrations appliquées) ;
- la présence des plugins Qt Multimedia (FFmpeg) dans le bundle ;
- l'icône (fenêtre, menu, raccourcis) ;
- les permissions de fichiers et l'absence de serveur externe ;
- la mise à jour sans écrasement de la base utilisateur.

Produire les checksums SHA-256 (générés par les scripts) et signer les exécutables et installeurs en publication.

État des tests : seul l'installeur Linux a été construit et testé (démarrage headless et UI offscreen). Les scripts Windows et macOS n'ont pas encore été exécutés sur leur plateforme.
