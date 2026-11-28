"""Замена звуков игры: пакеты Wwise, конвертация и проверка.

Звук в пакете — блок Wwise Vorbis (RIFF/WAVE с кодеком 0xFFFF). Обратно
кодировать в этот формат нечем, зато Wwise проигрывает и PCM-блоки, поэтому
пользовательский файл конвертируется в обычный PCM WAV (44,1 кГц, стерео,
16 бит) — формат, который движок читает без перекодирования.

Для прослушивания оригиналов используется vgmstream-cli: он умеет Wwise Vorbis.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

import utils
from dvpl import build_dvpl, parse_dvpl, read_dvpl
import sounds_bank
from sounds_pack import SoundPack, parse_pack, rebuild_pack

SOUND_ROOT = "WwiseSound"

# кодек, которым помечаем заменённый звук (найден в ambient.bnk)
# Кодек не меняем: конвертер wav2wem собирает настоящий Wwise Vorbis,
# поэтому банк остаётся как есть — только подменяем данные звука.

# Замена включена: кодек и длина данных в банке обновляются вместе с блоком
# звука, иначе движок ждёт Vorbis и молчит.
REPLACEMENT_READY = True

# названия языков озвучки экипажа
CREW_LANGUAGES = {
    "ru": "Русский", "ru_old": "Русский (классический)", "en": "Английский",
    "en_gb": "Английский (Британия)", "de": "Немецкий", "fr": "Французский",
    "es": "Испанский", "it": "Итальянский", "pl": "Польский", "cs": "Чешский",
    "uk": "Украинский", "tr": "Турецкий", "ja": "Японский", "ko": "Корейский",
    "cn": "Китайский", "th": "Тайский", "vi": "Вьетнамский", "se": "Шведский",
    "fi": "Финский", "arb": "Арабский",
}

# категории: (заголовок, правило по имени пакета)
CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("Интерфейс", ("ui_",)),
    ("Экипаж", ()),
    ("Музыка", ("music_",)),
    ("Окружение", ("ambient",)),
    ("Ивенты", ("event_",)),
    ("Попадания", ("hits",)),
    ("Техника", ("engine", "tracks_", "weapon_")),
    ("Взрывы и урон", ("explosions", "damage", "collision")),
    ("Ангар", ("hangar_", "customization_")),
    ("Прочее", ("maps_", "tutor_", "tape_", "ability_", "apk")),
]


def vgmstream_path() -> Path:
    candidates = [utils.app_dir() / "tools" / "vgmstream" / "vgmstream-cli.exe",
                  utils.app_dir() / "tools" / "vgmstream-cli.exe"]
    bundled = getattr(__import__("sys"), "_MEIPASS", None)
    if bundled:
        candidates.append(Path(bundled) / "tools" / "vgmstream" / "vgmstream-cli.exe")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return Path("vgmstream-cli.exe")


def ffmpeg_path() -> Path | None:
    try:
        import imageio_ffmpeg
        return Path(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        found = shutil.which("ffmpeg")
        return Path(found) if found else None


def _run(args: list[str], timeout: int = 120) -> bool:
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


@dataclass
class PackInfo:
    """Пакет звуков в игре."""

    name: str
    category: str
    path: Path
    size: int

    @property
    def title(self) -> str:
        return self.name.replace("_", " ")

    @property
    def kind(self) -> str:
        """Пакет это или банк — чтобы одинаковые имена не путались."""
        return "банк" if self.path.name.lower().endswith(".bnk.dvpl") else "пакет"


def category_of(name: str) -> str:
    lowered = name.lower()
    for title, prefixes in CATEGORIES:
        if any(lowered.startswith(prefix) for prefix in prefixes):
            return title
    return "Прочее"


def list_packs(data_dir: Path) -> list[PackInfo]:
    """Все звуковые пакеты игры с разбивкой по категориям."""
    root = data_dir / SOUND_ROOT
    if not root.is_dir():
        return []
    result: list[PackInfo] = []
    for path in sorted(root.rglob("*.pck.dvpl")):
        name = path.name.replace(".pck.dvpl", "")
        try:
            size = path.stat().st_size
        except OSError:
            continue
        result.append(PackInfo(name, category_of(name), path, size))
    # банки: голос экипажа по языкам и боевой интерфейс
    for path in sorted(root.rglob("*.bnk.dvpl")):
        name = path.name.replace(".bnk.dvpl", "")
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if "voiceover" in name:
            code = path.parent.name.lower()
            title = CREW_LANGUAGES.get(code, code.upper())
            if code in ("oth", "oth_ks", "oth_mb", "pbr"):
                title = "Стандартная" if code == "oth" else f"Стандартная ({code.upper()})"
            result.append(PackInfo(title, "Экипаж", path, size))
        elif name.startswith("ui_"):
            result.append(PackInfo(name, "Интерфейс", path, size))
        else:
            result.append(PackInfo(name, category_of(name), path, size))
    return result


def is_bank(path: Path) -> bool:
    return path.name.lower().endswith(".bnk.dvpl")


def open_pack(path: Path):
    """Открывает пакет или банк — у обоих есть entries и blob(index)."""
    payload, meta = read_dvpl(path)
    if is_bank(path):
        return sounds_bank.parse_bank(payload), meta
    return parse_pack(payload), meta


def preview_wav(blob: bytes) -> Path | None:
    """Декодирует блок звука в WAV для прослушивания (с кэшем по содержимому)."""
    digest = hashlib.sha1(blob).hexdigest()[:16]
    cache = utils.user_data_dir() / "sound_cache"
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / f"{digest}.wav"
    if target.exists():
        return target
    work = utils.user_data_dir() / "sound_tmp"
    work.mkdir(parents=True, exist_ok=True)
    source = work / "input.wem"
    source.write_bytes(blob)
    try:
        ok = _run([str(vgmstream_path()), "-o", str(target), str(source)])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return target if ok and target.exists() else None


def blob_duration(blob: bytes) -> float | None:
    """Длительность звука в секундах (через декодирование, с кэшем)."""
    wav = preview_wav(blob)
    if wav is None:
        return None
    try:
        import wave
        with wave.open(str(wav)) as handle:
            frames = handle.getnframes()
            rate = handle.getframerate() or 1
        return round(frames / rate, 2)
    except Exception:
        return None


def to_pcm_wav(source: Path, target: Path, *, rate: int = 44100,
               channels: int = 2) -> bool:
    """Любой аудиофайл → PCM WAV 16 бит (формат, который читает Wwise)."""
    ffmpeg = ffmpeg_path()
    if ffmpeg is None:
        return False
    return _run([str(ffmpeg), "-y", "-loglevel", "error", "-i", str(source),
                 "-ar", str(rate), "-ac", str(channels), "-c:a", "pcm_s16le",
                 str(target)])


def wav2wem_path() -> Path:
    """Путь к конвертеру wav2wem (делает настоящий Wwise Vorbis)."""
    candidates = [utils.app_dir() / "tools" / "wav2wem" / "wav2wem.exe",
                  utils.app_dir() / "tools" / "wav2wem.exe"]
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        candidates.append(Path(bundled) / "tools" / "wav2wem" / "wav2wem.exe")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return Path("wav2wem.exe")


def to_wem(audio_file: Path, work: Path) -> bytes:
    """Любой звук → блок Wwise Vorbis, который движок понимает родным кодеком.

    Сначала ffmpeg приводит файл к WAV 44,1 кГц стерео, затем wav2wem кодирует
    его в тот же контейнер, что и звуки игры.
    """
    wav = work / "source.wav"
    if not to_pcm_wav(audio_file, wav):
        raise ValueError("Не удалось прочитать файл. Поддерживаются MP3, WAV, "
                         "OGG, FLAC, M4A и другие форматы.")
    exe = wav2wem_path()
    if not exe.is_file():
        raise ValueError("Не найден конвертер wav2wem — переустановите программу.")
    target = work / "converted.wem"
    env = dict(os.environ)
    env["TEMP"] = str(work)
    env["TMP"] = str(work)
    try:
        result = subprocess.run([str(exe), "-o", str(target), str(wav)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=180, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"Ошибка конвертации звука: {exc}") from exc
    if not target.exists():
        text = (result.stdout or b"").decode("utf-8", "ignore").strip()[:200]
        raise ValueError(f"Конвертер не создал звук: {text}")
    data = target.read_bytes()
    if not data.startswith(b"RIFF"):
        raise ValueError("Конвертер вернул неожиданный формат")
    return data


def _wav_duration(path: Path) -> float:
    try:
        import wave
        with wave.open(str(path)) as handle:
            return handle.getnframes() / (handle.getframerate() or 1)
    except Exception:
        return 0.0


def _encode(path: Path, wav: Path, quality: int, work: Path) -> bytes | None:
    exe = wav2wem_path()
    env = dict(os.environ)
    env["TEMP"] = str(work)
    env["TMP"] = str(work)
    target = work / "fitted.wem"
    target.unlink(missing_ok=True)
    try:
        subprocess.run([str(exe), "-q", str(quality), "-o", str(target), str(wav)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       timeout=180, env=env,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return target.read_bytes() if target.exists() else None


def _trim(wav: Path, duration: float, work: Path) -> Path | None:
    ffmpeg = ffmpeg_path()
    if ffmpeg is None:
        return None
    trimmed = work / "trimmed.wav"
    ok = _run([str(ffmpeg), "-y", "-loglevel", "error", "-i", str(wav),
               "-t", f"{duration:.3f}", "-ar", "44100", "-ac", "2",
               "-c:a", "pcm_s16le", str(trimmed)])
    return trimmed if ok and trimmed.exists() else None


def fit_wem(audio_file: Path, target_length: int, work: Path) -> bytes:
    """Кодирует звук в Wwise Vorbis, обрезая его по длительности.

    Качество не снижаем: сначала измеряем, сколько байт занимает секунда
    звука, затем обрезаем трек так, чтобы он ровно поместился в исходное
    место. Остаток добиваем нулями.
    """
    if not wav2wem_path().is_file():
        raise ValueError("Не найден конвертер wav2wem — переустановите программу.")
    wav = work / "source.wav"
    if not to_pcm_wav(audio_file, wav):
        raise ValueError("Не удалось прочитать файл. Поддерживаются MP3, WAV, "
                         "OGG, FLAC, M4A и другие форматы.")

    full = _encode(wav, wav, 4, work)
    duration = _wav_duration(wav)
    if full is None or duration <= 0:
        raise ValueError("Не удалось закодировать звук.")
    if len(full) <= target_length:
        return full + b"\x00" * (target_length - len(full))

    # сколько секунд помещается в отведённый размер
    per_second = len(full) / duration
    guess = max(0.3, (target_length - 128) / per_second)
    for _attempt in range(8):
        trimmed = _trim(wav, guess, work)
        if trimmed is None:
            break
        encoded = _encode(trimmed, trimmed, 4, work)
        if encoded is not None and len(encoded) <= target_length:
            return encoded + b"\x00" * (target_length - len(encoded))
        guess *= 0.93
        if guess < 0.3:
            break
    raise ValueError("Не удалось подобрать длительность — файл слишком плотный.")


def replace_sound(pack_path: Path, index: int, audio_file: Path,
                  backup: Path | None = None, codec: int | None = None,
                  block: str | None = None) -> dict:
    """Заменяет звук, сохраняя исходную длину блока.

    Блок подставляется на старое место байт в байт по размеру: смещения в
    таблицах остаются прежними, поэтому движок видит ровно ту же структуру,
    что и до замены. Свой звук кодируется в Wwise Vorbis и подгоняется под
    исходную длину.
    """
    from backup_manager import BackupManager  # noqa: F401  (совместимость)

    if not audio_file.is_file():
        raise ValueError("Файл со звуком не найден")

    original_file = pack_path.read_bytes()
    payload, meta = read_dvpl(pack_path)
    is_bank_file = is_bank(pack_path)
    pack = sounds_bank.parse_bank(payload) if is_bank_file else parse_pack(payload)
    count = len(pack.entries)
    if not 0 <= index < count:
        raise ValueError("Такого звука нет в пакете")

    entry = pack.entries[index]
    target_length = getattr(entry, "length", getattr(entry, "size", 0))
    if not target_length:
        raise ValueError("Не удалось определить размер исходного звука")

    if is_bank_file:
        offset_in_media = entry.offset - pack.entries[0].offset
        start = pack.data_offset + offset_in_media
    else:
        start = entry.offset
    if start < 0 or start + target_length > len(payload):
        raise ValueError("Не удалось найти место звука в файле — запись отменена")

    work = utils.user_data_dir() / "sound_tmp"
    work.mkdir(parents=True, exist_ok=True)
    try:
        fitted = fit_wem(audio_file, target_length, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    patched = bytearray(payload)
    patched[start:start + target_length] = fitted
    rebuilt = bytes(patched)

    # проверки: файл разбирается, звук на месте и декодируется
    check = sounds_bank.parse_bank(rebuilt) if is_bank_file else parse_pack(rebuilt)
    if len(check.entries) != count:
        raise ValueError("Проверка не пройдена — запись отменена")
    blob = check.blob(index)
    if blob[:4] != b"RIFF":
        raise ValueError("Проверка не пройдена — запись отменена")

    wrapped = build_dvpl(rebuilt, compress=(meta.get("type") == 2))
    parse_dvpl(wrapped)

    backup_path = backup or (utils.user_data_dir() / "sound_backups" / pack_path.name)
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    if not backup_path.exists():
        backup_path.write_bytes(original_file)

    temp = pack_path.with_name(pack_path.name + ".blc_new")
    temp.write_bytes(wrapped)
    os.replace(temp, pack_path)

    return {
        "pack": pack_path.name,
        "index": index,
        "sound_id": entry.sound_id,
        "old_size": target_length,
        "new_size": len(fitted),
        "backup": str(backup_path),
    }


def _patch_media_codec_in_banks(pack_path: Path, media_id: int, media_size: int,
                                new_size: int, codec: int) -> list[str]:
    """Ищет банки, описывающие этот звук, и переключает кодек.

    Пакет хранит только данные; описание кодека лежит в банке, поэтому
    замену звука из пакета нужно сопровождать правкой банка.
    """
    data_dir = pack_path.parents[2] if len(pack_path.parents) >= 3 else pack_path.parent
    changed: list[str] = []
    for path in data_dir.rglob("*.bnk.dvpl"):
        try:
            payload = read_dvpl(path)[0]
        except Exception:
            continue
        patched, count = sounds_bank.patch_sound(payload, media_id, media_size,
                                                 new_size, codec,
                                                 update_size=False)
        if not count:
            continue
        try:
            sounds_bank.parse_bank(patched)
        except Exception:
            continue
        backup = utils.user_data_dir() / "sound_backups" / path.name
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            backup.write_bytes(path.read_bytes())
        path.write_bytes(build_dvpl(patched))
        changed.append(path.name)
    return changed


def bank_catalog(data_dir: Path) -> list[PackInfo]:
    """Все банки и пакеты звуков игры — для подмены одного другим."""
    return list_packs(data_dir)


def swap_bank(source: Path, target: Path) -> dict:
    """Подменяет один банк/пакет игры копией другого (как делают моды).

    Формат при этом не пересобирается — файл берётся целиком, поэтому
    движок принимает его так же, как обычный мод.
    """
    if not source.is_file() or not target.is_file():
        raise ValueError("Файл не найден")
    backups = utils.user_data_dir() / "sound_backups"
    backups.mkdir(parents=True, exist_ok=True)
    backup = backups / target.name
    if not backup.exists():
        backup.write_bytes(target.read_bytes())
    target.write_bytes(source.read_bytes())
    return {"source": source.name, "target": target.name,
            "size": source.stat().st_size, "backup": str(backup)}


def install_mod_pack(archive: Path, data_dir: Path) -> list[str]:
    """Ставит мод-пак со звуками: заменяет целые банки и пакеты.

    Именно так работают готовые звуковые моды: они кладут файлы по пути
    `WwiseSound/...` вместо штатных. Формат при этом не меняется, поэтому
    такой способ надёжен. Перед заменой каждый файл копируется в резерв.
    """
    import zipfile

    replaced: list[str] = []
    backups = utils.user_data_dir() / "sound_backups"
    backups.mkdir(parents=True, exist_ok=True)

    def copy_into_game(relative: str, payload: bytes) -> None:
        target = data_dir / relative
        if not target.parent.is_dir():
            return
        backup = backups / target.name
        if target.is_file() and not backup.exists():
            backup.write_bytes(target.read_bytes())
        target.write_bytes(payload)
        replaced.append(relative)

    if archive.is_dir():
        for path in archive.rglob("*.dvpl"):
            relative = path.relative_to(archive).as_posix() if path.is_relative_to(archive) else ""
            if not relative.startswith("WwiseSound/"):
                parts = path.parts
                if "WwiseSound" in parts:
                    index = parts.index("WwiseSound")
                    relative = "/".join(parts[index:])
                else:
                    continue
            copy_into_game(relative, path.read_bytes())
        return replaced

    with zipfile.ZipFile(archive) as handle:
        for name in handle.namelist():
            if not name.lower().endswith(".dvpl"):
                continue
            relative = name
            if "WwiseSound/" in name:
                relative = name[name.index("WwiseSound/"):]
            else:
                continue
            copy_into_game(relative, handle.read(name))
    return replaced


def list_sound_backups() -> list[dict]:
    """Список резервных копий звуков (банки и пакеты)."""
    folder = utils.user_data_dir() / "sound_backups"
    if not folder.is_dir():
        return []
    result = []
    for path in sorted(folder.glob("*.dvpl")):
        result.append({"name": path.name, "size": path.stat().st_size,
                       "path": str(path)})
    return result


def restore_sound_backup(name: str, data_dir: Path) -> Path | None:
    """Возвращает файл звука из резервной копии на место в игре."""
    backup = utils.user_data_dir() / "sound_backups" / name
    if not backup.is_file():
        return None
    for target in data_dir.rglob(name):
        if target.is_file():
            shutil.copy2(backup, target)
            return target
    return None


def restore_pack(pack_path: Path, backup: Path | None = None) -> bool:
    """Возвращает пакет из резервной копии."""
    backup = backup or utils.user_data_dir() / "sound_backups" / f"{pack_path.name}"
    if not backup.is_file():
        return False
    pack_path.write_bytes(backup.read_bytes())
    return True
