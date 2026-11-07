# Création et gestion des milongas

## Modèle

Une milonga possède un nom, un lieu, une date/heure, une langue d’affichage, des notes et une liste ordonnée de tandas. Une tanda possède un type (`tango`, `vals`, `milonga`, `cortina`), un libellé, une couleur et 1 à 5 pistes musicales (une cortina peut être une seule piste ou un silence temporisé).

```json
{
  "schema_version": 1,
  "name": "Noche de viernes",
  "starts_at": "2026-10-16T21:00:00+02:00",
  "tandas": [
    {"kind":"tango","label":"Tanda 01","track_ids":["t1","t2","t3","t4"]},
    {"kind":"cortina","duration_s":35},
    {"kind":"vals","label":"Vals 01","track_ids":["v1","v2","v3"]}
  ]
}
```

## Règles métier

- Les positions sont contiguës et commencent à zéro.
- Une piste ne peut pas être dupliquée dans deux emplacements actifs sans confirmation.
- La durée totale inclut les cortinas, le fadeout estimé et les pauses après chaque morceau qui est suivi d'autre chose (`player.track_gap_s`).
- Les changements sont atomiques ; un export est généré depuis un snapshot cohérent.
- Une milonga peut être `draft`, `ready` ou `archived`; le lancement exige au moins une tanda valide.

## Tandas et cortinas

L’éditeur permet ajouter, dupliquer, supprimer, déplacer et verrouiller une tanda. Une cortina peut être choisie dans la bibliothèque ou générée comme intervalle silencieux. La couleur est dérivée du type mais personnalisable au niveau de la milonga.

## Export M3U

M3U est une vue linéaire : chaque piste est écrite dans l’ordre, les cortinas silencieuses sont représentées par leur fichier audio configuré ou par une ligne de commentaire `#CORTINA duration=35`. Ajouter `#EXTM3U` et `#EXTINF` lorsque les métadonnées sont connues. Les chemins doivent être relatifs à la racine exportée.

## Import/export JSON

Valider `schema_version`, IDs, types, chemins et positions avant transaction. Les IDs inconnus sont remappés, les pistes absentes sont signalées dans un rapport, et aucune donnée existante n’est écrasée sans mode explicite (`merge`, `replace`). Exporter en UTF-8, avec écriture atomique.

## Tests d’acceptation

Créer une milonga vide, ajouter 4 tangos + cortina, réordonner, exporter M3U/JSON, réimporter en `merge`, puis vérifier ordre, types, durées et absence de duplication.
