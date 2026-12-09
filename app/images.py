import io
import warnings
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

Image.MAX_IMAGE_PIXELS = 60_000_000

FORMATS = {"JPEG": ("image/jpeg", "jpg"), "WEBP": ("image/webp", "webp")}
THUMB_SIZE = (480, 480)


class InvalidImage(ValueError):
    pass


@dataclass
class ProcessedImage:
    mime: str
    ext: str
    width: int
    height: int
    thumbnail: bytes


def process_image(data: bytes) -> ProcessedImage:
    """Valida que os bytes são mesmo um JPEG/WebP legível e gera a miniatura."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in FORMATS:
                    raise InvalidImage(image.format)
                mime, ext = FORMATS[image.format]
                width, height = image.size
                image.load()
                thumb = ImageOps.exif_transpose(image)
                thumb.thumbnail(THUMB_SIZE)
                if thumb.mode != "RGB":
                    thumb = thumb.convert("RGB")
                buffer = io.BytesIO()
                thumb.save(buffer, "JPEG", quality=82)
    except InvalidImage:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise InvalidImage(str(exc)) from exc
    return ProcessedImage(mime, ext, width, height, buffer.getvalue())


def media_path(media_dir: Path, stored_name: str) -> Path:
    return media_dir / stored_name


def thumb_path(media_dir: Path, stored_name: str) -> Path:
    return media_dir / "thumbs" / (Path(stored_name).stem + ".jpg")


def save_files(media_dir: Path, stored_name: str, data: bytes, thumbnail: bytes) -> None:
    (media_dir / "thumbs").mkdir(parents=True, exist_ok=True)
    media_path(media_dir, stored_name).write_bytes(data)
    thumb_path(media_dir, stored_name).write_bytes(thumbnail)


def delete_files(media_dir: Path, stored_name: str) -> None:
    for path in (media_path(media_dir, stored_name), thumb_path(media_dir, stored_name)):
        path.unlink(missing_ok=True)
