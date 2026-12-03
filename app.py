"""
Rajalakshmi Institute of Technology (RIT)
Staff location attendance - mobile web app.

No admin/role-based login exists. Staff log in, tap PUSH once, done.
Every successful push appends a row (Staff ID, Phone Number, Date, Time, Block) to the Excel
sheet. Anyone who has the link can open/download it (no login):

    http://<this-pc-ip>:3000/excel

The same file lives on this computer as staff_presence.xlsx.

Run:
    pip install -r requirements.txt
    python app.py

Staff:  http://<this-pc-ip>:3000
"""

import io
import json
import os
import re
import socket
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from flask import (
    Flask,
    has_request_context,
    jsonify,
    redirect,
    render_template,
    render_template_string,
    request,
    send_file,
    session,
    url_for,
)
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from geofence import detect_location
import floor_detector
import remarks_sheet

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "rit-attendance-dummy-secret-key-2026")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)

DUMMY_STAFF = {f"STAFF{i:03d}": "staff123" for i in range(1, 51)}
DUMMY_STAFF["HOD01"] = "staff123"

# Pure Attendance Headers - Remarks are stored in a completely separate spreadsheet
EXCEL_HEADERS = ["Staff ID", "Phone Number", "Date", "Time", "Block", "Floor Number"]

# Indian Standard Time (IST, UTC+05:30) for precise daily cutoff at 00:00 midnight
IST = timezone(timedelta(hours=5, minutes=30))


def get_ist_now() -> datetime:
    """Return the current datetime in Indian Standard Time (IST)."""
    return datetime.now(IST)


def get_today_ist() -> str:
    """Return today's date formatted as YYYY-MM-DD in IST."""
    return get_ist_now().strftime("%Y-%m-%d")


# In-memory attendance records and daily pushed staff tracking (staff_id -> YYYY-MM-DD)
attendance_records = []
pushed_today = {}


def get_persisted_pushes() -> dict:
    """Read pushes saved in /tmp/rit_data/pushes.json to survive intra-day serverless restarts."""
    try:
        pushes_file = os.path.join(tempfile.gettempdir(), "rit_data", "pushes.json")
        if os.path.exists(pushes_file):
            with open(pushes_file, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def has_pushed_today(staff_id: str) -> bool:
    """Check if the specific staff member has already recorded attendance today (once per day rule)."""
    if not staff_id:
        return False
    sid = str(staff_id).strip().upper()
    today = get_today_ist()

    # 1. In-memory dictionary for today (strictly matching this sid)
    if pushed_today.get(sid) == today:
        return True

    # 2. Staff phone session cookie (strictly matching this specific sid!)
    if has_request_context():
        if session.get(f"pushed_{sid}") == today:
            pushed_today[sid] = today
            return True

    # 3. Serverless temp file cache (strictly matching this sid)
    persisted = get_persisted_pushes()
    if sid in persisted and persisted[sid].get("date") == today:
        pushed_today[sid] = today
        return True

    # 4. Check in-memory attendance records for today (strictly matching this sid)
    for r in attendance_records:
        if r.get("staff_id") == sid and r.get("date") == today:
            pushed_today[sid] = today
            return True

    return False


def record_push_today(staff_id: str, timestamp: str, block: str, lat: float = None, lon: float = None, phone_number: str = "Unavailable", floor_number: str = "Unknown"):
    """Mark a specific staff member as having pushed today."""
    sid = str(staff_id).strip().upper()
    today = get_today_ist()

    pushed_today[sid] = today
    if has_request_context():
        # Clear any legacy generic key and store strictly per staff ID
        session.pop("last_pushed_date", None)
        session[f"pushed_{sid}"] = today
        session.permanent = True

    try:
        data_dir = os.path.join(tempfile.gettempdir(), "rit_data")
        os.makedirs(data_dir, exist_ok=True)
        pushes_file = os.path.join(data_dir, "pushes.json")
        pushes_data = get_persisted_pushes()
        entry = {
            "staffId": sid,
            "phoneNumber": phone_number,
            "date": today,
            "timestamp": timestamp,
            "location": block,
            "floorNumber": floor_number,
        }
        if lat is not None and lon is not None:
            entry["latitude"] = lat
            entry["longitude"] = lon
        pushes_data[sid] = entry
        with open(pushes_file, "w", encoding="utf-8") as f:
            json.dump(pushes_data, f, indent=2)
    except Exception:
        pass


# Default Attendance Google Spreadsheet ID & Apps Script Webhook fallback
DEFAULT_ATTENDANCE_SPREADSHEET_ID = "1MFgjCapfJ9FNzIkYGBVCc0xBPQO-JaOdYD7R3uxCpJU"
DEFAULT_GOOGLE_SHEET_WEBHOOK = "https://script.google.com/macros/s/AKfycbwre5bpwFPjLs7PmAMNvdfaZzx1LgYjP8UbUHghUsuJgnGAO3himq9MUethM1xZPyqW/exec"


def get_attendance_spreadsheet_id() -> str:
    """Return the Attendance Google Spreadsheet ID from env or default."""
    return os.environ.get("ATTENDANCE_SPREADSHEET_ID", "").strip() or DEFAULT_ATTENDANCE_SPREADSHEET_ID


def get_google_sheet_webhook() -> str:
    """Retrieve the Google Sheet webhook URL from env, file, or default fallback."""
    url = os.environ.get("GOOGLE_SHEET_WEBHOOK", "").strip()
    if url:
        return url
    hook_file = os.path.join(os.path.dirname(__file__), "google_sheet_webhook.txt")
    if os.path.exists(hook_file):
        try:
            with open(hook_file, encoding="utf-8") as fh:
                content = fh.read().strip()
                if content:
                    return content
        except OSError:
            pass
    return DEFAULT_GOOGLE_SHEET_WEBHOOK


def _col_index_to_letter(idx_zero_based: int) -> str:
    """Convert 0-based column index to A1 column letter (0 -> A, 26 -> AA)."""
    result = ""
    n = idx_zero_based + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result = chr(65 + rem) + result
    return result


def sync_to_google_sheet(staff_id: str, phone_number: str, date_str: str, timestamp: str, block: str, floor_number: str = "Unknown") -> bool:
    """Append one punch row to the Attendance Google Sheet via Sheets API v4 (with webhook fallback)."""
    sheet_id = get_attendance_spreadsheet_id()
    sheets_svc, _, _ = remarks_sheet.get_google_services()

    if sheet_id and sheets_svc:
        try:
            meta = sheets_svc.spreadsheets().get(
                spreadsheetId=sheet_id,
                fields="sheets(properties(sheetId,title))",
            ).execute()
            sheet_title = meta["sheets"][0]["properties"]["title"]

            header_res = sheets_svc.spreadsheets().values().get(
                spreadsheetId=sheet_id,
                range=f"'{sheet_title}'!1:1",
            ).execute()
            headers = header_res.get("values", [[]])[0] if header_res.get("values") else []

            if not headers:
                headers = ["Staff ID", "Phone Number", "Date", "Time", "Block", "Floor Number"]
                sheets_svc.spreadsheets().values().update(
                    spreadsheetId=sheet_id,
                    range=f"'{sheet_title}'!A1:F1",
                    valueInputOption="RAW",
                    body={"values": [headers]},
                ).execute()
            else:
                norm = [str(h or "").strip().lower() for h in headers]
                if "floor number" not in norm and "floor" not in norm:
                    col_letter = _col_index_to_letter(len(headers))
                    sheets_svc.spreadsheets().values().update(
                        spreadsheetId=sheet_id,
                        range=f"'{sheet_title}'!{col_letter}1",
                        valueInputOption="RAW",
                        body={"values": [["Floor Number"]]},
                    ).execute()
                    headers.append("Floor Number")

            norm_headers = [str(h or "").strip().lower() for h in headers]
            row_values = [""] * len(norm_headers)
            for idx, h in enumerate(norm_headers):
                if h == "staff id":
                    row_values[idx] = staff_id
                elif h == "phone number":
                    row_values[idx] = phone_number
                elif h == "date":
                    row_values[idx] = date_str
                elif h in ("time", "timestamp"):
                    row_values[idx] = timestamp
                elif h in ("block", "detected block", "location"):
                    row_values[idx] = block
                elif h in ("floor number", "floor"):
                    row_values[idx] = floor_number

            # Determine true last non-empty row so blank rows earlier in the sheet
            # do not cause Sheets API append() to insert mid-sheet.
            all_rows_res = sheets_svc.spreadsheets().values().get(
                spreadsheetId=sheet_id,
                range=f"'{sheet_title}'!A:A",
            ).execute()
            next_row = len(all_rows_res.get("values", [])) + 1
            end_col_letter = _col_index_to_letter(len(norm_headers) - 1)
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'{sheet_title}'!A{next_row}:{end_col_letter}{next_row}",
                valueInputOption="RAW",
                body={"values": [row_values]},
            ).execute()
            print(f"[Google Sheet Attendance] Synced via Sheets API {staff_id} ({timestamp}, {block}, Floor: {floor_number}) at row {next_row}")
            return True
        except Exception as e:
            print(f"[Google Sheet Attendance] Sheets API sync failed for {staff_id}: {e}")

    webhook_url = get_google_sheet_webhook()
    if not webhook_url:
        print("[Google Sheet Attendance] No webhook URL configured")
        return False

    payload = json.dumps({
        "staff_id": staff_id,
        "phone_number": phone_number,
        "date": date_str,
        "time": timestamp,
        "block": block,
        "floor_number": floor_number,
    }).encode("utf-8")

    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            print(f"[Google Sheet Attendance] Synced {staff_id} ({timestamp}, {block}, Floor: {floor_number}): HTTP {resp.status} - {body}")
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict) and parsed.get("success") is False:
                    return False
            except ValueError:
                pass
            return 200 <= resp.status < 300
    except Exception as e:
        print(f"[Google Sheet Attendance] Sync failed for {staff_id}: {e}")
        return False


def authenticate_staff(staff_id: str, password: str) -> bool:
    sid = str(staff_id).strip().upper()
    pwd = str(password).strip()
    if sid in DUMMY_STAFF and DUMMY_STAFF[sid] == pwd:
        return True
    if re.match(r"^STAFF\d+$", sid) and pwd == "staff123":
        return True
    return False


def get_excel_file_path() -> str:
    """Return a writable file path for staff_presence.xlsx.
    Uses local directory if writable, falls back to /tmp for read-only serverless environments.
    """
    local_path = os.path.join(os.path.dirname(__file__), "staff_presence.xlsx")
    test_file = os.path.join(os.path.dirname(__file__), ".write_test")
    try:
        with open(test_file, "w") as f:
            f.write("ok")
        os.remove(test_file)
        return local_path
    except (OSError, PermissionError):
        pass

    tmp_path = os.path.join(tempfile.gettempdir(), "staff_presence.xlsx")
    if not os.path.exists(tmp_path) and os.path.exists(local_path):
        try:
            import shutil
            shutil.copy2(local_path, tmp_path)
        except Exception:
            pass
    return tmp_path


EXCEL_COLUMN_WIDTHS = {
    "A": 14,  # Staff ID
    "B": 20,  # Phone Number
    "C": 14,  # Date
    "D": 12,  # Time
    "E": 26,  # Block
    "F": 16,  # Floor Number
}


def style_excel_sheet(ws) -> None:
    """Apply clean header styling, column widths, and plain-text formatting for phone numbers."""
    for col_letter, width in EXCEL_COLUMN_WIDTHS.items():
        ws.column_dimensions[col_letter].width = width
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in ws.iter_rows(min_row=2):
        for idx, cell in enumerate(row):
            if idx in (0, 1, 2, 3, 5):  # Staff ID, Phone Number, Date, Time, Floor Number
                cell.number_format = "@"


def build_excel_workbook(records) -> Workbook:
    """Create a styled 6-column attendance workbook from records."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Staff Presence"
    ws.append(EXCEL_HEADERS)
    for r in records:
        block_val = r.get("block") if r.get("block") else "Outside"
        floor_val = r.get("floor_number") if r.get("floor_number") else "Unknown"
        ws.append([
            r.get("staff_id", ""),
            r.get("phone_number", "Unavailable"),
            r.get("date", ""),
            r.get("time", ""),
            block_val,
            floor_val,
        ])
    style_excel_sheet(ws)
    return wb


def init_excel_file():
    """Load existing rows with filled Date from staff_presence.xlsx into memory and ensure clean 5-column structure."""
    global attendance_records
    attendance_records = []

    excel_path = os.path.join(os.path.dirname(__file__), "staff_presence.xlsx")
    if not os.path.exists(excel_path):
        excel_path = get_excel_file_path()

    if os.path.exists(excel_path):
        try:
            wb = load_workbook(excel_path)
            ws = wb.active
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not row or not row[0]:
                    continue
                sid = str(row[0]).strip().upper()
                col1 = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
                # Handle legacy 4-column layout without Phone Number (Staff ID, Date, Time, Block)
                if len(row) >= 4 and re.match(r"^\d{4}-\d{2}-\d{2}$", col1):
                    date_val = col1
                    time_val = str(row[2]).strip() if len(row) > 2 and row[2] is not None else ""
                    block = str(row[3]).strip() if len(row) > 3 and row[3] is not None else "Outside"
                    attendance_records.append({
                        "staff_id": sid,
                        "phone_number": "Unavailable",
                        "date": date_val,
                        "time": time_val,
                        "block": block,
                    })
                elif len(row) >= 5:
                    phone_val = col1 if col1 else "Unavailable"
                    date_val = str(row[2]).strip() if row[2] else ""
                    time_val = str(row[3]).strip() if len(row) > 3 and row[3] is not None else ""
                    raw_block = str(row[4]).strip() if len(row) > 4 and row[4] is not None else "Outside"
                    block = raw_block if raw_block and raw_block.lower() != "none" else "Outside"
                    raw_floor = str(row[5]).strip() if len(row) > 5 and row[5] is not None else "Unknown"
                    floor_val = raw_floor if raw_floor and raw_floor.lower() != "none" else "Unknown"
                    if date_val and date_val.lower() != "none" and len(date_val) >= 8:
                        attendance_records.append({
                            "staff_id": sid,
                            "phone_number": phone_val,
                            "date": date_val,
                            "time": time_val,
                            "block": block,
                            "floor_number": floor_val,
                        })
        except Exception as e:
            print(f"Error inspecting Excel file: {e}")

    # Ensure writable Excel file is ready with only attendance records
    writable_path = get_excel_file_path()
    try:
        wb = build_excel_workbook(attendance_records)
        wb.save(writable_path)
    except Exception as e:
        print(f"Note: Could not write Excel to disk ({e}), will use in-memory generation.")


def append_excel_record(staff_id: str, phone_number: str, date_str: str, timestamp: str, block: str, floor_number: str = "Unknown"):
    """Append an attendance punch record to in-memory store and to disk Excel file."""
    attendance_records.append({
        "staff_id": staff_id,
        "phone_number": phone_number,
        "date": date_str,
        "time": timestamp,
        "block": block,
        "floor_number": floor_number,
    })

    writable_path = get_excel_file_path()
    try:
        if not os.path.exists(writable_path):
            wb = build_excel_workbook([])
            ws = wb.active
        else:
            wb = load_workbook(writable_path)
            ws = wb.active
        ws.append([staff_id, phone_number, date_str, timestamp, block, floor_number])
        style_excel_sheet(ws)
        wb.save(writable_path)
    except Exception as e:
        print(f"[Excel] Disk write skipped ({e}), preserved in memory.")


init_excel_file()


@app.route("/")
def index():
    if session.get("staff_id"):
        return redirect(url_for("staff_screen"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        staff_id = request.form.get("staff_id", "").strip().upper()
        password = request.form.get("password", "").strip()
        if authenticate_staff(staff_id, password):
            session["staff_id"] = staff_id
            session.pop("last_pushed_date", None)
            session.permanent = True
            return redirect(url_for("staff_screen"))
        return render_template("login.html", error="Invalid Staff ID or Password")
    return render_template("login.html")


@app.route("/api/login", methods=["POST"])
def api_login():
    """JSON login endpoint for React / mobile clients."""
    data = request.get_json() or {}
    staff_id = data.get("staffId") or data.get("staff_id", "")
    password = data.get("password", "")
    sid = str(staff_id).strip().upper()

    if not sid or not password:
        return jsonify({"success": False, "message": "Staff ID and password required"}), 400

    if authenticate_staff(sid, str(password)):
        session["staff_id"] = sid
        session.pop("last_pushed_date", None)
        session.permanent = True
        return jsonify({
            "success": True,
            "staffId": sid,
            "alreadyPushed": has_pushed_today(sid),
        })
    return jsonify({"success": False, "message": "Invalid Staff ID or Password"}), 401


@app.route("/staff")
def staff_screen():
    sid = session.get("staff_id")
    if not sid:
        return redirect(url_for("login"))
    return render_template("staff.html", staff_id=sid, has_pushed=has_pushed_today(sid))


@app.route("/api/status", methods=["GET"])
def api_status():
    """Check whether a staff member has already pushed today."""
    staff_id = request.args.get("staffId") or request.args.get("staff_id", "")
    sid = str(staff_id).strip().upper()
    if not sid:
        return jsonify({"success": False, "message": "staffId query parameter required"}), 400
    return jsonify({
        "success": True,
        "staffId": sid,
        "pushed": has_pushed_today(sid),
    })


@app.route("/api/floor-config", methods=["GET"])
def api_floor_config():
    """Return central block-wise floor altitude configuration."""
    block = request.args.get("block")
    cfg = floor_detector.load_floor_config()
    if block:
        ranges = floor_detector.get_block_floor_ranges(block)
        return jsonify({
            "success": True,
            "block": str(block).strip(),
            "altitude_reference": cfg.get("altitude_reference", "WGS84_ELLIPSOID"),
            "unit": cfg.get("unit", "meters"),
            "configured": len(ranges) > 0,
            "ranges": ranges,
        })
    return jsonify({
        "success": True,
        "altitude_reference": cfg.get("altitude_reference", "WGS84_ELLIPSOID"),
        "unit": cfg.get("unit", "meters"),
        "blocks": cfg.get("blocks", {}),
    })


@app.route("/api/detect-block", methods=["POST"])
def api_detect_block():
    """Detect building block from GPS coordinates using existing KML geofencing."""
    data = request.get_json() or {}
    latitude = data.get("latitude")
    longitude = data.get("longitude")
    if latitude is None or longitude is None:
        return jsonify({"success": False, "error": "Location coordinates required"}), 400
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "Invalid coordinates format"}), 400

    block = detect_location(lat, lon)
    ranges = floor_detector.get_block_floor_ranges(block)
    return jsonify({
        "success": True,
        "block": block,
        "floorConfigured": len(ranges) > 0,
        "ranges": ranges,
    })


@app.route("/api/push", methods=["POST"])
def api_push():
    """Attendance Punch Endpoint - strictly handles attendance only."""
    data = request.get_json() or {}
    session_staff_id = session.get("staff_id")
    if not session_staff_id:
        return jsonify({"success": False, "error": "Not authenticated. Please sign in first."}), 401

    staff_id = str(session_staff_id).strip().upper()
    supplied_sid = data.get("staffId") or data.get("staff_id")
    if supplied_sid and str(supplied_sid).strip().upper() != staff_id:
        return jsonify({"success": False, "error": "Session mismatch. Please log in again."}), 403

    if has_pushed_today(staff_id):
        return jsonify({
            "success": False,
            "error": "You have already recorded your attendance for today.",
            "alreadyPushed": True,
        }), 400

    raw_phone = data.get("phoneNumber") or data.get("phone_number") or ""
    phone_number = str(raw_phone).strip()
    is_android = "RITAttendanceAndroid" in request.headers.get("User-Agent", "") or bool(data.get("androidApp"))
    if is_android and not phone_number:
        return jsonify({
            "success": False,
            "error": "Phone number selection is required before pushing attendance.",
            "phoneRequired": True,
        }), 400
    if not phone_number:
        phone_number = "Unavailable"

    latitude = data.get("latitude")
    longitude = data.get("longitude")
    if latitude is None or longitude is None:
        return jsonify({"success": False, "error": "Location coordinates required"}), 400

    try:
        lat = float(latitude)
        lon = float(longitude)
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "Invalid coordinates format"}), 400

    raw_altitude = data.get("altitude")
    altitude = None
    if raw_altitude is not None and str(raw_altitude).strip() != "":
        try:
            altitude = float(raw_altitude)
        except (ValueError, TypeError):
            altitude = None

    block = detect_location(lat, lon)
    floor_number = floor_detector.detect_floor(block, altitude)
    now_ist = get_ist_now()
    date_str = now_ist.strftime("%Y-%m-%d")
    timestamp = now_ist.strftime("%H:%M:%S")

    alt_log = f"{altitude:.2f}m" if altitude is not None else "N/A"
    print(f"[PUSH ATTENDANCE] Staff: {staff_id} | Phone: {phone_number} | Date: {date_str} | Time: {timestamp} | GPS: ({lat:.7f}, {lon:.7f}) | Alt: {alt_log} | Block: {block} | Floor: {floor_number}")

    # 1. Sync immediately to Attendance Google Sheet before confirming registration
    sheet_synced = False
    try:
        sheet_synced = sync_to_google_sheet(staff_id, phone_number, date_str, timestamp, block, floor_number=floor_number)
    except Exception as e:
        print(f"[Google Sheet Attendance] Sync exception for {staff_id}: {e}")

    if not sheet_synced:
        return jsonify({
            "success": False,
            "error": "Failed to update attendance spreadsheet. Please try again.",
            "google_sheet_synced": False,
        }), 502

    # 2. Mark staff as pushed today and append to local stores
    record_push_today(staff_id, timestamp, block, lat, lon, phone_number=phone_number, floor_number=floor_number)
    append_excel_record(staff_id, phone_number, date_str, timestamp, block, floor_number=floor_number)

    return jsonify({
        "success": True,
        "status": "PUSHED",
        "staff_id": staff_id,
        "phone_number": phone_number,
        "date": date_str,
        "time": timestamp,
        "block": block,
        "floor_number": floor_number,
        "altitude": altitude,
        "google_sheet_synced": sheet_synced,
    })


@app.route("/api/remark", methods=["POST"])
def api_remark():
    """
    Completely Independent Staff Remark submission endpoint.
    Accepts: { staff_id: '...', remark: '...' }
    Can be submitted at any time without pressing attendance PUSH.
    Appends to the separate Google Spreadsheet 'RIT Staff Remarks'.
    """
    data = request.get_json() or {}
    raw_staff_id = data.get("staff_id") if "staff_id" in data else data.get("staffId")
    remark = data.get("remark") or data.get("remarkText") or ""

    # If staff_id was not provided at all in request, fallback to session if authenticated
    if raw_staff_id is None and session.get("staff_id"):
        raw_staff_id = session.get("staff_id")

    clean_sid = str(raw_staff_id or "").strip().upper()
    if not clean_sid:
        return jsonify({"success": False, "error": "Staff ID is required."}), 400

    result = remarks_sheet.append_remark(clean_sid, remark)
    status_code = result.get("status_code", 200)
    return jsonify(result), status_code


@app.route("/api/remarks/status", methods=["GET"])
def api_remarks_status():
    """Return the configuration and status of the independent Remarks Google Spreadsheet."""
    status = remarks_sheet.init_remarks_spreadsheet()
    return jsonify(status)


@app.route("/api/records", methods=["GET"])
def api_records():
    """Return all recorded punches in JSON format."""
    return jsonify({
        "success": True,
        "count": len(attendance_records),
        "records": attendance_records,
    })


@app.route("/excel")
@app.route("/api/download-excel")
def shared_excel():
    """Serve the live Excel sheet as a dynamically generated .xlsx download.
    Generates workbook in memory for 100% serverless and multi-platform reliability.
    """
    wb = build_excel_workbook(attendance_records)

    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)

    response = send_file(
        bio,
        as_attachment=True,
        download_name="staff_presence.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


@app.route("/apk")
@app.route("/download-apk")
def download_apk():
    """Serve the compiled Android APK file."""
    candidates = [
        os.path.join(os.path.dirname(__file__), "rit-attendance-tracker.apk"),
        os.path.join(os.path.dirname(__file__), "android", "app", "build", "outputs", "apk", "debug", "app-debug.apk"),
    ]
    for apk_path in candidates:
        if os.path.exists(apk_path):
            return send_file(
                apk_path,
                as_attachment=True,
                download_name="rit-attendance-tracker.apk",
                mimetype="application/vnd.android.package-archive",
            )
    return "APK file not found. Please build using: cd android && .\\gradlew assembleDebug", 404


@app.route("/attendance")
def attendance_dashboard():
    """Live Attendance View (pure attendance records)."""
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>RIT Attendance Monitor</title>
  <link rel="stylesheet" href="/static/style.css">
  <style>
    .monitor-wrap { max-width: 760px; margin: 2rem auto; padding: 1.5rem; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    .monitor-card { background: #fff; border-radius: 12px; box-shadow: 0 4px 12px rgba(0,0,0,0.08); padding: 1.5rem; }
    .badge { display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #e0f2fe; color: #0369a1; }
    .btn-row { display: flex; flex-wrap: wrap; gap: 0.75rem; margin: 1.25rem 0; align-items: center; }
    .btn-action { display: inline-flex; align-items: center; padding: 0.6rem 1.2rem; border-radius: 8px; font-size: 14px; font-weight: 600; text-decoration: none; cursor: pointer; border: none; }
    .btn-excel { background: #0284c7; color: white; }
    .btn-excel:hover { background: #0369a1; }
    .btn-refresh { background: #f1f5f9; color: #334155; }
    .btn-logout { background: #fee2e2; color: #991b1b; margin-left: auto; }
    table { width: 100%; border-collapse: collapse; margin-top: 1rem; }
    th { text-align: left; padding: 10px; background: #f8fafc; font-size: 12px; text-transform: uppercase; color: #64748b; border-bottom: 2px solid #e2e8f0; }
    td { padding: 12px 10px; border-bottom: 1px solid #e2e8f0; font-size: 14px; color: #1e293b; }
    .empty { text-align: center; padding: 2rem; color: #94a3b8; }
  </style>
</head>
<body style="background: #f8fafc; margin: 0;">
  <div class="monitor-wrap">
    <div class="monitor-card">
      <div style="display: flex; justify-content: space-between; align-items: center;">
        <div>
          <h2 style="margin: 0; color: #0f172a; font-size: 1.25rem;">RIT Staff Attendance Monitor</h2>
          <p style="margin: 4px 0 0; color: #64748b; font-size: 13px;">Rajalakshmi Institute of Technology</p>
        </div>
        <span class="badge">{{ records|length }} Punched Today</span>
      </div>

      <div class="btn-row">
        <a href="/excel" class="btn-action btn-excel">📥 Download Excel (.xlsx)</a>
        <button onclick="window.location.reload()" class="btn-action btn-refresh">🔄 Refresh</button>
      </div>

      <table>
        <thead>
          <tr>
            <th>Staff ID</th>
            <th>Phone Number</th>
            <th>Date</th>
            <th>Time</th>
            <th>Detected Block</th>
            <th>Floor Number</th>
          </tr>
        </thead>
        <tbody>
          {% for r in records %}
          <tr>
            <td><strong>{{ r.staff_id }}</strong></td>
            <td>{{ r.phone_number or 'Unavailable' }}</td>
            <td>{{ r.date or '' }}</td>
            <td>{{ r.time }}</td>
            <td>{{ r.block or '-' }}</td>
            <td>{{ r.floor_number or 'Unknown' }}</td>
          </tr>
          {% else %}
          <tr>
            <td colspan="6" class="empty">No attendance pushes recorded yet today.</td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
  </div>
</body>
</html>"""
    return render_template_string(html, records=attendance_records)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


def lan_ip():
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except OSError:
        return "127.0.0.1"


if __name__ == "__main__":
    ip = lan_ip()
    hook = get_google_sheet_webhook()
    remarks_info = remarks_sheet.init_remarks_spreadsheet()

    print("=" * 60)
    print("  RIT Staff Attendance Tracker - running")
    print(f"  Staff Portal:       http://{ip}:3000")
    print(f"  Excel Download:     http://{ip}:3000/excel")
    print(f"  Live Monitor:       http://{ip}:3000/attendance")
    print(f"  Android APK:        http://{ip}:3000/apk")
    print("=" * 60)
    if hook:
        print(f"  Attendance Google Sheets sync: ON -> {hook[:50]}...")
    else:
        print("  Attendance Google Sheets sync: OFF")

    if remarks_info.get("configured"):
        print(f"  Remarks Google Sheet:          ON -> {remarks_info.get('spreadsheet_url')}")
    else:
        print(f"  Remarks Google Sheet:          PENDING CONFIG / CREATION")
        if remarks_info.get("action_required"):
            print(f"  -> Action: {remarks_info.get('action_required')}")
    print()
    app.run(host="0.0.0.0", port=3000, debug=False)
