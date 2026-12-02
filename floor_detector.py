"""
Block-wise Satellite GPS Altitude Floor Detection Module.

Loads block-specific floor altitude ranges from floor_config.json.
Uses WGS84 ellipsoid altitude (in meters) from Android Location.getAltitude().
Never invents or guesses unconfigured floors; returns 'Unknown' when
the block is unconfigured, outside campus, or altitude is out of range.
"""

import json
import os
from typing import Any, Dict, List, Optional

FLOOR_CONFIG_FILE = os.path.join(os.path.dirname(__file__), "floor_config.json")
UNKNOWN_FLOOR = "Unknown"


def load_floor_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Load the central block-wise floor altitude configuration."""
    path = config_path or FLOOR_CONFIG_FILE
    if not os.path.exists(path):
        return {"altitude_reference": "WGS84_ELLIPSOID", "unit": "meters", "blocks": {}}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def get_block_floor_ranges(block_name: str, config_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return configured floor altitude ranges for a specific block."""
    if not block_name or str(block_name).strip().lower() == "outside":
        return []
    cfg = load_floor_config(config_path)
    blocks = cfg.get("blocks", {})
    clean_block = str(block_name).strip()
    if clean_block in blocks:
        return blocks[clean_block]
    # Case-insensitive fallback match on exact block identifier
    for key, ranges in blocks.items():
        if key.strip().lower() == clean_block.lower():
            return ranges
    return []


def detect_floor(
    block_name: Optional[str],
    altitude_meters: Optional[float],
    config_path: Optional[str] = None,
) -> str:
    """
    Determine floor number for a given block and satellite GPS altitude (meters).

    Comparison rules:
    - If max_inclusive is True:  min_altitude <= altitude <= max_altitude
    - If max_inclusive is False: min_altitude <= altitude <  max_altitude

    Returns the configured floor_number (e.g. '1', '2', 'Ground') or 'Unknown'.
    """
    if not block_name or str(block_name).strip().lower() == "outside":
        return UNKNOWN_FLOOR
    if altitude_meters is None:
        return UNKNOWN_FLOOR

    try:
        alt = float(altitude_meters)
    except (ValueError, TypeError):
        return UNKNOWN_FLOOR

    # Guard against NaN / Infinity
    if alt != alt or alt in (float("inf"), float("-inf")):
        return UNKNOWN_FLOOR

    ranges = get_block_floor_ranges(block_name, config_path=config_path)
    if not ranges:
        return UNKNOWN_FLOOR

    for entry in ranges:
        try:
            min_alt = float(entry["min_altitude"])
            max_alt = float(entry["max_altitude"])
            max_inclusive = bool(entry.get("max_inclusive", False))
            floor_num = str(entry["floor_number"]).strip()
        except (KeyError, ValueError, TypeError):
            continue

        if max_inclusive:
            matched = min_alt <= alt <= max_alt
        else:
            matched = min_alt <= alt < max_alt

        if matched and floor_num:
            return floor_num

    return UNKNOWN_FLOOR
