"""Bounded, portable source and artifact batches for the trusted control plane."""
import io
import os
import re
import stat
import tarfile
import tempfile
from pathlib import Path

MAX_FILE = 100_000_000
MAX_FILES = 1000
MAX_TOTAL = 1_000_000_000
MAX_ARCHIVE = MAX_TOTAL + 4_000_000
_SECRET = re.compile(
    rb"(?i)(?:github_pat_|gh[pousr]_|sk-|xox[baprs]-)[a-z0-9_-]{12,}|"
    rb"(?:AKIA|ASIA)[A-Z0-9]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    rb"\b(?:AIza[\w-]{35}|eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+|(?:glpat-|npm_|pypi-)[\w-]{16,})|"
    rb"(?:password|passwd|secret|token|api[_-]?key|authorization)\s*['\"]?\s*[:=]\s*"
    rb"['\"]?(?:bearer\s+)?[^\s'\"]{6,}|https?://[^\s/@]+:[^\s/@]+@"
)


def safe_name(name: str) -> str:
    """Use the common portable subset of Windows and Linux filenames."""
    if not isinstance(name, str) or len(name) > 240:
        raise ValueError("Invalid transfer path")
    for part in name.split("/"):
        stem = part.split(".")[0].lower()
        if (not re.fullmatch(r"[a-zA-Z0-9_.-]{1,120}", part)
                or part.endswith(".") or part.startswith("-")
                or stem in {"con", "prn", "aux", "nul", "credentials", "secrets", "id_rsa", "id_ed25519"}
                or re.fullmatch(r"(?:com|lpt)[0-9]", stem)
                or part.lower().startswith((".git", ".env", ".ssh", ".aws", ".npmrc", ".netrc"))
                or part.lower().endswith((".pem", ".key", ".pfx", ".p12", ".kdbx", ".env"))
                or re.search(r"(?i)(credential|password|secret|token|id_rsa|id_ed25519)", part)):
            raise ValueError("Unsafe transfer path")
    return name


def validate_names(names: tuple[str, ...]) -> None:
    if not isinstance(names, tuple) or not names or len(names) > MAX_FILES:
        raise ValueError("Invalid file count")
    seen = {}
    files = set()
    for name in names:
        parts = safe_name(name).split("/")
        for index in range(1, len(parts) + 1):
            prefix = "/".join(parts[:index])
            key = prefix.lower()
            if seen.setdefault(key, prefix) != prefix or key in files:
                raise ValueError("Filename collision")
            if index == len(parts):
                if any(other.startswith(key + "/") for other in seen):
                    raise ValueError("File and directory collision")
                files.add(key)


def check_path(path: Path) -> os.stat_result:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Link or reparse point")
    return info


def snapshot(root: Path, names: tuple[str, ...], limit: int) -> bytes:
    """Only transfer explicitly selected regular files from a trusted, exclusive worktree."""
    validate_names(names)
    output = io.BytesIO()
    total = 0
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name in names:
            path = root
            for part in name.split("/"):
                path = path / part
                info = check_path(path)
            total += info.st_size
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_size > MAX_FILE or total > min(MAX_TOTAL, limit)):
                raise ValueError("Unsafe or oversized source")
            with path.open("rb") as stream:
                data = stream.read(info.st_size + 1)
                current = os.fstat(stream.fileno())
                if (len(data) != info.st_size or not os.path.samestat(current, info)
                        or current.st_mtime_ns != info.st_mtime_ns):
                    raise ValueError("Source changed")
            if b"\0" in data or _SECRET.search(data):
                raise ValueError("Binary or credential-like source")
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            entry.mode = 0o600
            archive.addfile(entry, io.BytesIO(data))
    return output.getvalue()


def archive_files(files: dict[str, bytes]) -> bytes:
    """Create a bounded regular-file archive from generated in-memory files."""
    names = tuple(files)
    validate_names(names)
    total = 0
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in files.items():
            if not isinstance(data, bytes) or len(data) > MAX_FILE:
                raise ValueError("Unsafe or oversized generated file")
            total += len(data)
            if total > MAX_TOTAL:
                raise ValueError("Generated files exceed size limit")
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            entry.mode = 0o600
            archive.addfile(entry, io.BytesIO(data))
    return output.getvalue()


def unpack(data: bytes, names: tuple[str, ...]) -> dict[str, bytes]:
    """Parse regular USTAR records only. Never extract an archive onto the host."""
    validate_names(names)
    if len(data) > MAX_ARCHIVE or len(data) % 512:
        raise ValueError("Invalid archive size")
    result = {}
    offset = total = 0
    for expected in names:
        header = data[offset:offset + 512]
        try:
            entry = tarfile.TarInfo.frombuf(header, "ascii", "strict")
        except tarfile.HeaderError as exc:
            raise ValueError("Invalid archive header") from exc
        if (entry.name != expected or entry.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                or entry.linkname or entry.size < 0 or entry.size > MAX_FILE
                or entry.mode < 0 or entry.mode & 0o7000):
            raise ValueError("Unsafe artifact entry")
        total += entry.size
        if total > MAX_TOTAL:
            raise ValueError("Artifact size limit")
        start = offset + 512
        end = start + entry.size
        offset = (end + 511) // 512 * 512
        if offset > len(data) or any(data[end:offset]):
            raise ValueError("Incomplete artifact")
        result[expected] = data[start:end]
    if len(data) - offset < 1024 or any(data[offset:]):
        raise ValueError("Incomplete or unexpected archive entries")
    return result


def publish(root: Path, destination: str, files: dict[str, bytes]) -> None:
    """Publish one new directory under an exclusively managed worktree."""
    if "/" in safe_name(destination):
        raise ValueError("Expected a single destination directory")
    validate_names(tuple(files))
    check_path(root)
    check_path(root.parent)
    target = root / destination
    if any(item.name.casefold() == destination.casefold() for item in root.iterdir()):
        raise FileExistsError("Destination already exists")
    with tempfile.TemporaryDirectory(dir=root.parent) as staging:
        batch = Path(staging) / "batch"
        batch.mkdir()
        for name, data in files.items():
            path = batch / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(data)
        if os.path.lexists(target):
            raise FileExistsError("Destination already exists")
        batch.rename(target)
