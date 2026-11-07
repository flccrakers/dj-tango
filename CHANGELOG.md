# Changelog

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
