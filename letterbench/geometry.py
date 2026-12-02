"""Paper-to-camera transforms with explicit native pixels and duplicate accounting."""

from dataclasses import dataclass
from math import isfinite

import numpy as np

from .values import InputError, point, rounded, sequence, value_range


MIN_DOCUMENT_AREA = 0.015
MAX_REGISTRATION_CONDITION = 300_000


def projected(matrix, coords):
    coords = np.asarray(coords, dtype=np.float64)
    homogeneous = np.concatenate((coords, np.ones((*coords.shape[:-1], 1))), axis=-1)
    raw = homogeneous @ matrix.T
    with np.errstate(divide="ignore", invalid="ignore"):
        return raw[..., :2] / raw[..., 2:]


def signed_area(vertices):
    x = vertices[:, 0]
    y = vertices[:, 1]
    return .5 * float(x @ np.roll(y, -1) - y @ np.roll(x, -1))


def cross_products(quad):
    edges = np.roll(quad, -1, axis=0) - quad
    after = np.roll(edges, -1, axis=0)
    return edges[:, 0] * after[:, 1] - edges[:, 1] * after[:, 0]


def normalization(points):
    origin = np.mean(points, axis=0)
    distance = np.linalg.norm(points - origin, axis=1).mean()
    if distance <= 0:
        raise InputError("The paper registration contains duplicate or coincident anchors.")
    scale = np.sqrt(2) / distance
    matrix = np.array([[scale, 0., -origin[0] * scale],
                       [0., scale, -origin[1] * scale],
                       [0., 0., 1.]])
    return matrix, projected(matrix, points)


def correspondences(source, destination):
    source_t, s = normalization(source)
    target_t, t = normalization(destination)
    values = []
    for (x, y), (u, v) in zip(s, t, strict=True):
        values.extend([
            [x, y, 1., 0., 0., 0., -u*x, -u*y, -u],
            [0., 0., 0., x, y, 1., -v*x, -v*y, -v],
        ])
    _, singular, vectors = np.linalg.svd(np.asarray(values), full_matrices=True)
    if singular[-1] <= 1e-10 or singular[0] / singular[-1] > MAX_REGISTRATION_CONDITION:
        raise InputError("Paper registration has too little geometric separation.")
    normalized_matrix = vectors[-1].reshape(3, 3)
    matrix = np.linalg.inv(target_t) @ normalized_matrix @ source_t
    if abs(matrix[2, 2]) <= 1e-10 or not np.all(np.isfinite(matrix)):
        raise InputError("This paper registration crosses a projection singularity.")
    return matrix / matrix[2, 2]


def card_corners(form):
    return np.array([[0., 0.], [float(form.width - 1), 0.],
                     [float(form.width - 1), float(form.height - 1)],
                     [0., float(form.height - 1)]], dtype=np.float64)


def registered_point(value, size, label):
    width, height = size
    x, y = point(value, label)
    x = value_range(x, f"{label} x", 0, width - 1)
    y = value_range(y, f"{label} y", 0, height - 1)
    return x, y


@dataclass(frozen=True)
class Registration:
    corners: np.ndarray
    matrix: np.ndarray
    inverse: np.ndarray
    source_width: int
    source_height: int
    area_fraction: float

    @classmethod
    def read(cls, raw, form, plane):
        width, height = plane.width, plane.height
        size = (width, height)
        corners = np.asarray([
            registered_point(p, size, f"Paper corner {i}")
            for i, p in enumerate(sequence(raw, "Paper corner list", 4, 4), 1)
        ])
        actual_area = signed_area(corners)
        area_fraction = actual_area / (width * height)
        if np.any(cross_products(corners) <= 0) or area_fraction < MIN_DOCUMENT_AREA:
            raise InputError("Tap the four paper corners clockwise, starting at its printed upper left. The corners need a wider span.")
        side_lengths = np.linalg.norm(np.roll(corners, -1, axis=0) - corners, axis=1)
        if np.min(side_lengths) < 35:
            raise InputError("Each observed side of the paper needs at least 35 native pixels.")
        model = card_corners(form)
        matrix = correspondences(model, corners)
        check = projected(matrix, model)
        if np.linalg.norm(check - corners, axis=1).max() > .001:
            raise InputError("The supplied corners cannot be located consistently in paper coordinates.")
        denominator = model @ matrix[2, :2] + matrix[2, 2]
        if np.any(denominator <= 0):
            raise InputError("The paper transform bends through infinity.")
        return cls(corners, matrix, np.linalg.inv(matrix), width, height, area_fraction)

    def paper_to_source(self, xy):
        return projected(self.matrix, xy)

    def source_to_paper(self, xy):
        return projected(self.inverse, xy)

    def summary(self, form):
        return {"corners": self.corners.tolist(), "paper_area_fraction": rounded(self.area_fraction, 6),
                "paper_width": form.width, "paper_height": form.height,
                "minimum_side": rounded(np.linalg.norm(np.roll(self.corners, -1, axis=0) - self.corners, axis=1).min(), 4)}

    def polygon(self, box):
        return self.paper_to_source(box.corners).round(3).tolist()

    def check(self, paper_xy, original_xy, plane, form):
        paper_x, paper_y = registered_point(paper_xy, form.bounds, "Independent printed witness")
        x, y = registered_point(original_xy, (plane.width, plane.height), "Measured witness")
        target = self.paper_to_source([paper_x, paper_y])
        observed = plane.point([int(np.floor(x + .5)), int(np.floor(y + .5))])
        delta = np.asarray([x, y]) - target
        return {"paper": [paper_x, paper_y], "predicted_original": target.round(5).tolist(),
                "measured_original": [x, y], "observed": observed,
                "error_pixels": rounded(np.linalg.norm(delta), 5) if observed["supported"] else None}

    def native_cells(self, box, plane):
        choices = self.candidate_cells(box)
        sy, sx = np.divmod(choices, self.source_width)
        inside_image = (choices >= 0) & (sy < self.source_height) & (sx >= 0)
        candidate = choices[inside_image]
        observed = candidate[plane.support.reshape(-1)[candidate]]
        return CellSample(self.source_width, self.source_height, candidate, observed)

    def candidate_cells(self, box):
        polygon = np.asarray(self.polygon(box))
        minimum = np.clip(np.floor(polygon.min(axis=0) - 1).astype(int), 0,
                          [self.source_width - 1, self.source_height - 1])
        maximum = np.clip(np.ceil(polygon.max(axis=0) + 1).astype(int), 0,
                          [self.source_width - 1, self.source_height - 1])
        nx = int(maximum[0] - minimum[0] + 1)
        ny = int(maximum[1] - minimum[1] + 1)
        if nx * ny > 810_000:
            raise InputError("An option projects to a window too large for native sampling.")
        y, x = np.mgrid[minimum[1]:maximum[1] + 1, minimum[0]:maximum[0] + 1]
        fitted = self.source_to_paper(np.stack([x, y], axis=-1))
        px, py = fitted[..., 0], fitted[..., 1]
        inside = (px >= box.left - .00001) & (px < box.right - .00001)
        inside &= (py >= box.top - .00001) & (py < box.bottom - .00001)
        return (y * self.source_width + x)[inside].astype(np.int32)


@dataclass(frozen=True)
class CellSample:
    width: int
    height: int
    candidate: np.ndarray
    observed: np.ndarray

    @property
    def count(self):
        return len(self.observed)

    @property
    def nominal_count(self):
        return len(self.candidate)

    @property
    def coverage(self):
        return self.count / self.nominal_count if self.nominal_count else 0.

    def native_points(self, indices=None):
        linear = self.observed if indices is None else np.asarray(indices)
        y, x = np.divmod(linear, self.width)
        return np.column_stack([x, y])

    def photometry(self, plane, gray):
        flat_rgb = plane.rgb.reshape(-1, 3)
        return flat_rgb[self.observed], gray.reshape(-1)[self.observed]

    def evidence_points(self, maximum=12):
        if self.count == 0:
            return []
        picks = np.linspace(0, self.count - 1, min(maximum, self.count), dtype=int)
        return self.native_points(self.observed[picks]).tolist()


def projected_preview(registration, plane, form, maximum_side=850):
    scale = min(1., maximum_side / max(form.bounds))
    width = int(form.width * scale)
    height = int(form.height * scale)
    y, x = np.mgrid[:height, :width]
    source = registration.paper_to_source(np.stack([x / scale, y / scale], axis=-1))
    sx = np.floor(source[..., 0] + .5).astype(int)
    sy = np.floor(source[..., 1] + .5).astype(int)
    inside = (sx >= 0) & (sy >= 0) & (sx < registration.source_width) & (sy < registration.source_height)
    sx = np.clip(sx, 0, registration.source_width - 1)
    sy = np.clip(sy, 0, registration.source_height - 1)
    measured = inside & plane.support[sy, sx]
    array = np.empty((height, width, 4), np.uint8)
    array[..., :3] = plane.rgb[sy, sx]
    array[..., 3] = measured.astype(np.uint8) * 255
    array[~measured, :3] = 0
    return array
