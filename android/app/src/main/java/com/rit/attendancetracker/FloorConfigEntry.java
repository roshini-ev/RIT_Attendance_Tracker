package com.rit.attendancetracker;

/**
 * Represents a single block-specific floor altitude configuration entry.
 */
public final class FloorConfigEntry {
    public final String blockName;
    public final String floorNumber;
    public final double minAltitude;
    public final double maxAltitude;
    public final boolean maxInclusive;

    public FloorConfigEntry(
            String blockName,
            String floorNumber,
            double minAltitude,
            double maxAltitude,
            boolean maxInclusive) {
        this.blockName = blockName == null ? "" : blockName.trim();
        this.floorNumber = floorNumber == null ? "" : floorNumber.trim();
        this.minAltitude = minAltitude;
        this.maxAltitude = maxAltitude;
        this.maxInclusive = maxInclusive;
    }

    public boolean matches(double altitudeMeters) {
        if (Double.isNaN(altitudeMeters) || Double.isInfinite(altitudeMeters)) {
            return false;
        }
        if (altitudeMeters < minAltitude) {
            return false;
        }
        return maxInclusive ? (altitudeMeters <= maxAltitude) : (altitudeMeters < maxAltitude);
    }
}
