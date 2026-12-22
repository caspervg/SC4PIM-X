"""SC4 lighting profiles from assets/lighting/*/profile.toml and the sampling of their maps."""
from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .paths import asset_path


def _clamp(value, low, high):
    return min(high, max(low, value))


@dataclass(frozen=True)
class LightingProfile:
    """Colours are 0..1 floats; map and environment pixels are row-major 0..255 RGB tuples."""

    profile_id: str
    display_name: str
    directory: Path
    night_begin_hour: int
    night_end_hour: int
    day_color: tuple[float, float, float]
    night_color: tuple[float, float, float]
    night_threshold: float
    terrain_shadow_amount: float
    model_shadow_amount: float
    flora_shadow_amount: float
    shadow_color: tuple[float, float, float]
    shadow_strength: float
    use_environment_map: bool
    map_width: int
    map_height: int
    map_pixels: tuple[tuple[int, int, int], ...]
    environment_width: int
    environment_height: int
    environment_pixels: tuple[tuple[int, int, int], ...]

    def sample_global_light(self, minutes: int, month: int) -> tuple[float, float, float]:
        """X is time of day (interpolated), Y the nearest month row."""
        width, height = self.map_width, self.map_height
        if not self.map_pixels or width <= 0 or height <= 0:
            return self.night_color if self.is_clock_night(minutes) else self.day_color
        x = width * ((int(minutes) % 1440) / 1440.0)
        left = _clamp(math.floor(x), 0, width - 1)
        right = min(width - 1, left + 1)
        amount = _clamp(x - left, 0.0, 1.0)
        row = height * ((_clamp(int(month) - 1, 0, 11) + 0.5) / 12.0)
        start = _clamp(math.floor(row + 0.5), 0, height - 1) * width
        return tuple(((1.0 - amount) * a + amount * b) / 255.0
                     for a, b in zip(self.map_pixels[start + left], self.map_pixels[start + right]))

    def is_clock_night(self, minutes: int) -> bool:
        hour = int(minutes) // 60 % 24
        return (hour - self.night_begin_hour) % 24 < (self.night_end_hour - self.night_begin_hour) % 24

    def is_graphical_night(self, minutes: int, month: int) -> bool:
        return self.sample_global_light(minutes, month)[0] <= self.night_threshold

    def sample_environment_color(
        self, normal: tuple[float, float, float] = (0.0, 1.0, 0.0),
    ) -> tuple[float, float, float] | None:
        """Looked up by the normal's X/Z; None when the profile has no environment map."""
        width, height = self.environment_width, self.environment_height
        if not (self.use_environment_map and self.environment_pixels and width > 0 and height > 0):
            return None
        x, y = (_clamp(int(size * ((_clamp(float(normal[axis]), -1.0, 1.0) + 1.0) * 0.5)), 0, size - 1)
                for axis, size in ((0, width), (2, height)))
        return tuple(channel / 255.0 for channel in self.environment_pixels[y * width + x])


def _float3(value, default):
    try:
        if len(value) == 3:
            return tuple(float(component) for component in value)
    except (TypeError, ValueError):
        pass
    return default


def _load_map(path):
    from PIL import Image

    with Image.open(path) as source:
        raw = source.convert("RGB").tobytes()
        return source.width, source.height, tuple(zip(raw[::3], raw[1::3], raw[2::3]))


def _load_profile(path):
    with open(path, "rb") as handle:
        data = tomllib.load(handle)
    clock, light, terrain, shadow = (data.get(name, {}) for name in
                                     ("clock", "global_light", "terrain_shading", "shadow"))
    directory = path.parent
    width, height, pixels = _load_map(directory / str(data.get("global_light_map", "")))
    use_environment = bool(light.get("use_environment_map", False))
    environment = 0, 0, ()
    if use_environment:
        shape, environment = (_load_map(directory / str(data.get(key, "")))
                              for key in ("environment_shape_map", "environment_color_map"))
        if shape[:2] != environment[:2]:
            raise ValueError(f"Environment-map dimensions differ in {directory}: "
                             f"0917660C is {shape[0]}x{shape[1]}, 0917660D is {environment[0]}x{environment[1]}")
    return LightingProfile(
        str(data.get("id", directory.name)),
        str(data.get("display_name", directory.name)),
        directory,
        int(clock.get("night_begin_hour", 20)) % 24,
        int(clock.get("night_end_hour", 1)) % 24,
        _float3(light.get("day_color"), (1.0, 1.0, 1.0)),
        _float3(light.get("night_color"), (0.5, 0.5, 0.5)),
        float(light.get("night_threshold", 0.8)),
        float(terrain.get("terrain_amount", 0.8)),
        float(terrain.get("model_amount", 0.4)),
        float(terrain.get("flora_amount", 0.9)),
        _float3(shadow.get("color"), (0.08, 0.06, 0.23)),
        float(shadow.get("strength", 0.4)),
        use_environment,
        width, height, pixels,
        *environment,
    )


@lru_cache(maxsize=1)
def lighting_profiles() -> tuple[LightingProfile, ...]:
    profiles = tuple(map(_load_profile, sorted(asset_path("lighting").glob("*/profile.toml"))))
    if not profiles:
        raise FileNotFoundError("No bundled lighting profiles were found")
    return profiles


def lighting_profile(profile_id: str, fallback: str = "maxis") -> LightingProfile:
    profiles = lighting_profiles()
    by_id = {profile.profile_id: profile for profile in profiles}
    return by_id.get(str(profile_id), by_id.get(fallback, profiles[0]))
