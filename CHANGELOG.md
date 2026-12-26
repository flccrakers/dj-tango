# Changelog

## 1.6.0

- Clic droit sur un morceau de la bibliothèque : « Copier l'artiste » et « Copier le titre » séparément (une ligne par morceau sélectionné).

## 1.5.0

- Clic droit sur un morceau de la bibliothèque : « Copier l'artiste et le titre » (`Artiste - Titre`, une ligne par morceau sélectionné) dans le presse-papiers.

## 1.4.2

- Le zoom des listes s'applique aussi à la fenêtre de modification des tags et à celle des propositions d'année.

## 1.4.1

- Règle de travail : un commit Git par modification demandée (voir `agent.md`).

## 1.4.0

- Fenêtre des propositions d'année : bouton « Tout ignorer (garder les dates actuelles) ». Aucune date ni aucun artiste n'est modifié et toutes les propositions en attente sont oubliées.

## 1.3.1

- Identifiant du bundle macOS : `org.djtango.manager` devient `org.milongeria.app` (`packaging/dj_tango.spec`). Aucun build macOS n'ayant encore été distribué, aucune préférence existante n'est perdue.

## 1.3.0

- Le logiciel s'appelle désormais **Milongería** (anciennement « Tango Milonga Manager »). Dans l'interface (titre de la fenêtre, nom d'application, entrée de menu Linux, nom affiché macOS) le nom garde l'accent ; dans les fichiers et les chemins il s'écrit `Milongeria` : exécutable `Milongeria` / `Milongeria.exe` / `Milongeria.app`, paquet `milongeria` (`.deb`), `Milongeria-<version>-setup.exe`, `Milongeria-<version>-<arch>.dmg`, `milongeria.desktop`. Le paquet Python (`dj_tango`) et le dossier de données (`dj-tango`) ne changent pas, pour conserver les bibliothèques existantes. Désinstaller l'ancien paquet `tango-milonga-manager` avant d'installer `milongeria`.

## 1.2.0

- Zoom global des listes de musique (bibliothèque, tandas et liste des milongas de l'éditeur, liste de l'onglet Milonga) : Ctrl + molette sur une liste, Ctrl++ / Ctrl+- / Ctrl+0 (menu Affichage), ou réglage « Zoom des listes de musique » dans les Paramètres (`ui.list_zoom`, 50 à 300 %, 100 par défaut). Le texte, la hauteur des lignes et la largeur des colonnes suivent ; la valeur est mémorisée.

## 1.1.0

- Numéro de version affiché dans le titre de la fenêtre (`Milongería v1.1.0`), voir `agent.md` pour la règle de numérotation.
- Durée totale de la milonga affichée en heures:minutes:secondes (`2:15:20`).
- Menu clic droit « Supprimer la musique » dans la bibliothèque : confirmation, suppression du fichier sur le disque et de la base (`POST /tracks/delete`).
- Année via Discogs lors de l'analyse (jeton dans les Paramètres, `discogs.token`), message détaillé dans la barre d'état à chaque étape de l'analyse.
- Année Discogs plus fiable : cascade de 6 requêtes au plus (textes normalisés : parenthèses, numéros de piste,
  « Orquesta… », accents ; recherche libre ; mot le plus distinctif du titre), sans cache. Si seul un autre
  orchestre ou un titre proche est trouvé, rien n'est écrit : un bouton dans la barre d'état ouvre une fenêtre pour
  choisir la proposition (année seule ou année et artiste). Routes `GET /tracks/year-suggestions` et `POST .../dismiss`.
- Lecture : le son survit à un changement de sortie audio (écran remis en veille puis réveillé, périphérique changé dans
  le système, serveur de son relancé). `QtBackend` écoute `QMediaDevices.audioOutputsChanged`, reconstruit alors le
  `QAudioOutput` sur le périphérique par défaut et reprend le morceau à la même position (pause respectée). Une erreur
  de lecture ou une position figée plus de 3 s déclenche la même reconstruction, une fois par morceau ; la seconde
  erreur est signalée. Tout est écrit dans `dj-tango.log` (logger `dj_tango.audio`).

## 1.0.0

- Bibliothèque : tri croissant / décroissant en cliquant sur l'en-tête d'une colonne (API `GET /tracks?sort=&order=`,
  texte sans casse, valeurs vides en dernier). Barre d'espace : lecture / pause quand un morceau est en cours.
- Pause de 2 s après chaque morceau d'une milonga, le dernier de la tanda compris, et après le fondu de sortie d'une cortina,
  uniquement en lecture de milonga (réglage « Pause entre les morceaux d'une tanda », `player.track_gap_s`, 0 à 30 s, dans Paramètres). Elle compte dans la durée totale de la milonga.
  L'onglet « Lecture » devient « Milonga ».
- Écran public : tant qu'il est ouvert, l'ordinateur ne se met pas en veille et l'écran ne se verrouille pas tout seul,
  comme pendant une vidéo (Linux : D-Bus ScreenSaver / GNOME, Windows : `SetThreadExecutionState`, macOS : `caffeinate`).
- Lecture depuis la liste (double-clic) : la liste affichée (tri et filtres compris) devient la file d'attente ;
  « Suivant » passe au morceau suivant de la liste, « Précédent » au précédent, et la lecture continue vers le bas.
- Interface refaite dans l'esprit des applications Apple : système de design (`ui/theme.py` : tokens clair/sombre,
  accent or tango, grille d'espacement, palette Qt + style Fusion identiques sur les trois OS), thème appliqué dès le
  démarrage et suivi en direct du mode clair/sombre de l'OS, boutons principal/danger, tableaux sans grille.
- Navigation par barre latérale (icônes seules en fenêtre étroite) à la place des onglets, barre de menus
  (Fichier, Affichage, Lecture) portant les raccourcis, éditeur de milonga réorganisé, écran Lecture avec carte
  « en cours », colonnes de la bibliothèque adaptatives, filtres repliables, états vides dans les 5 langues.
- Icône de l'application (disque vinyle, `packaging/assets/dj-tango.jpeg`, régénérée par `packaging/make_icon.py`) et installeurs : `.deb` (Linux), NSIS (Windows), `.dmg` (macOS) dans `packaging/`.
- Backend: package `dj_tango`, SQLite + migrations Alembic, API REST `/api/v1`
  (health, tracks, milongas, reorder, export/import M3U/JSON, settings, events),
  analyse audio asynchrone (librosa), watcher Watchdog, serveur Uvicorn embarqué.
- Interface PyQt6 : bibliothèque (filtres, pagination, analyse), éditeur de milonga
  (drag-and-drop -> `/reorder`, undo local, verrouillage, import/export), lecteur
  (machine d'état, cortina, fadeout), paramètres, thème clair/sombre, i18n fr/en/es/it/de.
- Bibliothèque : colonnes date (tags MP3/OGG), blanc de début et de fin (mesurés à l'analyse, seuil -60 dB) ; migration `0002`.
- Édition des tags (titre, artiste, album, date, type) pour une ou plusieurs pistes : écrits dans
  le fichier (mutagen) puis dans la bibliothèque, échecs rapportés piste par piste ; F2 / menu contextuel.
- Lecteur sur deux lignes : infos en haut (nom à gauche, caractéristiques à droite), boutons fixes en bas.
- Lecture : un morceau avec un blanc de début détecté démarre toujours après ce blanc (double-clic, milonga, « précédent »).
- Bibliothèque : plus de pagination, toute la liste est affichée d'un coup (compteur de morceaux en bas) ;
  l'API accepte `page_size` jusqu'à 20000.
- Création de milonga sur la même page que la bibliothèque (onglet « Bibliothèque et milongas ») ;
  éditeur masquable (bouton en bas à droite ou Ctrl+E) ; glisser-déposer de morceaux de la liste vers une
  tanda existante (limite 5, cortina 1, tanda verrouillée refusée) et glisser-déposer des tandas pour les ordonner.
- Tandas : croix (ou clic droit, ou touche Suppr) pour retirer un morceau ; une cortina déposée remplace
  la précédente et s'affiche avec son nom ; retirer la cortina redonne une cortina silencieuse.
- Tandas : glisser un morceau pour le réordonner à l'intérieur de sa tanda (trait d'insertion, refusé si
  verrouillée) ; double-clic sur un morceau d'une tanda pour le jouer.
- Onglet « Lecture milonga » : liste complète de la milonga chargée, morceau en cours en surbrillance,
  double-clic sur n'importe quel morceau pour le lancer et poursuivre la milonga à partir de là ;
  « Recharger la milonga » sans interrompre le morceau en cours (la suite reprend après lui) ;
  double-clic bloqué dans les autres listes tant qu'une milonga est en cours (jusqu'à Stop ou fin).
- Bibliothèque : bouton « Relancer le scan » (`POST /library/scan`, un seul scan à la fois) ; la progression
  du scan et de l'analyse s'affiche dans la barre d'état en bas, la liste se rafraîchit toute seule
  (scan et surveillance du dossier).
- Bibliothèque : liste dans l'ordre d'ajout (les nouveaux morceaux en dernier), nouveaux fichiers d'un même scan
  ajoutés dans l'ordre alphabétique (fichiers du dossier, puis sous-dossiers).
- Écran « satellite » (affichage public pour la salle) : fond noir, texte à fort contraste ajusté à la taille
  de l'écran ; auteur + titre, temps restant, type de la tanda (TANGO 2/4, d'après le style des morceaux),
  morceaux restants, puis type et auteurs de la prochaine tanda. Choix de l'écran dans les Paramètres
  (`satellite.screen`) : par défaut, sur portable, l'écran externe. Bouton dans « Lecture milonga »,
  Ctrl+Maj+S, Échap pour fermer. Les cortinas ne sont jamais annoncées : la « prochaine tanda » est la
  suivante qui n'est pas une cortina.
- `GET /tracks/{id}`; lancement : `python -m dj_tango` (UI) ou `--headless` (API seule).
