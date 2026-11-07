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
| `satellite.screen` | `auto` | écran de l'affichage public : `auto`, `current` ou le nom d'un écran (`HDMI-1`…). `auto` : sur portable, l'écran externe ; sinon l'écran courant |
| `satellite.fullscreen` | `true` | plein écran ; sinon fenêtre normale (utile pour tester) |

Toutes les clés ci-dessus sont implémentées (`dj_tango.config.AppSettings`). `PATCH /settings` accepte `{"values": {...}, "reset": ["player.fadeout_s", "colors"]}` : `values` est fusionné en profondeur, `reset` supprime la valeur stockée et restaure le défaut. Les clés inconnues sont rejetées (400). `music_root` doit être un répertoire existant ; son changement déclenche un rescan.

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
