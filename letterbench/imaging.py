"""Original paper scan intake, evidence masks and faithful point/region diagnostics."""

from dataclasses import dataclass
from io import BytesIO
import warnings

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .template import digest
from .values import InputError, integer, rounded, sequence


MAX_FILE = 14 * 1024 * 1024
MIN_EDGE = 100
MAX_EDGE = 4800
MAX_PIXELS = 9_000_000
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "TIFF": "image/tiff", "WEBP": "image/webp"}
LUMA = np.asarray([.2126, .7152, .0722], dtype=np.float32)


def raster_size(size, label):
    width, height = size
    if min(size) < MIN_EDGE:
        raise InputError(f"{label} must be at least {MIN_EDGE} pixels across each side.")
    if max(size) > MAX_EDGE or width * height > MAX_PIXELS:
        raise InputError(f"{label} exceeds the {MAX_EDGE}-pixel edge or 9 megapixel limit.")
    return width, height


def checked_file(raw, label, maximum=MAX_FILE):
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= maximum:
        raise InputError(f"Choose a nonempty {label.lower()} no larger than {maximum // (1024 * 1024)} MiB.")
    return raw


def png(array):
    stream = BytesIO()
    Image.fromarray(array).save(stream, format="PNG", compress_level=4)
    return stream.getvalue()


@dataclass(frozen=True)
class Plane:
    rgb: np.ndarray
    support: np.ndarray

    @property
    def shape(self):
        return self.support.shape

    @property
    def width(self):
        return self.shape[1]

    @property
    def height(self):
        return self.shape[0]

    @property
    def gray(self):
        return self.rgb.astype(np.float32) @ LUMA

    @property
    def support_area(self):
        return int(np.count_nonzero(self.support))

    def point(self, raw):
        x, y = sequence(raw, "Original point", 2, 2)
        x = integer(x, "Original x", 0, self.width - 1)
        y = integer(y, "Original y", 0, self.height - 1)
        supported = bool(self.support[y, x])
        return {"x": x, "y": y, "supported": supported,
                "rgb": self.rgb[y, x, :].tolist() if supported else None,
                "gray": rounded(self.rgb[y, x] @ LUMA, 3) if supported else None}


@dataclass(frozen=True)
class Scan:
    source: bytes
    native: bytes
    coverage: bytes
    input_mask: bytes | None
    shape_before: tuple
    orientation: int
    media_type: str
    plane: Plane

    def metadata(self):
        return {
            "width": self.plane.width, "height": self.plane.height,
            "source_width": self.shape_before[0], "source_height": self.shape_before[1],
            "orientation": self.orientation, "mime": self.media_type,
            "support_count": self.plane.support_area, "pixel_count": self.plane.support.size,
            "source_sha256": digest(self.source),
            "native_sha256": digest(self.native),
            "coverage_sha256": digest(self.coverage),
            "input_mask_sha256": digest(self.input_mask) if self.input_mask is not None else None,
        }


def read_original(raw):
    checked_file(raw, "Paper scan")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as opened:
                if opened.format not in FORMATS or getattr(opened, "n_frames", 1) != 1:
                    raise InputError("Use a single-page PNG, JPEG, TIFF or WebP scan.")
                if opened.mode.startswith("I;16") or opened.mode in {"I", "F", "CMYK"}:
                    raise InputError("Use an 8-bit RGB or grayscale scan, or convert it first.")
                before = raster_size(opened.size, "Paper scan")
                orientation = opened.getexif().get(274, 1)
                if not isinstance(orientation, int) or not 1 <= orientation <= 8:
                    orientation = 1
                native = ImageOps.exif_transpose(opened).convert("RGBA")
                raster_size(native.size, "Oriented paper scan")
                array = np.array(native, np.uint8)
                return array, FORMATS[opened.format], before, orientation
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise InputError("The paper scan could not be read.") from exc


def read_mask(raw, size):
    checked_file(raw, "Support PNG")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as opened:
                if opened.format != "PNG" or opened.mode not in ("1", "L") or getattr(opened, "n_frames", 1) != 1:
                    raise InputError("Support must be a single black-and-white grayscale PNG.")
                if opened.size != size:
                    raise InputError("The support PNG must match the oriented native scan dimensions.")
                array = np.array(opened.convert("L"), np.uint8)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise InputError("The support image could not be read.") from exc
    if np.any((array != 0) & (array != 255)):
        raise InputError("Support PNG permits only 0 for unobserved and 255 for observed.")
    return array == 255


def read_scan(source, input_mask=None):
    rgba, mime, shape_before, orientation = read_original(source)
    rgb = rgba[..., :3].copy()
    support = rgba[..., 3] == 255
    if input_mask is not None:
        support &= read_mask(input_mask, (rgb.shape[1], rgb.shape[0]))
    plane = Plane(rgb, support)
    return Scan(source, png(rgb), png(support.astype(np.uint8) * 255), input_mask, shape_before, orientation, mime, plane)


def restore_plane(native, coverage):
    try:
        with Image.open(BytesIO(native)) as image:
            raster_size(image.size, "Stored paper scan")
            rgb = np.array(image.convert("RGB"), np.uint8)
        support = read_mask(coverage, (rgb.shape[1], rgb.shape[0]))
    except (OSError, UnidentifiedImageError) as exc:
        raise InputError("A stored image is no longer readable.") from exc
    return Plane(rgb, support)


def frame_preview(plane, observation=False):
    if not observation:
        return png(plane.rgb)
    rgb = plane.rgb.copy()
    y, x = np.indices(plane.shape, sparse=True)
    stripe = (x + y) % 12 < 3
    rgb[~plane.support & stripe] = (90, 58, 142)
    rgb[~plane.support & ~stripe] = (230, 220, 241)
    return png(rgb)


def read_native_region(plane, raw):
    left, top, right, bottom = sequence(raw, "Native bounds", 4, 4)
    x0 = integer(left, "Left", 0, plane.width - 1)
    y0 = integer(top, "Top", 0, plane.height - 1)
    x1 = integer(right, "Right excluding", x0 + 1, plane.width)
    y1 = integer(bottom, "Bottom excluding", y0 + 1, plane.height)
    if (x1 - x0) * (y1 - y0) > 120_000:
        raise InputError("Choose a native diagnostic area of no more than 120,000 pixels.")
    return x0, y0, x1, y1


def patch_diagnostic(plane, raw):
    x0, y0, x1, y1 = read_native_region(plane, raw)
    pixels = plane.rgb[y0:y1, x0:x1]
    support = plane.support[y0:y1, x0:x1]
    measured = pixels[support]
    summary = {"bounds": [x0, y0, x1, y1], "observed": int(support.sum()), "nominal": int(support.size)}
    if not len(measured):
        return summary | {"quantiles": None, "histograms": None, "clipping": None}
    rgb_histograms = [np.bincount(measured[:, i] // 8, minlength=32).tolist() for i in range(3)]
    gray = measured @ LUMA
    percentiles = np.percentile(gray, [5, 25, 50, 75, 95])
    clipping = {"black": int(np.count_nonzero(np.all(measured == 0, axis=1))),
                "any_white_channel": int(np.count_nonzero(np.any(measured == 255, axis=1)))}
    return summary | {"quantiles": percentiles.round(3).tolist(), "histograms": rgb_histograms, "clipping": clipping}


def crop_with_support(plane, raw):
    x0, y0, x1, y1 = read_native_region(plane, raw)
    area = plane.rgb[y0:y1, x0:x1]
    alpha = 255 * plane.support[y0:y1, x0:x1, None].astype(np.uint8)
    return png(np.concatenate((area, alpha), axis=-1))


def sample_patch_rgb(plane, xy, radius):
    x, y = xy
    x0, y0 = max(0, x - radius), max(0, y - radius)
    x1, y1 = min(plane.width, x + radius + 1), min(plane.height, y + radius + 1)
    return patch_diagnostic(plane, [x0, y0, x1, y1])
