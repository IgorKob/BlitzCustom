"""Банки Wwise (.bnk): голос экипажа и другие звуковые банки.

Структура проверена на реальных файлах:

    "BKHD" | размер | данные заголовка
    "DIDX" | размер | записи по 12 байт: id, смещение, длина
    "DATA" | размер | сами звуки подряд
    "HIRC" | размер | описание событий

Пересборка: заменить блок в DATA, обновить смещения и длины в DIDX,
пересчитать размеры чанков. Всё остальное копируется байт в байт.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from dvpl import read_dvpl

ENTRY = 12


@dataclass
class BankEntry:
    sound_id: int
    offset: int
    length: int

    @property
    def size(self) -> int:
        return self.length


@dataclass
class SoundBank:
    prefix: bytes      # всё до чанка DATA включительно (BKHD + DIDX + "DATA" + размер)
    entries: list[BankEntry]
    media: bytes       # содержимое DATA
    suffix: bytes      # всё после DATA (HIRC и прочее)
    didx_offset: int   # где лежит таблица DIDX (для правки)
    data_offset: int   # где начинаются данные

    def blob(self, index: int) -> bytes:
        entry = self.entries[index]
        start = entry.offset - self.entries[0].offset
        return self.media[start:start + entry.length]


def parse_bank(payload: bytes) -> SoundBank:
    """Разбирает банк по чанкам BKHD / DIDX / DATA."""
    if b"BKHD" not in payload[:64]:
        raise ValueError("Это не банк Wwise")
    didx_pos = payload.find(b"DIDX")
    data_pos = payload.find(b"DATA")
    if didx_pos < 0 or data_pos < 0:
        raise ValueError("В банке нет таблицы DIDX или данных DATA")

    didx_size, = struct.unpack_from("<I", payload, didx_pos + 4)
    data_size, = struct.unpack_from("<I", payload, data_pos + 4)
    count = didx_size // ENTRY
    entries: list[BankEntry] = []
    for index in range(count):
        base = didx_pos + 8 + index * ENTRY
        sound_id, offset, length = struct.unpack_from("<III", payload, base)
        entries.append(BankEntry(sound_id, offset, length))
    if not entries:
        raise ValueError("В банке не нашлось встроенных звуков")

    media_start = data_pos + 8
    media = payload[media_start:media_start + data_size]
    prefix = payload[:media_start]
    suffix = payload[media_start + data_size:]
    return SoundBank(prefix, entries, media, suffix, didx_pos, media_start)


def rebuild_bank(bank: SoundBank, blobs: list[bytes]) -> bytes:
    """Собирает банк заново с новыми блоками звуков."""
    if len(blobs) != len(bank.entries):
        raise ValueError("Число блоков не совпадает с таблицей DIDX")

    prefix = bytearray(bank.prefix)
    # зазоры между блоками берём из оригинала: там выравнивание по 16 байт,
    # но встречаются и свои отступы — сохраняем их как есть
    gaps: list[int] = []
    for index in range(len(bank.entries) - 1):
        current = bank.entries[index]
        following = bank.entries[index + 1]
        gaps.append(max(0, following.offset - (current.offset + current.length)))
    tail = len(bank.media) - (
        bank.entries[-1].offset + bank.entries[-1].length - bank.entries[0].offset) \
        if bank.entries else 0
    offset = bank.entries[0].offset
    chunks: list[bytes] = []
    for index, blob in enumerate(blobs):
        base = bank.didx_offset + 8 + index * ENTRY
        struct.pack_into("<II", prefix, base + 4, offset, len(blob))
        chunks.append(blob)
        gap = gaps[index] if index < len(gaps) else tail
        if gap > 0:
            chunks.append(b"\x00" * gap)
        offset += len(blob) + gap
    body = b"".join(chunks)
    struct.pack_into("<I", prefix, bank.data_offset - 4, len(body))
    return bytes(prefix) + body + bank.suffix


def hirc_objects(payload: bytes):
    """Перебирает объекты HIRC: (тип, смещение данных в payload, длина, данные)."""
    pos = payload.find(b"HIRC")
    if pos < 0:
        return
    size, = struct.unpack_from("<I", payload, pos + 4)
    body_start = pos + 8
    body = payload[body_start: body_start + size]
    if len(body) < 4:
        return
    count, = struct.unpack_from("<I", body, 0)
    offset = 4
    for _ in range(count):
        if offset + 5 > len(body):
            return
        kind = body[offset]
        length, = struct.unpack_from("<I", body, offset + 1)
        start = offset + 5
        data = body[start:start + length]
        yield kind, body_start + start, length, data
        offset = start + length


def sound_objects(payload: bytes, media_id: int | None = None,
                  media_size: int | None = None) -> list[tuple[int, int, int]]:
    """Объекты Sound: (смещение поля кодека, id медиа, размер медиа).

    Отбираем только те, у которых ссылка на медиа и её размер совпадают с
    таблицей DIDX: один и тот же звук может использоваться несколькими
    объектами, и патчить нужно все такие совпадения.
    """
    result: list[tuple[int, int, int]] = []
    for kind, start, length, data in hirc_objects(payload):
        if kind != 2 or len(data) < 17:
            continue
        source, = struct.unpack_from("<I", data, 9)
        size, = struct.unpack_from("<I", data, 13)
        if media_id is not None and source != media_id:
            continue
        if media_size is not None and size != media_size:
            continue
        result.append((start + 4, source, size))
    return result


def codec_offsets(payload: bytes, media_id: int | None = None,
                  media_size: int | None = None) -> dict[int, list[int]]:
    """Карта: id медиа → смещения полей кодека во всех Sound-объектах."""
    mapping: dict[int, list[int]] = {}
    for offset, source, _size in sound_objects(payload, media_id, media_size):
        mapping.setdefault(source, []).append(offset)
    return mapping


def patch_sound(payload: bytes, media_id: int, old_size: int,
                new_size: int, codec: int | None = None,
                update_size: bool = True) -> tuple[bytes, int]:
    """Обновляет описание звука: новый кодек и новый размер данных.

    Размер обязателен: в объекте Sound хранится длина медиа, и если её не
    обновить, банк будет сообщать движку неверную длину.

    Возвращает новый payload и число обновлённых объектов.
    """
    offsets = codec_offsets(payload, media_id, old_size).get(media_id, [])
    if not offsets and not update_size:
        # стриминговый звук: размер в описании не совпадает с размером блока,
        # поэтому ищем только по id
        offsets = codec_offsets(payload, media_id).get(media_id, [])
    patched = bytearray(payload)
    for offset in offsets:
        if codec is not None:
            struct.pack_into("<I", patched, offset, codec)
        if update_size:
            struct.pack_into("<I", patched, offset + 9, new_size)
    return bytes(patched), len(offsets)


def patch_media_info(payload: bytes, media_id: int, old_size: int,
                     new_size: int) -> tuple[bytes, int]:
    """Обновляет длину звука везде, где она записана в HIRC.

    Ссылка на медиа встречается не только в объектах Sound: действия
    воспроизведения тоже хранят копию информации (id + длина). Если обновить
    только Sound, движок возьмёт старую длину из действия и звук не заиграет.
    """
    needle = struct.pack("<I", media_id)
    patched = bytearray(payload)
    updates = 0
    for _kind, start, length, data in hirc_objects(payload):
        position = data.find(needle)
        while position != -1:
            size_at = position + 4
            if size_at + 4 <= len(data):
                value, = struct.unpack_from("<I", data, size_at)
                if value == old_size:
                    struct.pack_into("<I", patched, start + size_at, new_size)
                    updates += 1
            position = data.find(needle, position + 1)
    return bytes(patched), updates


def read_bank(path: Path):
    payload, meta = read_dvpl(path)
    return parse_bank(payload), meta


def verify_roundtrip(path: Path) -> tuple[bool, str]:
    """Проверяет, что пересборка без изменений совпадает байт в байт."""
    payload, _meta = read_dvpl(path)
    bank = parse_bank(payload)
    rebuilt = rebuild_bank(bank, [bank.blob(i) for i in range(len(bank.entries))])
    if rebuilt == payload:
        return True, f"{len(bank.entries)} звуков, пересборка совпала"
    return False, f"пересборка отличается: {len(rebuilt)} против {len(payload)}"
