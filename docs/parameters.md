# Paramètres

Les paramètres sont persistés dans `settings.value_json`, validés par Pydantic et modifiables dans l’écran dédié. Les chemins sont normalisés sans suivre de liens symboliques hors racine autorisée.

| Clé | Type/défaut | Description |
|---|---|---|
| `music_root` | chemin / aucun | répertoire surveillé |
| `language` | `fr` | `fr`, `en`, `es`, `it`, `de` |
| `theme` | `system` | `system`, `light`, `dark` |
| `colors.tango` | `#D65A4A` | couleur sémantique |
| `colors.vals` | `#4C8DCC` | couleur sémantique |
| `colors.milonga` | `#C89B3C` | couleur sémantique |
| `colors.cortina` | `#737B87` | couleur sémantique |
| `cortina.duration_s` | `35` | 0–600 secondes |
| `player.fadeout_s` | `3` | 0–30 secondes |
| `player.track_gap_s` | `2` | 0–30 secondes de silence entre deux morceaux d'une même tanda, uniquement quand on joue une milonga (onglet Milonga). `0` = pas de pause. La pause suit chaque morceau, le dernier de la tanda compris, et la fin du fondu de sortie d'une cortina. Pas de pause après le tout dernier morceau, ni après une cortina silencieuse (c'est déjà une pause), ni quand on joue depuis la bibliothèque |
| `audio.max_workers` | `2` | 1–8 tâches |
| `watcher.debounce_ms` | `500` | 100–5000 ms |
| `ui.list_zoom` | `100` | 50–300 % : taille du texte de toutes les listes de musique (bibliothèque, tandas, milongas, onglet Milonga). Se règle aussi avec Ctrl + molette sur une liste ou Ctrl++ / Ctrl+- / Ctrl+0 ; la valeur est enregistrée environ 0,5 s après le dernier geste |
| `discogs.token` | vide | jeton personnel de l'API Discogs (discogs.com/settings/developers, champ masqué dans l'écran Paramètres). Vide : aucune recherche d'année. Stocké en clair dans la base locale |
| `satellite.screen` | `auto` | écran de l'affichage public : `auto`, `current` ou le nom d'un écran (`HDMI-1`…). `auto` : sur portable, l'écran externe ; sinon l'écran courant |
| `satellite.fullscreen` | `true` | plein écran ; sinon fenêtre normale (utile pour tester) |

Toutes les clés ci-dessus sont implémentées (`dj_tango.config.AppSettings`). `PATCH /settings` accepte `{"values": {...}, "reset": ["player.fadeout_s", "colors"]}` : `values` est fusionné en profondeur, `reset` supprime la valeur stockée et restaure le défaut. Les clés inconnues sont rejetées (400). `music_root` doit être un répertoire existant ; son changement déclenche un rescan.

## Année via Discogs

Si `discogs.token` est renseigné, l'analyse d'un morceau **sans date valide** (vide, `0000`, `0000-00-00`…) mais avec artiste et titre interroge `https://api.discogs.com/database/search` selon une cascade de 6 requêtes au plus (limite Discogs : 60/min, soit environ 7 s par morceau au pire). Les textes sont normalisés avant les essais 2 et suivants : titre sans parenthèses/crochets, numéro de piste, année finale, « remasterizado » ; artiste sans « Orquesta », « y su… », `Nom, Prénom` inversé, premier artiste d'une liste, accents et casse ignorés.

| # | Requête | Résultat |
|---|---|---|
| 1 | `artist` + `track` bruts | année écrite |
| 2 | `artist` + `track` normalisés | année écrite |
| 3 | recherche libre nom de famille + titre, résultat contenant l'artiste | année écrite |
| 4 | `track` = titre seul | propositions (même titre, autre orchestre) |
| 5 | recherche libre du titre seul | propositions (titres proches) |
| 6 | recherche libre du mot le plus distinctif du titre | propositions (titres proches) |

La plus ancienne année trouvée (4 chiffres) est écrite dans `tracks.date` aux étapes 1 à 3 ; l'artiste n'est pas modifié. Une date valide n'est jamais modifiée.

**Propositions (étapes 4 à 6).** Rien n'est écrit automatiquement. Les résultats dont le titre ressemble au vôtre (similarité `difflib` ≥ 0,6, ou un titre qui contient tous les mots de l'autre), dédoublonnés par (artiste, titre) avec l'année la plus ancienne, 8 au plus, sont stockés dans `meta_json.discogs_candidates`. À la fin du lot, la barre d'état affiche « n proposition(s) d'année - Voir » : la fenêtre permet pour chaque morceau de choisir une proposition (année seule, ou année et artiste Discogs) ou d'ignorer. Le choix passe par `PATCH /tracks` (écriture du tag). Il n'y a aucun cache : chaque analyse refait la recherche. Une fois les propositions validées (ou ignorées), les marqueurs `discogs_candidates` et `discogs_checked` du morceau sont effacés, donc la prochaine analyse repart de zéro.

- Clic droit > « Analyser la sélection » (analyse forcée) refait toujours la recherche, même si Discogs ne connaissait pas le morceau lors d'une analyse précédente (`meta_json.discogs_checked` n'évite la requête que pour les analyses automatiques).
- Erreur réseau, jeton refusé ou quota dépassé : journalisé, message dans la barre d'état (`analysis.discogs_failed`), l'analyse audio continue. Un jeton vide lors d'une analyse forcée est signalé de la même façon.

## Exemple JSON

```json
{
  "music_root": "/home/alice/Musique/Tango",
  "language": "fr",
  "theme": "system",
  "colors": {"tango":"#D65A4A","vals":"#4C8DCC","milonga":"#C89B3C","cortina":"#737B87"},
  "cortina": {"duration_s":35},
  "player": {"fadeout_s":3, "track_gap_s":2}
}
```

## Gestion

Valider à l’enregistrement, présenter une prévisualisation de couleur, réinitialiser une clé à sa valeur par défaut, et déclencher un rescan uniquement si `music_root` change. Un changement de langue est appliqué sans modifier les données.
