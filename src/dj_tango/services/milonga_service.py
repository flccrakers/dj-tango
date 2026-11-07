"""Use cases for milongas. Each public method is one atomic transaction."""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from dj_tango.config import SUPPORTED_LANGUAGES, AppSettings
from dj_tango.db.models import Milonga, Tanda, TandaTrack, Track
from dj_tango.db.repositories import MilongaRepository, TrackRepository
from dj_tango.domain import rules
from dj_tango.domain.rules import Conflict, NotFound, ValidationFailed

SCHEMA_VERSION = 1


def atomic_write(path: str | Path, content: str) -> None:
    """Write to a temp file on the same volume, then rename."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


class MilongaService:
    def __init__(self, session_factory: sessionmaker[Session], settings_provider):
        self.sf = session_factory
        self._settings = settings_provider  # callable -> AppSettings

    # -- helpers --------------------------------------------------------------
    def _build_tandas(self, s: Session, specs: list[dict[str, Any]], allow_dup: bool,
                      cfg: AppSettings) -> list[Tanda]:
        ids = [t for sp in specs for t in sp.get("track_ids", [])]
        found = TrackRepository(s).many(list(set(ids)))
        unknown = sorted(set(ids) - set(found))
        if unknown:
            raise ValidationFailed(f"unknown track ids: {', '.join(unknown)}", "unknown_track")
        if not allow_dup:
            dups = rules.find_duplicates(sp.get("track_ids", []) for sp in specs)
            if dups:
                raise Conflict(f"duplicated tracks need confirmation: {', '.join(dups)}",
                               "duplicate_tracks")
        out: list[Tanda] = []
        for pos, sp in enumerate(specs):
            kind = rules.check_kind(sp["kind"])
            tids = list(sp.get("track_ids", []))
            if len(set(tids)) != len(tids):
                raise ValidationFailed("a track appears twice in the same tanda", "duplicate_in_tanda")
            rules.check_tanda_size(kind, len(tids))
            if tids:
                duration = sum(found[t].duration_ms or 0 for t in tids)
            elif kind == "cortina":
                dur_s = sp.get("duration_s")
                duration = (cfg.cortina.duration_s if dur_s is None else dur_s) * 1000
            else:
                duration = 0
            tanda = Tanda(
                position=pos, kind=kind, label=sp.get("label"), color=sp.get("color"),
                duration_ms=duration, locked=bool(sp.get("locked", False)),
            )
            tanda.items = [TandaTrack(track_id=t, position=i) for i, t in enumerate(tids)]
            out.append(tanda)
        return out

    def _to_dict(self, m: Milonga, cfg: AppSettings) -> dict[str, Any]:
        tandas = []
        for t in m.tandas:
            n = len(t.items)
            tandas.append({
                "id": t.id, "position": t.position, "kind": t.kind, "label": t.label,
                "color": t.color, "duration_ms": t.duration_ms, "locked": t.locked,
                "valid": rules.is_tanda_valid(t.kind, n, t.duration_ms),
                "track_ids": [i.track_id for i in t.items],
            })
        n_cortinas = sum(1 for t in m.tandas if t.kind == "cortina")
        # play order: one entry per track, a silent cortina counts as one entry without audio
        has_audio: list[bool] = []
        for t in m.tandas:
            if t.items:
                has_audio += [True] * len(t.items)
            elif t.kind == "cortina":
                has_audio.append(False)
        n_gaps = sum(has_audio) - (1 if has_audio and has_audio[-1] else 0)   # nothing follows the very last one
        return {
            "id": m.id, "name": m.name, "venue": m.venue, "starts_at": m.starts_at,
            "language": m.language, "notes": m.notes, "status": m.status,
            "created_at": m.created_at, "updated_at": m.updated_at,
            "total_duration_ms": rules.total_duration_ms(
                [t.duration_ms for t in m.tandas], n_cortinas, cfg.player.fadeout_s,
                n_gaps, cfg.player.track_gap_s),
            "tandas": tandas,
        }

    def _get(self, s: Session, milonga_id: str) -> Milonga:
        m = MilongaRepository(s).get(milonga_id)
        if m is None:
            raise NotFound(f"milonga {milonga_id} not found")
        return m

    def _check_ready(self, m: Milonga) -> None:
        if not any(rules.is_tanda_valid(t.kind, len(t.items), t.duration_ms) and t.kind != "cortina"
                   for t in m.tandas):
            raise Conflict("a milonga needs at least one valid tanda to be ready", "no_valid_tanda")

    # -- CRUD -------------------------------------------------------------------
    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        cfg = self._settings()
        with self.sf() as s, s.begin():
            m = Milonga(name=data["name"], venue=data.get("venue"), starts_at=data.get("starts_at"),
                        language=data.get("language", cfg.language), notes=data.get("notes"))
            m.tandas = self._build_tandas(s, data.get("tandas", []),
                                          data.get("allow_duplicates", False), cfg)
            MilongaRepository(s).add(m)
            MilongaRepository(s).audit("milonga.create", "milonga", m.id, {})
            return self._to_dict(m, cfg)

    def get(self, milonga_id: str) -> dict[str, Any]:
        cfg = self._settings()
        with self.sf() as s:
            return self._to_dict(self._get(s, milonga_id), cfg)

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        cfg = self._settings()
        with self.sf() as s:
            return [self._to_dict(m, cfg) for m in MilongaRepository(s).list(status)]

    def update(self, milonga_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        cfg = self._settings()
        with self.sf() as s, s.begin():
            repo = MilongaRepository(s)
            m = self._get(s, milonga_id)
            if m.status == "archived" and patch.get("status") in (None, "archived"):
                raise Conflict("archived milonga is read-only", "archived")
            for f in ("name", "venue", "starts_at", "language", "notes"):
                if f in patch and (patch[f] is not None or f in ("venue", "starts_at", "notes")):
                    setattr(m, f, patch[f])
            if patch.get("tandas") is not None:
                locked_before = {t.position: (t.kind, [i.track_id for i in t.items])
                                 for t in m.tandas if t.locked}
                new = self._build_tandas(s, patch["tandas"], patch.get("allow_duplicates", False), cfg)
                for pos, (kind, ids) in locked_before.items():
                    if pos >= len(new) or new[pos].kind != kind or \
                            [i.track_id for i in new[pos].items] != ids:
                        raise Conflict(f"tanda at position {pos} is locked", "tanda_locked")
                m.tandas.clear()
                s.flush()
                m.tandas.extend(new)
                repo.audit("milonga.tandas_replaced", "milonga", m.id, {"count": len(new)})
            if patch.get("status"):
                if patch["status"] == "ready":
                    s.flush()
                    self._check_ready(m)
                m.status = patch["status"]
            m.updated_at = datetime.utcnow()
            s.flush()
            s.expire(m)
            return self._to_dict(self._get(s, milonga_id), cfg)

    def delete(self, milonga_id: str) -> None:
        with self.sf() as s, s.begin():
            repo = MilongaRepository(s)
            m = self._get(s, milonga_id)
            repo.audit("milonga.delete", "milonga", m.id, {"name": m.name})
            repo.delete(m)

    def reorder(self, milonga_id: str, order: list[int]) -> dict[str, Any]:
        cfg = self._settings()
        with self.sf() as s, s.begin():
            m = self._get(s, milonga_id)
            if m.status == "archived":
                raise Conflict("archived milonga is read-only", "archived")
            rules.check_permutation(order, len(m.tandas))
            by_pos = {t.position: t for t in m.tandas}
            for new_pos, old_pos in enumerate(order):
                if by_pos[old_pos].locked and new_pos != old_pos:
                    raise Conflict(f"tanda at position {old_pos} is locked", "tanda_locked")
            for new_pos, old_pos in enumerate(order):
                by_pos[old_pos].position = new_pos
            m.updated_at = datetime.utcnow()
            MilongaRepository(s).audit("milonga.reorder", "milonga", m.id, {"order": order})
            s.flush()
            s.expire(m)
            return self._to_dict(self._get(s, milonga_id), cfg)

    # -- export --------------------------------------------------------------------
    def _snapshot(self, milonga_id: str) -> tuple[dict[str, Any], dict[str, Track]]:
        """Consistent single-transaction view: milonga + its tracks."""
        cfg = self._settings()
        with self.sf() as s:
            s.connection()  # one read transaction for both queries
            data = self._to_dict(self._get(s, milonga_id), cfg)
            ids = [t for ta in data["tandas"] for t in ta["track_ids"]]
            tracks = TrackRepository(s).many(ids)
            for t in tracks.values():
                s.expunge(t)
            return data, tracks

    def export(self, milonga_id: str, fmt: str, path: str | None,
               root: str | None = None) -> dict[str, Any]:
        data, tracks = self._snapshot(milonga_id)
        cfg = self._settings()
        base = root or cfg.music_root
        content = (self._render_json(data, tracks, base) if fmt == "json"
                   else self._render_m3u(data, tracks, path, base, cfg))
        if path:
            atomic_write(path, content)
            return {"format": fmt, "path": str(path), "content": None}
        return {"format": fmt, "path": None, "content": content}

    @staticmethod
    def _rel(path: str, base: str | None) -> str:
        if base:
            try:
                return Path(path).resolve().relative_to(Path(base).resolve()).as_posix()
            except ValueError:
                pass
        return path

    def _render_json(self, data: dict, tracks: dict[str, Track], base: str | None) -> str:
        out = {
            "schema_version": SCHEMA_VERSION, "name": data["name"], "venue": data["venue"],
            "starts_at": data["starts_at"].isoformat() if data["starts_at"] else None,
            "language": data["language"], "notes": data["notes"], "status": data["status"],
            "tracks": {tid: {"path": self._rel(t.path, base), "title": t.title,
                             "artist": t.artist, "duration_ms": t.duration_ms}
                       for tid, t in tracks.items()},
            "tandas": [],
        }
        for ta in data["tandas"]:
            item: dict[str, Any] = {"kind": ta["kind"], "label": ta["label"],
                                    "color": ta["color"], "locked": ta["locked"]}
            if ta["track_ids"]:
                item["track_ids"] = ta["track_ids"]
            else:
                item["duration_s"] = ta["duration_ms"] // 1000
            out["tandas"].append(item)
        return json.dumps(out, ensure_ascii=False, indent=2) + "\n"

    def _render_m3u(self, data: dict, tracks: dict[str, Track], dest: str | None,
                    base: str | None, cfg: AppSettings) -> str:
        lines = ["#EXTM3U", f"#PLAYLIST:{data['name']}"]
        ref = Path(dest).resolve().parent if dest else (Path(base) if base else None)
        for ta in data["tandas"]:
            if not ta["track_ids"]:
                lines.append(f"#CORTINA duration={ta['duration_ms'] // 1000}")
                continue
            for tid in ta["track_ids"]:
                t = tracks[tid]
                secs = round((t.duration_ms or 0) / 1000) if t.duration_ms else -1
                label = " - ".join(x for x in (t.artist, t.title) if x) or Path(t.path).stem
                lines.append(f"#EXTINF:{secs},{label}")
                p = t.path
                if ref:
                    try:
                        p = Path(os.path.relpath(Path(t.path).resolve(), ref)).as_posix()
                    except ValueError:
                        pass
                lines.append(p)
        return "\n".join(lines) + "\n"

    # -- import ----------------------------------------------------------------------
    def import_project(self, *, fmt: str, content: str, mode: str, name: str | None,
                       target_id: str | None) -> dict[str, Any]:
        cfg = self._settings()
        base = cfg.music_root
        if fmt == "json":
            spec, missing, remap = self._parse_json(content, base)
        else:
            spec, missing, remap = self._parse_m3u(content, base, name)
        with self.sf() as s, s.begin():
            repo = MilongaRepository(s)
            tracks = TrackRepository(s)
            tandas_spec = self._resolve_tracks(s, spec, tracks, base, missing, remap)
            if mode == "replace" and not target_id:
                raise ValidationFailed("replace mode needs target_id", "target_required")
            if target_id:
                m = self._get(s, target_id)
                created = False
                new = self._build_tandas(s, tandas_spec, True, cfg)
                if mode == "replace":
                    m.tandas.clear()
                    s.flush()
                    m.tandas.extend(new)
                    for f in ("name", "venue", "starts_at", "language", "notes"):
                        if spec.get(f) is not None:
                            setattr(m, f, spec[f])
                else:  # merge: append after existing tandas, never overwrite
                    base_pos = len(m.tandas)
                    for i, t in enumerate(new):
                        t.position = base_pos + i
                    m.tandas.extend(new)
                m.updated_at = datetime.utcnow()
            else:
                m = Milonga(name=spec.get("name") or "Imported", venue=spec.get("venue"),
                            starts_at=spec.get("starts_at"),
                            language=spec.get("language") or cfg.language, notes=spec.get("notes"))
                m.tandas = self._build_tandas(s, tandas_spec, True, cfg)
                repo.add(m)
                created = True
            repo.audit("milonga.import", "milonga", m.id, {"mode": mode, "format": fmt})
            s.flush()
            return {"milonga_id": m.id, "created": created, "tandas_imported": len(tandas_spec),
                    "missing_tracks": sorted(set(missing)), "remapped_ids": remap}

    @staticmethod
    def _parse_json(content: str, base: str | None):
        try:
            doc = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ValidationFailed(f"invalid JSON: {exc}", "invalid_json") from exc
        if not isinstance(doc, dict) or doc.get("schema_version") != SCHEMA_VERSION:
            raise ValidationFailed("unsupported or missing schema_version", "invalid_schema_version")
        if not isinstance(doc.get("name"), str) or not doc["name"].strip():
            raise ValidationFailed("name is required", "invalid_name")
        raw_tandas = doc.get("tandas")
        if not isinstance(raw_tandas, list):
            raise ValidationFailed("tandas must be a list", "invalid_tandas")
        known = doc.get("tracks") or {}
        tandas = []
        for i, ta in enumerate(raw_tandas):
            if not isinstance(ta, dict) or ta.get("kind") not in rules.KINDS:
                raise ValidationFailed(f"tandas[{i}]: invalid kind", "invalid_kind")
            ids = ta.get("track_ids", [])
            if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
                raise ValidationFailed(f"tandas[{i}]: invalid track_ids", "invalid_track_ids")
            rules.check_tanda_size(ta["kind"], len(ids))
            tandas.append(ta)
        for tid, info in known.items():
            p = (info or {}).get("path", "")
            if ".." in Path(p).parts and not Path(p).is_absolute():
                raise ValidationFailed(f"track {tid}: unsafe path", "unsafe_path")
        starts = None
        if doc.get("starts_at"):
            try:
                starts = datetime.fromisoformat(doc["starts_at"])
                if starts.tzinfo is not None:
                    starts = starts.replace(tzinfo=None)
            except ValueError as exc:
                raise ValidationFailed("invalid starts_at", "invalid_date") from exc
        lang = doc.get("language") if doc.get("language") in SUPPORTED_LANGUAGES else None
        spec = {"name": doc["name"], "venue": doc.get("venue"), "starts_at": starts,
                "language": lang, "notes": doc.get("notes"), "tandas": tandas, "known": known}
        return spec, [], {}

    @staticmethod
    def _parse_m3u(content: str, base: str | None, name: str | None):
        lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
        if not lines or lines[0] != "#EXTM3U":
            raise ValidationFailed("missing #EXTM3U header", "invalid_m3u")
        title = name
        entries: list[dict[str, Any]] = []
        for ln in lines[1:]:
            if ln.startswith("#PLAYLIST:"):
                title = title or ln.split(":", 1)[1].strip()
            elif ln.startswith("#CORTINA"):
                dur = 35
                for part in ln.split()[1:]:
                    if part.startswith("duration="):
                        try:
                            dur = max(0, min(600, int(part.split("=", 1)[1])))
                        except ValueError:
                            pass
                entries.append({"cortina": dur})
            elif ln.startswith("#"):
                continue
            else:
                entries.append({"path": ln})
        spec = {"name": title or "Imported playlist", "tandas": [], "known": {}, "entries": entries}
        return spec, [], {}

    def _resolve_tracks(self, s: Session, spec: dict, tracks: TrackRepository, base: str | None,
                        missing: list[str], remap: dict[str, str]) -> list[dict[str, Any]]:
        """Map imported ids/paths to library track ids; unknown ones go to the report."""
        def lookup(path: str) -> Track | None:
            cand = [path]
            if base and not Path(path).is_absolute():
                cand.insert(0, str((Path(base) / path).resolve()))
            for c in cand:
                t = tracks.get_by_path(c)
                if t:
                    return t
            return None

        if "entries" in spec:  # M3U: one tanda per run of same-kind tracks, up to 5
            tandas: list[dict[str, Any]] = []
            cur: dict[str, Any] | None = None
            for e in spec["entries"]:
                if "cortina" in e:
                    tandas.append({"kind": "cortina", "track_ids": [], "duration_s": e["cortina"]})
                    cur = None
                    continue
                t = lookup(e["path"])
                if t is None:
                    missing.append(e["path"])
                    continue
                if cur is None or cur["kind"] != t.kind or len(cur["track_ids"]) >= 5 \
                        or t.kind == "cortina":
                    cur = {"kind": t.kind, "track_ids": []}
                    tandas.append(cur)
                cur["track_ids"].append(t.id)
            return tandas

        resolved: dict[str, str | None] = {}
        for tid, info in spec["known"].items():
            path = (info or {}).get("path")
            t = lookup(path) if path else None
            if t is None and not path:
                t = tracks.get(tid)
            if t is None:
                missing.append(path or tid)
                resolved[tid] = None
            else:
                resolved[tid] = t.id
                if t.id != tid:
                    remap[tid] = t.id
        out = []
        for ta in spec["tandas"]:
            ids = []
            for tid in ta.get("track_ids", []):
                if tid in resolved:
                    if resolved[tid]:
                        ids.append(resolved[tid])
                elif tracks.get(tid):
                    ids.append(tid)
                else:
                    missing.append(tid)
            out.append({**ta, "track_ids": ids})
        return out
