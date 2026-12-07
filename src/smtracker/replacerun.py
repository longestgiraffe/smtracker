"""Replacing a condition's earlier tracking run without mixing old and new results.

Asked as the manual's question 41 and approved on 4 Dec 2026 ("all recommended"): a
stopped Replace left old and new results side by side, and the analysis read the mixture.
TrackMate kept an old XML for each movie it did not reach, beside the new ones, under a
`run.json` that described only the new run; u-track wrote new frames beside the old
`TrackingPackage`, whose old tracks were read.

THE RULE, ONE FOR BOTH TRACKERS (`prep_model.track_condition` for TrackMate,
`utrack_run.run_batch` for u-track):

1. Before a replacing run starts, every earlier result of the condition is MOVED into
   ``<condition>/backups/<YYYYmmdd-HHMMSS>/``, at the same path relative to the condition
   (`back_up`). All or nothing: when one move fails, the ones already made are put back
   and the run is refused (`ReplaceError`), with nothing changed and nothing tracked.
2. When the run ends, every movie it did not track (stopped, never reached, failed) gets
   its earlier results back (`restore`), so each movie holds either its new results or its
   old ones, never a mixture. What the unfinished run left at those paths is moved into
   ``backups/<stamp>/unfinished/``; only u-track's FRAME COPIES (``tif/<movie>/<movie>/``
   and ``background/``, written from the raw acquisition) are removed. A run that raises
   puts everything back, the earlier run record included.
3. The run record names the backup folder, the movies tracked anew and the movies that
   kept their earlier results (`summary`).

NOTHING IS DELETED but those frame copies. A restore that fails is reported (never
raised half way), so the run record can still say where the files are.

Every reader skips ``backups/``: the loader's discovery (`grouping._EXCLUDED_PARTS`,
`project`, `utrack_meta`), the canonical cache key (`project._canonical_cache_key`), the
preparation window (`prep_model.track_files` lists ``trackmate/*.xml`` only,
`utrack_run.earlier_runs` ``tif/<movie>/movieData.mat`` only) and the acquisition and
layout checks (`rawmovie.NOT_ACQUISITION_FOLDERS`; `organise` lists the condition folder
and ``raw/`` only).

INVARIANTS: no Qt; moves within the condition folder (one volume, so a move is a rename);
writes nothing but the moves and the folders they need.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

__all__ = ["BACKUPS_FOLDER", "UNFINISHED_FOLDER", "ReplaceError", "Backup", "back_up",
           "restore", "summary", "trackmate_items", "utrack_items", "utrack_scratch"]

#: Where a condition keeps what a replacing run moved aside (`back_up`).
BACKUPS_FOLDER = "backups"
#: Inside one backup: what an unfinished run left where an earlier result went back.
UNFINISHED_FOLDER = "unfinished"


class ReplaceError(RuntimeError):
    """The earlier results could not be moved aside; nothing was changed."""


@dataclass
class Backup:
    """One replacing run's backup: the condition, the folder the earlier results went to,
    and what was moved, per movie (``movies``) and for the condition (``shared``: the run
    record, and results of movies this run does not track). Paths are relative to the
    condition, with forward slashes."""

    condition: Path
    folder: Path
    movies: dict = field(default_factory=dict)
    shared: tuple = ()

    @property
    def relative(self) -> str:
        return self.folder.relative_to(self.condition).as_posix()


def _rel(condition: Path, path: Path) -> str:
    return path.relative_to(condition).as_posix()


def trackmate_items(condition_folder, movies) -> tuple[dict, tuple]:
    """What a TrackMate run leaves in ``<condition>/trackmate/``: ``({movie: [paths]},
    shared)``. Per movie its ``<movie>.xml`` and the spot-precision sidecar beside it
    (`spotfit.SIDECAR_SUFFIX`); shared the run record (`trackmate_run.RUN_RECORD_FILENAME`)
    and the XMLs of movies not in ``movies``, which would otherwise sit under a record that
    does not describe them. Files only: a folder inside ``trackmate/`` is not a result."""
    from .spotfit import SIDECAR_SUFFIX
    from .trackmate_run import RUN_RECORD_FILENAME

    condition = Path(condition_folder)
    out = condition / "trackmate"
    per_movie: dict = {}
    shared = []
    if not out.is_dir():
        return per_movie, ()
    names = set(movies)
    for path in sorted(out.iterdir()):
        if not path.is_file():
            continue
        if path.name == RUN_RECORD_FILENAME:
            shared.append(_rel(condition, path))
            continue
        if path.name.endswith(SIDECAR_SUFFIX):
            stem = path.name[: -len(SIDECAR_SUFFIX)]
        elif path.suffix.lower() == ".xml":
            stem = path.stem
        else:
            continue
        if stem in names:
            per_movie.setdefault(stem, []).append(_rel(condition, path))
        else:
            shared.append(_rel(condition, path))
    return per_movie, tuple(shared)


#: What a u-track run writes into ``tif/<movie>/`` (`utrack_run.run_batch`, `land_movie`):
#: the frames (a folder named after the movie), the movie's project file, the package's
#: results, u-track's own backups and the background test's frames.
UTRACK_MOVIE_ITEMS = ("movieData.mat", "TrackingPackage", "backups", "background")


def utrack_items(condition_folder, movies) -> tuple[dict, tuple]:
    """What a u-track run leaves for ``movies``: ``({movie: [paths]}, shared)``, per movie
    the items of ``tif/<movie>/`` a run writes (its frames folder and
    `UTRACK_MOVIE_ITEMS`), shared the run record ``tif/utrack_run.json``. Anything else in
    ``tif/<movie>/`` stays where it is."""
    from .utrack_run import RUN_RECORD_FILENAME

    condition = Path(condition_folder)
    tif = condition / "tif"
    per_movie: dict = {}
    for name in movies:
        found = [f"tif/{name}/{item}" for item in (name, *UTRACK_MOVIE_ITEMS)
                 if os.path.lexists(tif / name / item)]
        if found:
            per_movie[name] = found
    record = tif / RUN_RECORD_FILENAME
    return per_movie, ((_rel(condition, record),) if record.is_file() else ())


def utrack_scratch(movies) -> frozenset:
    """The paths of u-track's frame copies for ``movies``, removed rather than kept when an
    earlier result goes back over them (`restore`'s ``scratch``)."""
    return frozenset(path for name in movies
                     for path in (f"tif/{name}/{name}", f"tif/{name}/background"))


def _new_folder(root: Path, stamp: str | None) -> Path:
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    folder, n = root / stamp, 2
    while os.path.lexists(folder):
        folder, n = root / f"{stamp}-{n}", n + 1
    return folder


def _move(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(dst):
        raise FileExistsError(f"{dst} already exists")
    shutil.move(str(src), str(dst))


def _prune(folder: Path, stop: Path) -> None:
    """Remove the EMPTY folders from ``folder`` up to (not including) ``stop``; a folder
    holding anything stays."""
    inner = folder.rglob("*") if folder.is_dir() else ()
    for here in sorted((p for p in inner if p.is_dir()),
                       key=lambda p: len(p.parts), reverse=True):
        try:
            here.rmdir()
        except OSError:
            pass
    here = folder
    while here != stop and stop in here.parents:
        try:
            here.rmdir()
        except OSError:
            return
        here = here.parent


def back_up(condition_folder, per_movie: dict, shared=(), *,
            stamp: str | None = None) -> Backup | None:
    """Move the earlier results that exist into ``backups/<stamp>/`` inside the condition,
    each at its own relative path. Returns the `Backup`, or None when there was nothing.

    ALL OR NOTHING: when one move fails, the ones made are put back, and `ReplaceError`
    says which file and what to do; if putting back fails too, it names those files and
    where they are."""
    condition = Path(condition_folder)
    items = [(movie, rel) for movie, rels in per_movie.items() for rel in rels]
    items += [(None, rel) for rel in shared]
    items = [(movie, rel) for movie, rel in items if os.path.lexists(condition / rel)]
    if not items:
        return None
    folder = _new_folder(condition / BACKUPS_FOLDER, stamp)
    moved = []
    for movie, rel in items:
        try:
            _move(condition / rel, folder / rel)
        except Exception as exc:                       # noqa: BLE001 - re-raised named
            stuck = []
            for done in reversed(moved):
                try:
                    _move(folder / done, condition / done)
                except Exception as back:               # noqa: BLE001 - named below
                    stuck.append(f"{done} ({type(back).__name__}: {back})")
            _prune(folder, condition)
            where = f"{condition.name}/{rel}"
            if stuck:
                raise ReplaceError(
                    f"{where} could not be moved into {_rel(condition, folder)} "
                    f"({type(exc).__name__}: {exc}), and {len(stuck)} result(s) already moved "
                    f"could not be put back: {'; '.join(stuck[:3])}. They are in {folder}. "
                    f"Put them back by hand before tracking this condition.") from exc
            raise ReplaceError(
                f"the earlier results could not be moved aside: {where} "
                f"({type(exc).__name__}: {exc}). Nothing was changed or tracked. Close any "
                f"program using the file and try again.") from exc
        moved.append(rel)
    found: dict = {}
    for movie, rel in items:
        if movie is not None:
            found.setdefault(movie, []).append(rel)
    return Backup(condition=condition, folder=folder,
                  movies={m: tuple(r) for m, r in found.items()},
                  shared=tuple(rel for movie, rel in items if movie is None))


def restore(backup: Backup | None, movies=None, *, scratch=(), shared: bool = False,
            current: dict | None = None) -> dict:
    """Put the earlier results of ``movies`` back (None: every movie), and the shared ones
    too with ``shared``. What stands at a path now (the unfinished run's) is moved into
    ``backups/<stamp>/unfinished/``, or removed where it is in ``scratch`` (u-track's frame
    copies). ``current`` ``{movie: [paths]}`` is what the tracker's items list finds NOW
    (`trackmate_items`, `utrack_items`): an item the unfinished run wrote where the earlier
    run had none is moved aside too, so the movie holds its earlier results alone.
    Returns ``{"restored": [movies], "errors": [words]}``; a failure is reported, never
    raised, so the caller can still record where the files are."""
    out = {"restored": [], "errors": []}
    if backup is None:
        return out
    condition, folder = backup.condition, backup.folder
    scratch = frozenset(scratch)
    targets = list(backup.movies) if movies is None else [m for m in movies
                                                          if m in backup.movies]

    def clear(rel: str) -> None:
        here = condition / rel
        if not os.path.lexists(here):
            return
        if rel in scratch:
            if here.is_dir() and not here.is_symlink():
                shutil.rmtree(here)
            else:
                here.unlink()
        else:
            _move(here, folder / UNFINISHED_FOLDER / rel)

    def put_back(rel: str) -> bool:
        try:
            clear(rel)
            _move(folder / rel, condition / rel)
            return True
        except Exception as exc:                       # noqa: BLE001 - reported, see above
            out["errors"].append(f"{rel}: {type(exc).__name__}: {exc}; the earlier one is "
                                 f"in {backup.relative}")
            return False

    def set_aside(rel: str) -> bool:
        try:
            clear(rel)
            return True
        except Exception as exc:                       # noqa: BLE001 - reported, see above
            out["errors"].append(f"{rel}: {type(exc).__name__}: {exc}; it was left where it "
                                 f"is, beside the earlier results")
            return False

    for movie in targets:
        earlier = backup.movies[movie]
        extra = [rel for rel in (current or {}).get(movie, ()) if rel not in earlier]
        if all([set_aside(rel) for rel in extra] + [put_back(rel) for rel in earlier]):
            out["restored"].append(movie)
    if shared:
        for rel in backup.shared:
            put_back(rel)
    _prune(folder, condition)
    return out


def summary(backup: Backup | None, *, tracked=(), kept=(), errors=(),
            finished: bool = True) -> dict | None:
    """The run record's ``replaced`` entry: where the earlier results went, the movies
    tracked anew and those that kept their earlier results. None for a run that replaced
    nothing. ``finished`` False is the record written before the run."""
    if backup is None:
        return None
    entry = {"earlier_results": backup.relative,
             "earlier_movies": sorted(backup.movies)}
    if not finished:
        entry["note"] = ("the run has not ended: until it does, the earlier results are in "
                         "earlier_results")
        return entry
    entry.update(tracked_anew=sorted(tracked), kept_earlier=sorted(kept),
                 errors=list(errors),
                 note=("each movie holds either its new results or its earlier ones; what "
                       "the new run replaced is in earlier_results, and what an unfinished "
                       f"run left is in its {UNFINISHED_FOLDER}/ folder"))
    return entry
