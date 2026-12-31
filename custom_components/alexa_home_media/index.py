"""Local media library index + fuzzy search. No Home Assistant imports."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".ogg", ".wav", ".flac"}
PLAYLIST_EXTENSIONS = {".m3u", ".m3u8"}


@dataclass
class MediaItem:
    relative_path: str  # posix-style, relative to the media folder
    title: str
    artist: str | None = None
    album: str | None = None
    duration: float | None = None  # seconds
    bitrate: int | None = None  # bits/sec
    sample_rate: int | None = None  # Hz
    size: int = 0

    @property
    def extension(self) -> str:
        return Path(self.relative_path).suffix.lower()

    @property
    def folder(self) -> str:
        parent = Path(self.relative_path).parent.as_posix()
        return "" if parent == "." else parent


@dataclass
class Playlist:
    relative_path: str
    title: str
    entries: list[str] = field(default_factory=list)  # relative paths, in order


def _title_from_filename(path: Path) -> tuple[str, str | None]:
    stem = re.sub(r"^\d{1,3}[\s._-]+", "", path.stem).replace("_", " ").strip()
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return title.strip(), artist.strip()
    return stem, None


def _probe(path: Path, item: MediaItem) -> None:
    """Fill duration/bitrate/sample-rate/tags via mutagen when available."""
    try:
        import mutagen  # type: ignore
    except ImportError:
        return
    try:
        audio = mutagen.File(path, easy=True)
    except Exception:  # noqa: BLE001 - a corrupt file must not break the scan
        return
    if audio is None:
        return
    info = getattr(audio, "info", None)
    if info is not None:
        item.duration = getattr(info, "length", None) or None
        item.bitrate = getattr(info, "bitrate", None) or None
        item.sample_rate = getattr(info, "sample_rate", None) or None
    tags = getattr(audio, "tags", None) or {}
    def _first(key: str) -> str | None:
        value = tags.get(key) if hasattr(tags, "get") else None
        if isinstance(value, list) and value:
            return str(value[0])
        return str(value) if value else None
    item.title = _first("title") or item.title
    item.artist = _first("artist") or item.artist
    item.album = _first("album") or item.album


class MediaIndex:
    """Recursive scan of a media folder with fuzzy title search."""

    def __init__(self, media_folder: str | Path) -> None:
        self.media_folder = Path(media_folder)
        self.items: list[MediaItem] = []
        self.playlists: list[Playlist] = []
        self._by_path: dict[str, MediaItem] = {}

    def scan(self) -> "MediaIndex":
        self.items = []
        self.playlists = []
        if not self.media_folder.is_dir():
            self._by_path = {}
            return self
        for path in sorted(self.media_folder.rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            relative = path.relative_to(self.media_folder).as_posix()
            suffix = path.suffix.lower()
            if suffix in AUDIO_EXTENSIONS:
                title, artist = _title_from_filename(path)
                item = MediaItem(
                    relative_path=relative,
                    title=title,
                    artist=artist,
                    album=path.parent.name if path.parent != self.media_folder else None,
                    size=path.stat().st_size,
                )
                _probe(path, item)
                self.items.append(item)
            elif suffix in PLAYLIST_EXTENSIONS:
                self.playlists.append(self._read_playlist(path, relative))
        self._by_path = {item.relative_path: item for item in self.items}
        return self

    def _read_playlist(self, path: Path, relative: str) -> Playlist:
        entries: list[str] = []
        try:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            lines = []
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            entry = Path(line)
            if entry.is_absolute():
                try:
                    entries.append(entry.resolve().relative_to(self.media_folder.resolve()).as_posix())
                except ValueError:
                    continue  # outside the media folder: never serve it
            else:
                entries.append((Path(relative).parent / entry).as_posix())
        return Playlist(relative_path=relative, title=path.stem.replace("_", " "), entries=entries)

    def get(self, relative_path: str) -> MediaItem | None:
        return self._by_path.get(relative_path)

    def folders(self) -> list[str]:
        return sorted({item.folder for item in self.items if item.folder})

    def items_in_folder(self, folder: str) -> list[MediaItem]:
        return [item for item in self.items if item.folder == folder]

    def playlist_items(self, playlist: Playlist) -> list[MediaItem]:
        return [self._by_path[e] for e in playlist.entries if e in self._by_path]

    def find_playlist(self, query: str) -> Playlist | None:
        scored = [(self._score(query, p.title), p) for p in self.playlists]
        scored = [(s, p) for s, p in scored if s >= 0.45]
        return max(scored, key=lambda pair: pair[0])[1] if scored else None

    @staticmethod
    def _normalise(text: str) -> str:
        return re.sub(r"[^a-z0-9 ]", " ", text.lower()).split()

    @classmethod
    def _score(cls, query: str, candidate: str) -> float:
        q_words = cls._normalise(query)
        c_words = cls._normalise(candidate)
        if not q_words or not c_words:
            return 0.0
        q_text, c_text = " ".join(q_words), " ".join(c_words)
        if q_text == c_text:
            return 1.0
        if q_text in c_text:
            return 0.92
        ratio = SequenceMatcher(None, q_text, c_text).ratio()
        overlap = len(set(q_words) & set(c_words)) / len(set(q_words))
        return max(ratio, overlap * 0.85)

    def search(self, query: str, limit: int = 5) -> list[tuple[float, MediaItem]]:
        scored = []
        for item in self.items:
            haystacks = [item.title]
            if item.artist:
                haystacks.append(f"{item.artist} {item.title}")
            score = max(self._score(query, h) for h in haystacks)
            if score >= 0.45:
                scored.append((score, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[:limit]

    def best_match(self, query: str) -> MediaItem | None:
        results = self.search(query, limit=1)
        return results[0][1] if results else None
