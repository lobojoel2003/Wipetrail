"""Self-contained maps of the towns where devices ended up.

No tile server and no third-party requests: outlines come from bundled
TopoJSON (Natural Earth countries and US Census states, both public domain,
packaged by the world-atlas and us-atlas projects). One map "scene" is
rendered to SVG for the web and drawn straight onto the PDF canvas for
certificates and reports.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from html import escape
from pathlib import Path

DATA_DIR = Path(__file__).with_name("data")
WORLD_FILE = DATA_DIR / "countries-50m.json"
US_STATES_FILE = DATA_DIR / "us-states-10m.json"

Ring = list[tuple[float, float]]

# Palette shared by the SVG and PDF renderers.
COLORS = {
    "water": "#dcebf0",
    "land": "#fbfcfa",
    "land_stroke": "#9fb4bb",
    "state_stroke": "#b9c9ce",
    "point": "#0f766e",
    "point_stroke": "#ffffff",
    "halo": "#0f766e",
    "label": "#0b2e33",
}


@dataclass(frozen=True)
class Feature:
    name: str
    rings: tuple[Ring, ...]
    bbox: tuple[float, float, float, float]  # min lon, min lat, max lon, max lat


@dataclass(frozen=True)
class MapPoint:
    label: str
    latitude: float
    longitude: float
    count: int = 1


def _decode_arcs(topology: dict) -> list[Ring]:
    transform = topology.get("transform")
    arcs = []
    for arc in topology["arcs"]:
        points = []
        if transform:
            (sx, sy), (tx, ty) = transform["scale"], transform["translate"]
            x = y = 0
            for dx, dy in arc:
                x += dx
                y += dy
                points.append((x * sx + tx, y * sy + ty))
        else:
            points = [(px, py) for px, py in arc]
        arcs.append(points)
    return arcs


def _ring(arcs: list[Ring], indexes: list[int]) -> Ring:
    ring: Ring = []
    for i in indexes:
        arc = arcs[i] if i >= 0 else list(reversed(arcs[~i]))
        ring.extend(arc[1:] if ring else arc)
    return ring


def _geometry_rings(arcs: list[Ring], geometry: dict) -> list[Ring]:
    kind = geometry.get("type")
    if kind == "Polygon":
        return [_ring(arcs, r) for r in geometry["arcs"]]
    if kind == "MultiPolygon":
        return [_ring(arcs, r) for polygon in geometry["arcs"] for r in polygon]
    if kind == "GeometryCollection":
        return [r for g in geometry.get("geometries", []) for r in _geometry_rings(arcs, g)]
    return []


def decode_topojson(topology: dict, object_name: str) -> list[Feature]:
    arcs = _decode_arcs(topology)
    obj = topology["objects"][object_name]
    geometries = obj.get("geometries", [obj])
    features = []
    for geometry in geometries:
        rings = [r for r in _geometry_rings(arcs, geometry) if len(r) >= 3]
        if not rings:
            continue
        lons = [p[0] for r in rings for p in r]
        lats = [p[1] for r in rings for p in r]
        name = (geometry.get("properties") or {}).get("name", "")
        features.append(Feature(name, tuple(rings), (min(lons), min(lats), max(lons), max(lats))))
    return features


@lru_cache(maxsize=4)
def load_layer(path: str, object_name: str) -> tuple[Feature, ...]:
    with open(path, encoding="utf-8") as fh:
        return tuple(decode_topojson(json.load(fh), object_name))


def world_countries() -> tuple[Feature, ...]:
    return load_layer(str(WORLD_FILE), "countries")


def us_states() -> tuple[Feature, ...]:
    return load_layer(str(US_STATES_FILE), "states")


# --- Projection and scene ------------------------------------------------------------

# Contiguous United States: the default view when no towns are known yet.
DEFAULT_VIEW = (-125.0, 24.0, -66.5, 49.5)
US_EXTENT = (-179.5, 18.0, -66.0, 72.0)


@dataclass
class Projection:
    """Equirectangular projection centred on the view, corrected for latitude.
    Good for the regional extents these maps cover."""

    view: tuple[float, float, float, float]
    width: float
    height: float
    padding: float = 0.0
    kx: float = field(init=False)
    scale: float = field(init=False)
    ox: float = field(init=False)
    oy: float = field(init=False)

    def __post_init__(self):
        min_lon, min_lat, max_lon, max_lat = self.view
        mid = math.radians((min_lat + max_lat) / 2)
        self.kx = max(math.cos(mid), 0.2)
        span_x = max((max_lon - min_lon) * self.kx, 1e-6)
        span_y = max(max_lat - min_lat, 1e-6)
        inner_w = self.width - 2 * self.padding
        inner_h = self.height - 2 * self.padding
        self.scale = min(inner_w / span_x, inner_h / span_y)
        self.ox = self.padding + (inner_w - span_x * self.scale) / 2 - min_lon * self.kx * self.scale
        self.oy = self.padding + (inner_h - span_y * self.scale) / 2 + max_lat * self.scale

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        """Screen coordinates, y pointing down."""
        return self.ox + lon * self.kx * self.scale, self.oy - lat * self.scale


def fit_view(points: list[MapPoint], aspect: float) -> tuple[float, float, float, float]:
    """A lon/lat box around the points with a margin, matching the aspect ratio."""
    if not points:
        return DEFAULT_VIEW
    lons = [p.longitude for p in points]
    lats = [p.latitude for p in points]
    min_lon, max_lon, min_lat, max_lat = min(lons), max(lons), min(lats), max(lats)
    mid_lat = (min_lat + max_lat) / 2
    kx = max(math.cos(math.radians(mid_lat)), 0.2)
    # Never zoom closer than ~1.6 degrees of latitude: towns need context.
    span_y = max(max_lat - min_lat, 1.6) * 1.35
    span_x = max((max_lon - min_lon) * kx, span_y * 0.6) * 1.35
    if span_x / span_y < aspect:
        span_x = span_y * aspect
    else:
        span_y = span_x / aspect
    cx, cy = (min_lon + max_lon) / 2, mid_lat
    half_lon = span_x / kx / 2
    return (cx - half_lon, max(cy - span_y / 2, -85), cx + half_lon, min(cy + span_y / 2, 85))


def _intersects(a, b) -> bool:
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


@dataclass
class ScenePoint:
    x: float
    y: float
    r: float
    point: MapPoint


@dataclass
class SceneLabel:
    x: float
    y: float
    text: str
    anchor: str  # "start" or "end"


@dataclass
class Scene:
    width: float
    height: float
    land: list[list[tuple[float, float]]]
    borders: list[list[tuple[float, float]]]
    points: list[ScenePoint]
    labels: list[SceneLabel]


def _project_ring(project: Projection, ring: Ring, min_step: float) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    last = None
    for lon, lat in ring:
        xy = project(lon, lat)
        if last is None or abs(xy[0] - last[0]) + abs(xy[1] - last[1]) >= min_step:
            out.append(xy)
            last = xy
    return out


def build_scene(
    points: list[MapPoint],
    width: float,
    height: float,
    label_size: float = 11.0,
    min_radius: float = 3.2,
    extra_radius: float = 7.5,
) -> Scene:
    view = fit_view(points, width / height)
    project = Projection(view, width, height)
    margin = (view[2] - view[0]) * 0.1
    window = (view[0] - margin, view[1] - margin, view[2] + margin, view[3] + margin)

    land = []
    for feature in world_countries():
        if _intersects(feature.bbox, window):
            land.extend(r for r in (_project_ring(project, ring, 0.6) for ring in feature.rings) if len(r) >= 3)
    borders = []
    if _intersects(US_EXTENT, window):
        for feature in us_states():
            if _intersects(feature.bbox, window):
                borders.extend(r for r in (_project_ring(project, ring, 0.6) for ring in feature.rings) if len(r) >= 3)

    biggest = max((p.count for p in points), default=1)
    scene_points = []
    for p in sorted(points, key=lambda p: -p.count):
        x, y = project(p.longitude, p.latitude)
        r = min_radius + extra_radius * math.sqrt(p.count / biggest)
        scene_points.append(ScenePoint(x, y, r, p))

    labels: list[SceneLabel] = []
    occupied = [(sp.x - sp.r, sp.y - sp.r, sp.x + sp.r, sp.y + sp.r) for sp in scene_points]
    char_w = label_size * 0.56
    for sp in scene_points:
        text = f"{sp.point.label} ({sp.point.count})" if sp.point.count > 1 else sp.point.label
        w, h = len(text) * char_w, label_size * 1.1
        # Try right, left, then above and below the point.
        candidates = [
            ("start", sp.x + sp.r + 3, sp.y),
            ("end", sp.x - sp.r - 3, sp.y),
            ("start", sp.x - min(w / 4, sp.r), sp.y - sp.r - h / 2 - 1),
            ("start", sp.x - min(w / 4, sp.r), sp.y + sp.r + h / 2 + 1),
        ]
        for anchor, lx, ly in candidates:
            box = (lx, ly - h / 2, lx + w, ly + h / 2) if anchor == "start" else (lx - w, ly - h / 2, lx, ly + h / 2)
            inside = box[0] >= 2 and box[2] <= width - 2 and box[1] >= 2 and box[3] <= height - 2
            clear = all(not _intersects(box, other) for other in occupied)
            if inside and clear:
                labels.append(SceneLabel(lx, ly, text, anchor))
                occupied.append(box)
                break
    return Scene(width, height, land, borders, scene_points, labels)


# --- Renderers ---------------------------------------------------------------------------


def _path(rings: list[list[tuple[float, float]]]) -> str:
    return " ".join("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in ring) + "Z" for ring in rings)


def render_svg(points: list[MapPoint], width: int = 720, height: int = 440, title: str = "") -> str:
    scene = build_scene(points, width, height)
    c = COLORS
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
        f'class="wt-map" aria-label="{escape(title or "Map of towns")}">',
        f"<title>{escape(title or 'Map of towns')}</title>",
        f'<rect width="{width}" height="{height}" fill="{c["water"]}"/>',
        f'<path d="{_path(scene.land)}" fill="{c["land"]}" stroke="{c["land_stroke"]}" stroke-width="0.8" '
        'stroke-linejoin="round" fill-rule="evenodd"/>',
    ]
    if scene.borders:
        parts.append(
            f'<path d="{_path(scene.borders)}" fill="none" stroke="{c["state_stroke"]}" stroke-width="0.7" '
            'stroke-linejoin="round"/>'
        )
    for sp in scene.points:
        parts.append(
            f'<circle cx="{sp.x:.1f}" cy="{sp.y:.1f}" r="{sp.r + 4:.1f}" fill="{c["halo"]}" fill-opacity="0.14"/>'
            f'<circle cx="{sp.x:.1f}" cy="{sp.y:.1f}" r="{sp.r:.1f}" fill="{c["point"]}" '
            f'stroke="{c["point_stroke"]}" stroke-width="1.5">'
            f"<title>{escape(sp.point.label)}: {sp.point.count}</title></circle>"
        )
    for label in scene.labels:
        parts.append(
            f'<text x="{label.x:.1f}" y="{label.y:.1f}" dy="0.35em" text-anchor="{label.anchor}" '
            f'font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="11" font-weight="600" '
            f'fill="{c["label"]}" stroke="#ffffff" stroke-width="3" paint-order="stroke">{escape(label.text)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def draw_on_canvas(canvas, points: list[MapPoint], x: float, y: float, width: float, height: float) -> None:
    """Draw the map onto a ReportLab canvas with its lower-left corner at (x, y)."""
    from reportlab.lib.colors import HexColor

    scene = build_scene(points, width, height, label_size=7.5, min_radius=2.4, extra_radius=5.0)
    c = COLORS

    def to_pdf(px: float, py: float) -> tuple[float, float]:
        return x + px, y + height - py

    canvas.saveState()
    clip = canvas.beginPath()
    clip.roundRect(x, y, width, height, 6)
    canvas.clipPath(clip, stroke=0, fill=0)
    canvas.setFillColor(HexColor(c["water"]))
    canvas.rect(x, y, width, height, stroke=0, fill=1)

    def draw_rings(rings, fill: str | None, stroke: str, line_width: float) -> None:
        if not rings:
            return
        path = canvas.beginPath()
        for ring in rings:
            px, py = to_pdf(*ring[0])
            path.moveTo(px, py)
            for point in ring[1:]:
                path.lineTo(*to_pdf(*point))
            path.close()
        canvas.setStrokeColor(HexColor(stroke))
        canvas.setLineWidth(line_width)
        canvas.setLineJoin(1)
        if fill:
            canvas.setFillColor(HexColor(fill))
        canvas.drawPath(path, stroke=1, fill=1 if fill else 0, fillMode=0)

    draw_rings(scene.land, c["land"], c["land_stroke"], 0.5)
    draw_rings(scene.borders, None, c["state_stroke"], 0.45)

    for sp in scene.points:
        px, py = to_pdf(sp.x, sp.y)
        canvas.setFillColor(HexColor(c["halo"]), alpha=0.14)
        canvas.circle(px, py, sp.r + 2.5, stroke=0, fill=1)
        canvas.setFillColor(HexColor(c["point"]), alpha=1)
        canvas.setStrokeColor(HexColor(c["point_stroke"]))
        canvas.setLineWidth(1)
        canvas.circle(px, py, sp.r, stroke=1, fill=1)

    canvas.setFont("Helvetica-Bold", 7.5)
    for label in scene.labels:
        px, py = to_pdf(label.x, label.y)
        draw = canvas.drawString if label.anchor == "start" else canvas.drawRightString
        canvas.setFillColor(HexColor("#ffffff"))
        for dx, dy in ((-0.6, 0), (0.6, 0), (0, -0.6), (0, 0.6)):
            draw(px + dx, py - 2.6 + dy, label.text)
        canvas.setFillColor(HexColor(c["label"]))
        draw(px, py - 2.6, label.text)
    canvas.restoreState()

    canvas.saveState()
    canvas.setStrokeColor(HexColor(c["land_stroke"]))
    canvas.setLineWidth(0.8)
    canvas.roundRect(x, y, width, height, 6, stroke=1, fill=0)
    canvas.restoreState()
