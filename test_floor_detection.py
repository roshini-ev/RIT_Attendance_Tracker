"""
Automated Test Suite for Satellite GPS Altitude Floor Detection & Attendance Integration.
Covers Section 11 testing requirements (floor ranges, boundaries, unconfigured blocks,
Excel 6-column integration, duplicate push prevention, and spreadsheet sync failure handling).
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

import app
import floor_detector
from openpyxl import load_workbook


class TestFloorDetectionAndAttendance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.app.config["TESTING"] = True
        cls.client = app.app.test_client()

    def setUp(self):
        app.pushed_today.clear()
        app.attendance_records = [
            r for r in app.attendance_records
            if not str(r.get("staff_id", "")).startswith("STAFF09")
        ]
        try:
            pushes_file = os.path.join(tempfile.gettempdir(), "rit_data", "pushes.json")
            if os.path.exists(pushes_file):
                os.remove(pushes_file)
        except Exception:
            pass

    @classmethod
    def tearDownClass(cls):
        try:
            import openpyxl
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Staff Presence"
            ws.append(["Staff ID", "Phone Number", "Date", "Time", "Block", "Floor Number"])
            ws.append(["STAFF030", "Unavailable", "2026-09-22", "23:15:39", "A / Admin Block", "Unknown"])
            wb.save("staff_presence.xlsx")
            wb.save("staff_presence_latest.xlsx")
        except Exception:
            pass

    # --- Floor Detection Range Tests ---

    def test_first_floor_range(self):
        for alt in (46.0, 47.0, 48.5, 48.999):
            self.assertEqual(floor_detector.detect_floor("A / Admin Block", alt), "1")

    def test_second_floor_range_and_exact_boundaries(self):
        for alt in (49.0, 50.0, 51.2, 52.0):
            self.assertEqual(floor_detector.detect_floor("A / Admin Block", alt), "2")

    def test_below_46_returns_unknown(self):
        for alt in (45.999, 45.0, 40.0, 0.0, -5.0):
            self.assertEqual(floor_detector.detect_floor("A / Admin Block", alt), "Unknown")

    def test_above_52_returns_unknown(self):
        for alt in (52.001, 53.0, 65.0):
            self.assertEqual(floor_detector.detect_floor("A / Admin Block", alt), "Unknown")

    def test_unconfigured_blocks_and_outside_return_unknown(self):
        for block in ("B Block", "C-Block", "Green Building", "Outside", "", None):
            self.assertEqual(floor_detector.detect_floor(block, 47.5), "Unknown")
            self.assertEqual(floor_detector.detect_floor(block, 50.0), "Unknown")

    def test_missing_or_invalid_altitude_returns_unknown(self):
        self.assertEqual(floor_detector.detect_floor("A / Admin Block", None), "Unknown")
        self.assertEqual(floor_detector.detect_floor("A / Admin Block", float("nan")), "Unknown")
        self.assertEqual(floor_detector.detect_floor("A / Admin Block", "bad"), "Unknown")

    # --- API & Attendance Integration Tests ---

    def test_floor_config_endpoint(self):
        res = self.client.get("/api/floor-config?block=A%20%2F%20Admin%20Block")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["success"])
        self.assertTrue(data["configured"])
        self.assertEqual(len(data["ranges"]), 2)

        res_unconf = self.client.get("/api/floor-config?block=B%20Block")
        self.assertEqual(res_unconf.status_code, 200)
        self.assertFalse(res_unconf.get_json()["configured"])

    def test_detect_block_endpoint(self):
        # Coordinates inside A / Admin Block
        res = self.client.post(
            "/api/detect-block",
            data=json.dumps({"latitude": 13.0384, "longitude": 80.0455}),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["block"], "A / Admin Block")
        self.assertTrue(data["floorConfigured"])

    def test_push_first_floor_and_duplicate_prevention(self):
        sid = "STAFF091"
        with self.client.session_transaction() as sess:
            sess["staff_id"] = sid

        with patch("app.sync_to_google_sheet", return_value=True) as mock_sync:
            res = self.client.post(
                "/api/push",
                data=json.dumps({
                    "staffId": sid,
                    "latitude": 13.0384,
                    "longitude": 80.0455,
                    "altitude": 47.5,
                    "phoneNumber": "+919876543210",
                    "androidApp": True,
                }),
                content_type="application/json",
            )
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertTrue(data["success"])
            self.assertEqual(data["block"], "A / Admin Block")
            self.assertEqual(data["floor_number"], "1")
            mock_sync.assert_called_once()
            self.assertEqual(mock_sync.call_args.kwargs.get("floor_number"), "1")

            # Verify Excel has 6-column header with Floor Number and row saved
            wb = load_workbook("staff_presence.xlsx")
            ws = wb.active
            headers = [c.value for c in ws[1]]
            self.assertEqual(headers, ["Staff ID", "Phone Number", "Date", "Time", "Block", "Floor Number"])
            last_row = [c.value for c in ws[ws.max_row]]
            self.assertEqual(last_row[0], sid)
            self.assertEqual(last_row[4], "A / Admin Block")
            self.assertEqual(str(last_row[5]), "1")

            # Consecutive duplicate PUSH must be rejected
            dup_res = self.client.post(
                "/api/push",
                data=json.dumps({
                    "staffId": sid,
                    "latitude": 13.0384,
                    "longitude": 80.0455,
                    "altitude": 47.5,
                    "phoneNumber": "+919876543210",
                    "androidApp": True,
                }),
                content_type="application/json",
            )
            self.assertEqual(dup_res.status_code, 400)
            self.assertTrue(dup_res.get_json().get("alreadyPushed"))

    def test_push_second_floor(self):
        sid = "STAFF092"
        with self.client.session_transaction() as sess:
            sess["staff_id"] = sid

        with patch("app.sync_to_google_sheet", return_value=True):
            res = self.client.post(
                "/api/push",
                data=json.dumps({
                    "staffId": sid,
                    "latitude": 13.0384,
                    "longitude": 80.0455,
                    "altitude": 49.0,
                    "phoneNumber": "Unavailable",
                    "androidApp": True,
                }),
                content_type="application/json",
            )
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertEqual(data["floor_number"], "2")

    def test_spreadsheet_update_failure_does_not_claim_success(self):
        sid = "STAFF093"
        with self.client.session_transaction() as sess:
            sess["staff_id"] = sid

        with patch("app.sync_to_google_sheet", return_value=False):
            res = self.client.post(
                "/api/push",
                data=json.dumps({
                    "staffId": sid,
                    "latitude": 13.0384,
                    "longitude": 80.0455,
                    "altitude": 47.5,
                    "phoneNumber": "+919876543210",
                    "androidApp": True,
                }),
                content_type="application/json",
            )
            self.assertEqual(res.status_code, 502)
            data = res.get_json()
            self.assertFalse(data["success"])
            self.assertFalse(app.has_pushed_today(sid))


if __name__ == "__main__":
    unittest.main(verbosity=2)
