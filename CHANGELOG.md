# Changelog

## 1.9.0

- Milonga playback tab: "Play cortina to the end" toggle. While a cortina plays, it keeps playing past the time limit instead of fading out; it switches off by itself when the cortina ends. Clicked again after the limit was passed, it fades the cortina out and moves on.

## 1.8.0

- The year of each track (from its date tag) is shown as `(1945)` after the title in the milonga editor list and in the Milonga playback tab (list and "now playing" card).

## 1.7.0

- The changelog is now written in English.

## 1.6.0

- Right-click on a library track: separate "Copy artist" and "Copy title" actions (one line per selected track).

## 1.5.0

- Right-click on a library track: "Copy artist and title" (`Artist - Title`, one line per selected track) to the clipboard.

## 1.4.2

- The list zoom also applies to the tag editing window and to the year suggestions window.

## 1.4.1

- Working rule: one Git commit per requested change (see `agent.md`).

## 1.4.0

- Year suggestions window: "Ignore all (keep current dates)" button. No date or artist is changed and all pending suggestions are discarded.

## 1.3.1

- macOS bundle identifier: `org.djtango.manager` becomes `org.milongeria.app` (`packaging/dj_tango.spec`). No macOS build had been distributed yet, so no existing preference is lost.

## 1.3.0

- The software is now called **Milongería** (formerly "Tango Milonga Manager"). In the interface (window title, application name, Linux menu entry, macOS display name) the name keeps its accent; in files and paths it is written `Milongeria`: executable `Milongeria` / `Milongeria.exe` / `Milongeria.app`, package `milongeria` (`.deb`), `Milongeria-<version>-setup.exe`, `Milongeria-<version>-<arch>.dmg`, `milongeria.desktop`. The Python package (`dj_tango`) and the data folder (`dj-tango`) do not change, so existing libraries are kept. Uninstall the old `tango-milonga-manager` package before installing `milongeria`.

## 1.2.0

- Global zoom for music lists (library, tandas and milonga list of the editor, list of the Milonga tab): Ctrl + mouse wheel on a list, Ctrl++ / Ctrl+- / Ctrl+0 (View menu), or the "Music list zoom" setting in Settings (`ui.list_zoom`, 50 to 300%, default 100). Text, row height and column width follow; the value is saved.

## 1.1.0

- Version number shown in the window title (`Milongería v1.1.0`); see `agent.md` for the numbering rule.
- Total milonga duration shown as hours:minutes:seconds (`2:15:20`).
- Right-click "Delete music" menu in the library: confirmation, deletion of the file on disk and in the database (`POST /tracks/delete`).
- Year via Discogs during analysis (token in Settings, `discogs.token`), detailed message in the status bar at each analysis step.
- More reliable Discogs year: cascade of at most 6 queries (normalized texts: parentheses, track numbers,
  "Orquesta...", accents; free search; most distinctive word of the title), without cache. If only another
  orchestra or a similar title is found, nothing is written: a button in the status bar opens a window to
  choose the suggestion (year only, or year and artist). Routes `GET /tracks/year-suggestions` and `POST .../dismiss`.
- Playback: sound survives an audio output change (screen put to sleep then woken, device changed in the
  system, sound server restarted). `QtBackend` listens to `QMediaDevices.audioOutputsChanged`, then rebuilds the
  `QAudioOutput` on the default device and resumes the track at the same position (pause respected). A playback
  error or a position frozen for more than 3 s triggers the same rebuild, once per track; the second
  error is reported. Everything is written to `dj-tango.log` (logger `dj_tango.audio`).

## 1.0.0

- Library: ascending / descending sort by clicking a column header (API `GET /tracks?sort=&order=`,
  case-insensitive text, empty values last). Space bar: play / pause when a track is playing.
- 2 s pause after each track of a milonga, including the last of the tanda, and after the fade-out of a cortina,
  only when playing a milonga ("Pause between tracks of a tanda" setting, `player.track_gap_s`, 0 to 30 s, in Settings). It counts in the total milonga duration.
  The "Playback" tab becomes "Milonga".
- Public screen: while it is open, the computer does not go to sleep and the screen does not lock by itself,
  as during a video (Linux: D-Bus ScreenSaver / GNOME, Windows: `SetThreadExecutionState`, macOS: `caffeinate`).
- Playback from the list (double-click): the displayed list (sort and filters included) becomes the queue;
  "Next" goes to the next track of the list, "Previous" to the previous one, and playback continues downwards.
- Interface redesigned in the spirit of Apple applications: design system (`ui/theme.py`: light/dark tokens,
  tango gold accent, spacing grid, identical Qt palette + Fusion style on the three OSes), theme applied at
  startup and following the OS light/dark mode live, primary/danger buttons, tables without grid.
- Sidebar navigation (icons only in a narrow window) instead of tabs, menu bar
  (File, View, Playback) carrying the shortcuts, reorganized milonga editor, Playback screen with a
  "now playing" card, adaptive library columns, collapsible filters, empty states in the 5 languages.
- Application icon (vinyl record, `packaging/assets/dj-tango.jpeg`, regenerated by `packaging/make_icon.py`) and installers: `.deb` (Linux), NSIS (Windows), `.dmg` (macOS) in `packaging/`.
- Backend: `dj_tango` package, SQLite + Alembic migrations, REST API `/api/v1`
  (health, tracks, milongas, reorder, M3U/JSON export/import, settings, events),
  asynchronous audio analysis (librosa), Watchdog watcher, embedded Uvicorn server.
- PyQt6 interface: library (filters, pagination, analysis), milonga editor
  (drag-and-drop -> `/reorder`, local undo, locking, import/export), player
  (state machine, cortina, fade-out), settings, light/dark theme, i18n fr/en/es/it/de.
- Library: date columns (MP3/OGG tags), leading and trailing silence (measured at analysis, -60 dB threshold); migration `0002`.
- Tag editing (title, artist, album, date, type) for one or several tracks: written to
  the file (mutagen) then to the library, failures reported track by track; F2 / context menu.
- Two-line player: info on top (name on the left, characteristics on the right), fixed buttons at the bottom.
- Playback: a track with a detected leading silence always starts after that silence (double-click, milonga, "previous").
- Library: no more pagination, the whole list is displayed at once (track counter at the bottom);
  the API accepts `page_size` up to 20000.
- Milonga creation on the same page as the library ("Library and milongas" tab);
  hideable editor (button at the bottom right or Ctrl+E); drag-and-drop of tracks from the list to an
  existing tanda (limit 5, cortina 1, locked tanda refused) and drag-and-drop of tandas to order them.
- Tandas: cross (or right-click, or Delete key) to remove a track; a dropped cortina replaces
  the previous one and is shown with its name; removing the cortina restores a silent cortina.
- Tandas: drag a track to reorder it within its tanda (insertion line, refused if
  locked); double-click a track of a tanda to play it.
- "Milonga playback" tab: full list of the loaded milonga, current track highlighted,
  double-click any track to start it and continue the milonga from there;
  "Reload milonga" without interrupting the current track (the rest resumes after it);
  double-click blocked in the other lists while a milonga is playing (until Stop or end).
- Library: "Rescan" button (`POST /library/scan`, one scan at a time); scan and analysis
  progress is shown in the status bar at the bottom, the list refreshes by itself
  (scan and folder watching).
- Library: list in order of addition (new tracks last), new files of the same scan
  added in alphabetical order (folder files, then subfolders).
- "Satellite" screen (public display for the room): black background, high-contrast text adjusted to the screen
  size; author + title, remaining time, tanda type (TANGO 2/4, from the tracks' style),
  remaining tracks, then type and authors of the next tanda. Screen choice in Settings
  (`satellite.screen`): by default, on a laptop, the external screen. Button in "Milonga playback",
  Ctrl+Shift+S, Esc to close. Cortinas are never announced: the "next tanda" is the
  next one that is not a cortina.
- `GET /tracks/{id}`; launch: `python -m dj_tango` (UI) or `--headless` (API only).
