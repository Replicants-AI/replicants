"""Portable file data shared by the Room computer and its sandbox worker."""
from __future__ import annotations

import base64
import binascii
import re
import unicodedata


DISK_BYTES = 1_000_000
DISK_FILES = 128
PACKET_BYTES = 1_600_000
_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'}
_NUMBERED_DEVICE = re.compile(r'(?:COM|LPT)[0-9¹²³]$', re.IGNORECASE)


class DiskError(ValueError):
    pass


def file_path(value):
    """Return a portable relative file identifier without interpreting OS paths."""
    if not isinstance(value, str) or not value or len(value.encode('utf-8', errors='surrogatepass')) > 180:
        raise DiskError('invalid_room_path')
    value = unicodedata.normalize('NFC', value)
    if any(char in '\\:*?"<>|' or unicodedata.category(char) in {'Cc', 'Cs'} for char in value):
        raise DiskError('invalid_room_path')
    for part in value.split('/'):
        name = part.partition('.')[0].rstrip(' ')
        if (not part or part in {'.', '..'} or part.endswith((' ', '.'))
                or name.upper() in _RESERVED or _NUMBERED_DEVICE.fullmatch(name)):
            raise DiskError('invalid_room_path')
    return value


def disk_files(value):
    """Validate the complete transaction before accepting worker or saved data."""
    if not isinstance(value, dict):
        raise DiskError('invalid_room_disk')
    if len(value) > DISK_FILES:
        raise DiskError('room_disk_file_limit')
    files, seen, total = {}, {}, 0
    for path, encoded in value.items():
        path = file_path(path)
        folded = path.casefold()
        if folded in seen or not isinstance(encoded, str) or len(encoded) > 4 * ((DISK_BYTES + 2) // 3):
            raise DiskError('invalid_room_disk')
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise DiskError('invalid_room_disk') from exc
        total += len(content)
        if total > DISK_BYTES:
            raise DiskError('room_disk_size_limit')
        seen[folded] = path
        files[path] = base64.b64encode(content).decode('ascii')
    for path in seen:
        parent, _, _ = path.rpartition('/')
        while parent:
            if parent in seen:
                raise DiskError('room_path_conflict')
            parent, _, _ = parent.rpartition('/')
    return files
