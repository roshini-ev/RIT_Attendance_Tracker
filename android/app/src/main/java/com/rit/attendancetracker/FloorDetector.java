package com.rit.attendancetracker;

import java.util.List;

/**
 * Pure Java floor identification logic using block-specific altitude ranges.
 * Does not hardcode altitude ranges; ranges are supplied from central backend config.
 */
public final class FloorDetector {

    public static final String UNKNOWN_FLOOR = "Unknown";

    private FloorDetector() {
    }

    /**
     * Identify the floor number for a given building block and WGS84 satellite GPS altitude.
     *
     * @param blockName       Detected building block name
     * @param altitudeMeters  Fresh satellite GPS altitude in meters (WGS84 ellipsoid)
     * @param entries         Block-specific floor altitude configuration entries
     * @return Configured floor number (e.g. "1", "2") or "Unknown"
     */
    public static String detectFloor(
            String blockName,
            Double altitudeMeters,
            List<FloorConfigEntry> entries) {
        if (blockName == null) {
            return UNKNOWN_FLOOR;
        }
        String cleanBlock = blockName.trim();
        if (cleanBlock.isEmpty() || "Outside".equalsIgnoreCase(cleanBlock)) {
            return UNKNOWN_FLOOR;
        }
        if (altitudeMeters == null || altitudeMeters.isNaN() || altitudeMeters.isInfinite()) {
            return UNKNOWN_FLOOR;
        }
        if (entries == null || entries.isEmpty()) {
            return UNKNOWN_FLOOR;
        }

        double alt = altitudeMeters;
        for (FloorConfigEntry entry : entries) {
            if (entry == null || entry.floorNumber.isEmpty()) {
                continue;
            }
            if (!entry.blockName.isEmpty() && !entry.blockName.equalsIgnoreCase(cleanBlock)) {
                continue;
            }
            if (entry.matches(alt)) {
                return entry.floorNumber;
            }
        }

        return UNKNOWN_FLOOR;
    }
}
