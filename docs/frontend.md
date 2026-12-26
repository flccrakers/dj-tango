# Spécifications frontend PyQt6

## Écrans

1. **Bibliothèque** : recherche, filtres type/BPM, état d’analyse, actions batch.
2. **Éditeur de milonga** : timeline de tandas, drag-and-drop, cortinas, durée totale.
3. **Milonga** (anciennement « Lecture ») : piste courante, progression, volume, pause, fadeout et aperçu suivant.
4. **Paramètres** : répertoire, couleurs, langue, temps cortina/fadeout.

## Design et thème

Objectif : une interface sobre, proche des applications Apple. Tout le style vient de `ui/theme.py`.

- **Tokens** : couleurs sémantiques clair/sombre (`Tokens` : fenêtre, surface, texte, texte secondaire, séparateur, accent, sélection, danger), accent or tango `#C89B3C`, grille d'espacement `SP_XS…SP_XL` (4, 8, 12, 16, 24 px) et rayons `RADIUS_S/M`. Ne pas écrire de marges ou de couleurs en dur dans les vues.
- **Rendu identique sur Linux, Windows et macOS** : style Fusion, `QPalette` complète (`build_palette`) et feuille de style (`build_stylesheet`), appliqués dès le démarrage (`apply_theme` dans `app.py`). Police système (`setup_fonts`).
- **Mode clair/sombre** : choix automatique/clair/sombre. En « automatique », le thème suit l'OS en direct (`watch_system_theme`, signal `colorSchemeChanged`).
- **Propriétés Qt** pilotent les variantes : `trackKind` / `selected` (couleurs par type), `role` = `primary` | `danger` (boutons, via `theme.set_role`), `dim` (texte secondaire), `nowCard`, `emptyTitle`.

```python
theme.set_role(btn_scan, "primary")      # bouton principal (accent)
theme.set_role(btn_del, "danger")        # action destructrice
theme.set_kind(label, track.kind)        # couleur du type de piste
```

Les icônes sont dessinées au `QPainter` (trait fin, recolorées selon le thème) : transport (`player_bar.make_icon`) et navigation (`sidebar.nav_icon`).

## Structure de la fenêtre

- **Barre latérale** (`ui/sidebar.py`) : Bibliothèque, Milonga, Paramètres. Elle se réduit aux icônes sous ~120 px de large. Les pages sont un `QTabWidget` dont la barre d'onglets est masquée ; la barre latérale le pilote.
- **Écran public toujours visible** (`ui/keep_awake.py`) : tant qu'il est ouvert, l'écran ne s'éteint pas et ne se verrouille pas tout seul (Linux : `org.freedesktop.ScreenSaver.Inhibit`, repli `org.gnome.SessionManager`; Windows : `SetThreadExecutionState`; macOS : `caffeinate -d -i`). La demande est levée à la fermeture, et disparaît d'elle-même si l'application s'arrête. Un verrouillage manuel (Super+L, Win+L, Ctrl+Cmd+Q) ou la fermeture du capot ne sont jamais contournés.
- **Pause entre les morceaux d'une tanda** (`player.track_gap_s`, 2 s par défaut, réglable dans Paramètres) : le lecteur attend ce délai entre deux morceaux d'une même tanda, uniquement en lecture de milonga. La pause suit chaque morceau, le dernier de la tanda compris (avant la cortina), et aussi la fin du fondu de sortie d'une cortina (avant la tanda suivante). Pas de pause après le tout dernier morceau ni après une cortina silencieuse ; « Suivant » et le double-clic passent sans attendre. Mettre la pause en pause la fige, « Précédent » rejoue le morceau qui vient de finir.
- **Lecture depuis la liste** : le double-clic charge toute la liste affichée dans la file (`MainWindow.play_from_list`), à partir de la ligne choisie. Suivant / Précédent suivent la liste, les fichiers manquants sont sautés. Ce n'est pas une milonga : pas de cortina ni d'annonce de tanda.
- **Liste des morceaux, clic droit** : « Modifier les tags », « Analyser la sélection », « Copier l'artiste et le titre » et « Supprimer la musique ». La suppression demande une confirmation (bouton par défaut : Annuler), efface le fichier définitivement et retire le morceau de la base et des tandas.
- **Barre d'état et analyse** : « Analyser la sélection » affiche tout de suite « Analyse demandée pour n morceau(x)... », puis suit le serveur étape par étape : `Analyse 2/5 : artiste - titre - audio (...)`, `... recherche de l'année sur Discogs...`. Fin d'un seul morceau : `Analyse terminée : artiste - titre - année 1938 trouvée sur Discogs` (ou année introuvable, jeton absent, date déjà renseignée, erreur Discogs) ; fin d'un lot : nombre de morceaux et d'années trouvées. Événements serveur : `analysis.started`, `analysis.step` (`audio`, `discogs`), `analysis.done` (`name`, `year`, `year_status`, `year_error`).
- **Sortie audio** : `QtBackend` (`ui/player.py`) reconstruit sa sortie audio quand les périphériques changent (regroupement des événements sur 300 ms), sur erreur de lecture, ou si la position reste figée 3 s en lecture (contrôle toutes les 2 s). Le morceau reprend à la même position, en pause s'il était en pause. Une seule reprise automatique par morceau ; ensuite l'erreur est signalée au `PlayerController`. Traces : logger `dj_tango.audio`.
- **Propositions d'année** : quand l'analyse d'un lot laisse des morceaux avec des propositions Discogs (autre orchestre, titre proche), un bouton « n proposition(s) d'année - Voir » apparaît à droite de la barre d'état. Il ouvre `YearSuggestionDialog` : une liste déroulante par morceau (année - artiste - titre - similarité), une case « remplacer aussi l'artiste », et « Ignorer », plus un bouton « Tout ignorer (garder les dates actuelles) » qui ferme la fenêtre en ignorant tous les morceaux. Rien n'est modifié avant la validation ; annuler la fenêtre garde les propositions.
- **Propositions d'année** : quand l'analyse d'un lot laisse des morceaux avec des propositions Discogs (autre orchestre, titre proche), un bouton « n proposition(s) d'année - Voir » apparaît à droite de la barre d'état. Il ouvre `YearSuggestionDialog` : une liste déroulante par morceau (année - artiste - titre - similarité), une case « remplacer aussi l'artiste », et « Ignorer ». Rien n'est modifié avant la validation ; annuler la fenêtre garde les propositions.
- **Zoom des listes** : `MainWindow.set_list_zoom` applique `ui.list_zoom` à la table de la bibliothèque, à la liste des milongas et des tandas de l'éditeur et à la liste de l'onglet Milonga (`set_zoom` de chaque vue : police `theme.zoomed_font`, hauteur des lignes, largeur des colonnes). Ctrl + molette sur une liste, Ctrl++ / Ctrl+= / Ctrl+- / Ctrl+0 (menu Affichage). Le réglage est enregistré 0,5 s après le dernier geste ; le champ des Paramètres reste synchronisé.
- **Espace** met en pause / reprend la lecture quand un morceau est en cours, sauf pendant la saisie dans un champ, un menu ouvert ou une boîte de dialogue (`MainWindow.eventFilter`).
- **Barre de menus** (Fichier, Affichage, Lecture) : les `QAction` portent les raccourcis (Ctrl+1/2/3, Ctrl+F, Ctrl+E, Ctrl+Maj+S, Ctrl+Espace). Menu natif sous macOS.
- **Barre de lecture** toujours visible en bas, sur deux lignes.
- **Bibliothèque** : un clic sur un en-tête de colonne trie la liste (croissant, puis décroissant, puis retour à l'ordre d'ajout), le tri est fait par l'API. Recherche toujours visible, filtres repliables (bouton « Filtres », bordure or quand un filtre est actif), colonnes secondaires masquées automatiquement quand le tableau est étroit (`COL_PRIORITY`), pastille de couleur + libellé pour le type.
- **États vides** (`ui/empty_state.py`) : bibliothèque vide (bouton de scan), aucun résultat, aucune milonga sélectionnée.
- Largeur minimale de fenêtre : environ 710 px.

## Communication IPC locale

`ApiClient` utilise `httpx` ou `QNetworkAccessManager`, avec timeout court, retry borné et token de session. Les appels réseau ne doivent pas bloquer le thread GUI : signaux `success/error/progress` ou workers Qt. Au démarrage, attendre `/health`; afficher un état « connexion locale » si le serveur redémarre.

## Gestion des milongas

Le modèle Qt conserve l’état d’affichage, pas une copie concurrente de la vérité métier. Après mutation, recharger la ressource ou appliquer le patch retourné par l’API. Les opérations de drag-and-drop produisent une permutation et un `POST /reorder` ; afficher un undo local jusqu’à confirmation.

## Lecteur audio

`QMediaPlayer` lit les fichiers validés par l’API. Une machine d’état couvre `Idle → Loading → Playing → Paused → Fading → Ended/Error`. Le changement de tanda déclenche une cortina configurable, puis la prochaine piste. Le fadeout utilise un timer et le volume, avec restauration au morceau suivant.

```text
[Play] → playing ──pause──> paused
   │                         │
   └──fin piste──> cortina/fadeout ──> next track
```

Les erreurs de codec sont explicites et proposent de relancer l’analyse ou d’ouvrir le fichier dans le système. Ne jamais charger toute la bibliothèque en mémoire.

## Accessibilité et internationalisation

Raccourcis documentés, focus visible, labels accessibles, navigation clavier des tandas, tailles de police respectées. Utiliser `QTranslator`; recharger les textes après changement de langue ou demander un redémarrage propre si nécessaire.
