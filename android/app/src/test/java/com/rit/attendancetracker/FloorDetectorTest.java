package com.rit.attendancetracker;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;
import java.util.List;

import static org.junit.Assert.assertEquals;

/**
 * JVM unit tests for block-wise satellite GPS altitude floor detection.
 */
public class FloorDetectorTest {

    private static List<FloorConfigEntry> blockAConfig() {
        return Arrays.asList(
                new FloorConfigEntry("A / Admin Block", "1", 46.0, 49.0, false),
                new FloorConfigEntry("A / Admin Block", "2", 49.0, 52.0, true)
        );
    }

    @Test
    public void firstFloor_matchesBetween46InclusiveAnd49Exclusive() {
        List<FloorConfigEntry> cfg = blockAConfig();
        assertEquals("1", FloorDetector.detectFloor("A / Admin Block", 46.0, cfg));
        assertEquals("1", FloorDetector.detectFloor("A / Admin Block", 47.0, cfg));
        assertEquals("1", FloorDetector.detectFloor("A / Admin Block", 48.5, cfg));
        assertEquals("1", FloorDetector.detectFloor("A / Admin Block", 48.999, cfg));
    }

    @Test
    public void secondFloor_matchesBetween49InclusiveAnd52Inclusive() {
        List<FloorConfigEntry> cfg = blockAConfig();
        assertEquals("2", FloorDetector.detectFloor("A / Admin Block", 49.0, cfg));
        assertEquals("2", FloorDetector.detectFloor("A / Admin Block", 50.0, cfg));
        assertEquals("2", FloorDetector.detectFloor("A / Admin Block", 52.0, cfg));
    }

    @Test
    public void outOfRangeAltitudes_returnUnknownWithoutGuessing() {
        List<FloorConfigEntry> cfg = blockAConfig();
        assertEquals("Unknown", FloorDetector.detectFloor("A / Admin Block", 45.999, cfg));
        assertEquals("Unknown", FloorDetector.detectFloor("A / Admin Block", 40.0, cfg));
        assertEquals("Unknown", FloorDetector.detectFloor("A / Admin Block", 52.001, cfg));
        assertEquals("Unknown", FloorDetector.detectFloor("A / Admin Block", 60.0, cfg));
    }

    @Test
    public void unconfiguredBlocksAndOutside_returnUnknown() {
        List<FloorConfigEntry> cfg = blockAConfig();
        assertEquals("Unknown", FloorDetector.detectFloor("B Block", 47.5, cfg));
        assertEquals("Unknown", FloorDetector.detectFloor("C-Block", 50.0, cfg));
        assertEquals("Unknown", FloorDetector.detectFloor("Outside", 47.5, cfg));
        assertEquals("Unknown", FloorDetector.detectFloor("B Block", 47.5, Collections.emptyList()));
    }

    @Test
    public void invalidOrMissingAltitude_returnsUnknown() {
        List<FloorConfigEntry> cfg = blockAConfig();
        assertEquals("Unknown", FloorDetector.detectFloor("A / Admin Block", null, cfg));
        assertEquals("Unknown", FloorDetector.detectFloor("A / Admin Block", Double.NaN, cfg));
        assertEquals("Unknown", FloorDetector.detectFloor("A / Admin Block", Double.POSITIVE_INFINITY, cfg));
    }
}
