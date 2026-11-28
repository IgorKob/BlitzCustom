"""Звуки игры: пакеты Wwise (AKPK) внутри DVPL.

Пакет устроен так (проверено на реальных файлах):

    "AKPK" | headerSize | версия | карта языков | банк | таблица файлов | данные

Таблица файлов — записи по 20 байт:

    id u32 | язык u32 | размер u32 | смещение u32 | резерв u32

Смещения идут подряд от начала данных, поэтому пакет можно пересобрать:
заменить нужные блоки, пересчитать размеры и смещения, записать данные.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from dvpl import parse_dvpl, read_dvpl

MAGIC = b"AKPK"
ENTRY_SIZE = 20


@dataclass
class SoundEntry:
    """Один звук внутри пакета."""

    sound_id: int
    language: int
    size: int
    offset: int

    @property
    def label(self) -> str:
        return f"звук {self.sound_id}"


@dataclass
class SoundPack:
    """Разобранный пакет: заголовок, таблица и данные."""

    header: bytes  # весь префикс пакета до данных
    entries: list[SoundEntry]
    data: bytes
    table_offset: int

    @property
    def count(self) -> int:
        return len(self.entries)

    def blob(self, index: int) -> bytes:
        entry = self.entries[index]
        start = entry.offset - self.entries[0].offset
        return self.data[start:start + entry.size]


def is_pack(path: Path) -> bool:
    """Пакет ли это Wwise (по первые байтам содержимого DVPL)."""
    try:
        payload, _ = read_dvpl(path)
    except Exception:
        return False
    return payload.startswith(MAGIC)


def parse_pack(payload: bytes) -> SoundPack:
    """Разбирает пакет по таблице записей фиксированного размера."""
    if not payload.startswith(MAGIC):
        raise ValueError("Это не пакет Wwise (нет сигнатуры AKPK)")
    header_size, _version = struct.unpack_from("<II", payload, 4)

    # Ищем таблицу: записи по 20 байт, у которых смещения идут подряд
    # от начала данных и заканчиваются точно в конце файла.
    total = len(payload)
    for table_offset in range(16, min(header_size + 96, total - ENTRY_SIZE)):
        count = _count_at(payload, table_offset, total)
        if count is None:
            continue
        entries = _read_entries(payload, table_offset, count)
        data_start = entries[0].offset
        written = sum(entry.size for entry in entries)
        if data_start + written == total:
            # префикс сохраняем целиком: в нём могут лежать данные других банков,
            # их нельзя пересобирать «по кускам»
            prefix = payload[:data_start]
            return SoundPack(prefix, entries, payload[data_start:], table_offset)
    raise ValueError("Не удалось найти таблицу звуков в пакете")


def _count_at(payload: bytes, table_offset: int, total: int) -> int | None:
    """Подбирает число записей, при котором данные сходятся к концу файла."""
    for count in range(1, 4096):
        end = table_offset + count * ENTRY_SIZE
        if end + 4 > total:
            return None
        first_offset, = struct.unpack_from("<I", payload, table_offset + 12)
        if not 0 < first_offset < total:
            return None
        sizes = 0
        offset = first_offset
        ok = True
        for index in range(count):
            base = table_offset + index * ENTRY_SIZE
            size, position = struct.unpack_from("<II", payload, base + 8)
            if position != offset:
                ok = False
                break
            sizes += size
            offset += size
        if not ok:
            continue
        if offset == total:
            return count
    return None


def _read_entries(payload: bytes, table_offset: int, count: int) -> list[SoundEntry]:
    entries: list[SoundEntry] = []
    for index in range(count):
        base = table_offset + index * ENTRY_SIZE
        sound_id, language, size, offset, _reserved = struct.unpack_from(
            "<IIIII", payload, base)
        entries.append(SoundEntry(sound_id, language, size, offset))
    return entries


def rebuild_pack(pack: SoundPack, blobs: list[bytes]) -> bytes:
    """Собирает пакет заново: новые блоки звуков и пересчитанные смещения."""
    if len(blobs) != pack.count:
        raise ValueError("Число блоков не совпадает с таблицей")

    prefix = bytearray(pack.header)  # заголовок и данные других банков
    offset = pack.entries[0].offset
    for index, (entry, blob) in enumerate(zip(pack.entries, blobs)):
        base = pack.table_offset + index * ENTRY_SIZE
        struct.pack_into("<II", prefix, base + 8, len(blob), offset)
        offset += len(blob)
    return bytes(prefix) + b"".join(blobs)


def read_pack(path: Path) -> tuple[SoundPack, dict]:
    """Читает пакет из DVPL-файла игры."""
    payload, meta = read_dvpl(path)
    return parse_pack(payload), meta


def verify_roundtrip(path: Path) -> tuple[bool, str]:
    """Проверяет, что пересборка без изменений совпадает байт в байт."""
    payload, _meta = read_dvpl(path)
    pack = parse_pack(payload)
    rebuilt = rebuild_pack(pack, [pack.blob(index) for index in range(pack.count)])
    if rebuilt == payload:
        return True, f"{pack.count} звуков, пересборка совпала"
    return False, ("пересборка отличается: "
                   f"{len(rebuilt)} байт против {len(payload)}")
