"""
Unified Database Access Layer for CaptureMoments.

Automatically selects:
- SQLiteBackend in LOCAL mode (zero AWS dependencies)
- DynamoDBBackend in AWS mode (Amazon DynamoDB via boto3 + EC2 IAM role)
"""

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from config import Config
from models.local_models import (
    get_default_users,
    get_sample_availability,
    get_sample_bookings,
    get_sample_photographers,
    get_sqlite_connection,
    init_sqlite_db,
)

try:
    import boto3
    from boto3.dynamodb.conditions import Attr, Key
    from botocore.exceptions import ClientError
except ImportError:
    boto3 = None
    Attr = None
    Key = None
    ClientError = Exception


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_dynamo(obj):
    """Recursively convert floats to Decimal for DynamoDB serialization."""
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_dynamo(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_to_dynamo(v) for v in obj]
    return obj


def _from_dynamo(obj):
    """Recursively convert DynamoDB Decimals back to int/float."""
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: _from_dynamo(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_dynamo(v) for v in obj]
    return obj


def _row_to_photographer(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["portfolio_images"] = json.loads(d.get("portfolio_images") or "[]")
    d["packages"] = json.loads(d.get("packages") or "[]")
    d["reviews"] = json.loads(d.get("reviews") or "[]")
    d["featured"] = bool(d.get("featured"))
    d["is_available"] = bool(d.get("is_available"))
    return d


class SQLiteBackend:
    """Local SQLite implementation of the CaptureMoments data store."""

    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or Config.SQLITE_DB_PATH
        init_sqlite_db(self.db_path)

    def _conn(self) -> sqlite3.Connection:
        return get_sqlite_connection(self.db_path)

    # ---------------- Users ----------------
    def create_user(self, user_data: dict) -> dict:
        now = _utc_now_iso()
        record = {
            "user_id": user_data.get("user_id") or f"usr-{uuid.uuid4().hex[:10]}",
            "full_name": user_data["full_name"].strip(),
            "email": user_data["email"].strip().lower(),
            "phone": user_data["phone"].strip(),
            "password_hash": user_data["password_hash"],
            "role": user_data.get("role", "client"),
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
        conn = self._conn()
        try:
            existing = conn.execute(
                "SELECT 1 FROM users WHERE email = ?", (record["email"],)
            ).fetchone()
            if existing:
                raise ValueError("An account with this email address already exists.")
            conn.execute(
                """
                INSERT INTO users (user_id, full_name, email, phone, password_hash, role, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    record["user_id"],
                    record["full_name"],
                    record["email"],
                    record["phone"],
                    record["password_hash"],
                    record["role"],
                    record["created_at"],
                    record["updated_at"],
                ),
            )
            conn.commit()
            return record
        finally:
            conn.close()

    def get_user_by_email(self, email: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM users WHERE email = ?", (email.strip().lower(),)
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["is_active"] = bool(d["is_active"])
            return d
        finally:
            conn.close()

    def get_user_by_id(self, user_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["is_active"] = bool(d["is_active"])
            return d
        finally:
            conn.close()

    def list_users(self, role: str | None = None) -> list[dict]:
        conn = self._conn()
        try:
            if role:
                rows = conn.execute(
                    "SELECT * FROM users WHERE role = ? ORDER BY created_at DESC", (role,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
            result = []
            for row in rows:
                d = dict(row)
                d["is_active"] = bool(d["is_active"])
                result.append(d)
            return result
        finally:
            conn.close()

    def update_user(self, user_id: str, full_name: str, phone: str) -> dict | None:
        now = _utc_now_iso()
        conn = self._conn()
        try:
            conn.execute(
                "UPDATE users SET full_name = ?, phone = ?, updated_at = ? WHERE user_id = ?",
                (full_name.strip(), phone.strip(), now, user_id),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_user_by_id(user_id)

    def update_user_password(self, user_id: str, password_hash: str) -> None:
        now = _utc_now_iso()
        conn = self._conn()
        try:
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE user_id = ?",
                (password_hash, now, user_id),
            )
            conn.commit()
        finally:
            conn.close()

    def toggle_user_active(self, user_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute("SELECT is_active FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                return None
            new_state = 0 if row["is_active"] else 1
            conn.execute(
                "UPDATE users SET is_active = ?, updated_at = ? WHERE user_id = ?",
                (new_state, _utc_now_iso(), user_id),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_user_by_id(user_id)

    # ---------------- Photographers ----------------
    def list_photographers(
        self,
        search: str | None = None,
        specialization: str | None = None,
        location: str | None = None,
        max_price: float | None = None,
        available_only: bool = False,
        featured_only: bool = False,
    ) -> list[dict]:
        conn = self._conn()
        try:
            query = "SELECT * FROM photographers WHERE 1=1"
            params: list = []
            if search:
                like = f"%{search.strip()}%"
                query += " AND (name LIKE ? OR location LIKE ? OR specialization LIKE ? OR bio LIKE ?)"
                params.extend([like, like, like, like])
            if specialization and specialization.lower() != "all":
                query += " AND (LOWER(specialization) = LOWER(?) OR specialization = 'Both (Photography & Architecture)')"
                params.append(specialization.strip())
            if location and location.lower() != "all":
                query += " AND LOWER(location) LIKE LOWER(?)"
                params.append(f"%{location.strip()}%")
            if max_price is not None:
                query += " AND base_price <= ?"
                params.append(float(max_price))
            if available_only:
                query += " AND is_available = 1"
            if featured_only:
                query += " AND featured = 1"
            query += " ORDER BY CASE WHEN photographer_id = 'pht-vip-001' THEN 0 ELSE 1 END, featured DESC, rating DESC, name ASC"
            rows = conn.execute(query, params).fetchall()
            return [_row_to_photographer(r) for r in rows]
        finally:
            conn.close()

    def get_photographer_by_id(self, photographer_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM photographers WHERE photographer_id = ?", (photographer_id,)
            ).fetchone()
            return _row_to_photographer(row) if row else None
        finally:
            conn.close()

    def create_photographer(self, data: dict) -> dict:
        pid = f"pht-{uuid.uuid4().hex[:8]}"
        now = _utc_now_iso()
        base_price = float(data["base_price"])
        spec = data["specialization"].strip()
        packages = data.get("packages") or [
            {
                "name": "Essential Session",
                "price": int(base_price),
                "duration_hours": 2,
                "deliverables": "35 Edited Photos + Online Gallery",
                "description": f"Focused {spec.lower()} session with full color grading.",
            },
            {
                "name": "Signature Collection",
                "price": int(base_price * 1.75),
                "duration_hours": 5,
                "deliverables": "90 Edited Photos + Print Release",
                "description": f"Extended {spec.lower()} storytelling package.",
            },
            {
                "name": "Luxury Full-Day",
                "price": int(base_price * 2.8),
                "duration_hours": 9,
                "deliverables": "220+ Edited Photos + Fine-Art Album",
                "description": f"Full-day flagship {spec.lower()} production.",
            },
        ]
        profile_img = data.get("profile_image") or "/static/images/portrait.svg"
        portfolio = data.get("portfolio_images") or [
            profile_img,
            "/static/images/hero.svg",
            "/static/images/commercial.svg",
        ]
        conn = self._conn()
        try:
            conn.execute(
                """
                INSERT INTO photographers (
                    photographer_id, name, location, specialization, bio, experience_years,
                    rating, review_count, base_price, profile_image, portfolio_images,
                    packages, reviews, featured, is_available, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    data["name"].strip(),
                    data["location"].strip(),
                    spec,
                    data["bio"].strip(),
                    int(data["experience_years"]),
                    float(data.get("rating", 4.8)),
                    int(data.get("review_count", 1)),
                    base_price,
                    profile_img,
                    json.dumps(portfolio),
                    json.dumps(packages),
                    json.dumps(data.get("reviews", [])),
                    1 if data.get("featured") else 0,
                    1 if data.get("is_available", True) else 0,
                    now,
                ),
            )
            # Generate 14 days of default availability slots for the new photographer
            today = datetime.now(timezone.utc).date()
            for d_off in range(1, 15):
                s_date = (today + timedelta(days=d_off)).strftime("%Y-%m-%d")
                for idx, t_slot in enumerate(Config.STANDARD_TIME_SLOTS):
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO availability (
                            availability_id, photographer_id, slot_date, time_slot, is_available, booking_id, updated_at
                        ) VALUES (?, ?, ?, ?, 1, NULL, ?)
                        """,
                        (f"av-{pid}-{s_date}-{idx+1}", pid, s_date, t_slot, now),
                    )
            conn.commit()
        finally:
            conn.close()
        return self.get_photographer_by_id(pid)

    def update_photographer(self, photographer_id: str, data: dict) -> dict | None:
        existing = self.get_photographer_by_id(photographer_id)
        if not existing:
            return None
        base_price = float(data.get("base_price", existing["base_price"]))
        conn = self._conn()
        try:
            conn.execute(
                """
                UPDATE photographers
                SET name = ?, location = ?, specialization = ?, bio = ?,
                    experience_years = ?, base_price = ?, featured = ?, is_available = ?
                WHERE photographer_id = ?
                """,
                (
                    data.get("name", existing["name"]).strip(),
                    data.get("location", existing["location"]).strip(),
                    data.get("specialization", existing["specialization"]).strip(),
                    data.get("bio", existing["bio"]).strip(),
                    int(data.get("experience_years", existing["experience_years"])),
                    base_price,
                    1 if data.get("featured", existing["featured"]) else 0,
                    1 if data.get("is_available", existing["is_available"]) else 0,
                    photographer_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_photographer_by_id(photographer_id)

    def delete_photographer(self, photographer_id: str) -> bool:
        conn = self._conn()
        try:
            cur = conn.execute(
                "DELETE FROM photographers WHERE photographer_id = ?", (photographer_id,)
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def add_photographer_review(
        self, photographer_id: str, author: str, rating: int, comment: str
    ) -> dict | None:
        photographer = self.get_photographer_by_id(photographer_id)
        if not photographer:
            return None
        reviews = photographer["reviews"]
        reviews.insert(
            0,
            {
                "author": author.strip(),
                "rating": max(1, min(5, int(rating))),
                "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "comment": comment.strip(),
            },
        )
        new_count = photographer["review_count"] + 1
        avg_rating = round(
            ((photographer["rating"] * photographer["review_count"]) + int(rating)) / new_count,
            1,
        )
        conn = self._conn()
        try:
            conn.execute(
                "UPDATE photographers SET reviews = ?, review_count = ?, rating = ? WHERE photographer_id = ?",
                (json.dumps(reviews), new_count, avg_rating, photographer_id),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_photographer_by_id(photographer_id)

    # ---------------- Availability ----------------
    def get_photographer_availability(
        self, photographer_id: str, start_date: str | None = None, days: int = 14
    ) -> list[dict]:
        """Return availability entries for the upcoming window merged with active bookings."""
        base_date = (
            datetime.strptime(start_date, "%Y-%m-%d").date()
            if start_date
            else datetime.now(timezone.utc).date() + timedelta(days=1)
        )
        dates = [(base_date + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]

        conn = self._conn()
        try:
            rows = conn.execute(
                """
                SELECT * FROM availability
                WHERE photographer_id = ? AND slot_date BETWEEN ? AND ?
                """,
                (photographer_id, dates[0], dates[-1]),
            ).fetchall()
            slot_map = {(r["slot_date"], r["time_slot"]): dict(r) for r in rows}

            booked_rows = conn.execute(
                """
                SELECT event_date, time_slot, booking_id FROM bookings
                WHERE photographer_id = ? AND status IN ('Pending', 'Confirmed')
                  AND event_date BETWEEN ? AND ?
                """,
                (photographer_id, dates[0], dates[-1]),
            ).fetchall()
            booked_map = {(r["event_date"], r["time_slot"]): r["booking_id"] for r in booked_rows}
        finally:
            conn.close()

        calendar = []
        for d in dates:
            day_slots = []
            for ts in Config.STANDARD_TIME_SLOTS:
                booked_id = booked_map.get((d, ts))
                explicit = slot_map.get((d, ts))
                if booked_id:
                    available = False
                    reason = "Booked"
                elif explicit is not None:
                    available = bool(explicit["is_available"])
                    reason = "Available" if available else "Blocked by Admin"
                else:
                    available = True
                    reason = "Available"
                day_slots.append(
                    {
                        "slot_date": d,
                        "time_slot": ts,
                        "is_available": available,
                        "booking_id": booked_id,
                        "reason": reason,
                    }
                )
            calendar.append({"date": d, "slots": day_slots})
        return calendar

    def is_slot_available(self, photographer_id: str, slot_date: str, time_slot: str) -> tuple[bool, str]:
        conn = self._conn()
        try:
            photographer = conn.execute(
                "SELECT is_available FROM photographers WHERE photographer_id = ?", (photographer_id,)
            ).fetchone()
            if not photographer:
                return False, "Photographer not found."
            if not photographer["is_available"]:
                return False, "This photographer is currently marked as unavailable for new bookings."

            conflict = conn.execute(
                """
                SELECT booking_id FROM bookings
                WHERE photographer_id = ? AND event_date = ? AND time_slot = ?
                  AND status IN ('Pending', 'Confirmed')
                """,
                (photographer_id, slot_date, time_slot),
            ).fetchone()
            if conflict:
                return False, "This photographer already has an active reservation for the selected date and time slot."

            explicit = conn.execute(
                """
                SELECT is_available, booking_id FROM availability
                WHERE photographer_id = ? AND slot_date = ? AND time_slot = ?
                """,
                (photographer_id, slot_date, time_slot),
            ).fetchone()
            if explicit and not explicit["is_available"]:
                return False, "The selected date and time slot is unavailable."
            return True, "Available"
        finally:
            conn.close()

    def set_slot_availability(
        self, photographer_id: str, slot_date: str, time_slot: str, is_available: bool
    ) -> tuple[bool, str]:
        conn = self._conn()
        try:
            active_booking = conn.execute(
                """
                SELECT booking_id FROM bookings
                WHERE photographer_id = ? AND event_date = ? AND time_slot = ?
                  AND status IN ('Pending', 'Confirmed')
                """,
                (photographer_id, slot_date, time_slot),
            ).fetchone()
            if active_booking and is_available:
                return False, f"Cannot mark slot available while booking {active_booking['booking_id']} is active."

            now = _utc_now_iso()
            conn.execute(
                """
                INSERT INTO availability (availability_id, photographer_id, slot_date, time_slot, is_available, booking_id, updated_at)
                VALUES (?, ?, ?, ?, ?, NULL, ?)
                ON CONFLICT(photographer_id, slot_date, time_slot) DO UPDATE SET
                    is_available = excluded.is_available,
                    booking_id = NULL,
                    updated_at = excluded.updated_at
                """,
                (
                    f"av-{uuid.uuid4().hex[:10]}",
                    photographer_id,
                    slot_date,
                    time_slot,
                    1 if is_available else 0,
                    now,
                ),
            )
            conn.commit()
            return True, "Availability updated."
        finally:
            conn.close()

    # ---------------- Bookings ----------------
    def create_booking(self, booking_data: dict) -> dict:
        booking_id = f"bkg-{uuid.uuid4().hex[:8].upper()}"
        now = _utc_now_iso()
        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            photographer = conn.execute(
                "SELECT photographer_id, name, is_available FROM photographers WHERE photographer_id = ?",
                (booking_data["photographer_id"],),
            ).fetchone()
            if not photographer:
                conn.rollback()
                raise ValueError("Selected photographer does not exist.")
            if not photographer["is_available"]:
                conn.rollback()
                raise ValueError("Selected photographer is currently unavailable for bookings.")

            conflict = conn.execute(
                """
                SELECT booking_id FROM bookings
                WHERE photographer_id = ? AND event_date = ? AND time_slot = ?
                  AND status IN ('Pending', 'Confirmed')
                """,
                (
                    booking_data["photographer_id"],
                    booking_data["event_date"],
                    booking_data["time_slot"],
                ),
            ).fetchone()
            if conflict:
                conn.rollback()
                raise ValueError(
                    "Duplicate booking prevented: this photographer is already reserved for that date and time slot."
                )

            explicit_slot = conn.execute(
                """
                SELECT is_available FROM availability
                WHERE photographer_id = ? AND slot_date = ? AND time_slot = ?
                """,
                (
                    booking_data["photographer_id"],
                    booking_data["event_date"],
                    booking_data["time_slot"],
                ),
            ).fetchone()
            if explicit_slot and not explicit_slot["is_available"]:
                conn.rollback()
                raise ValueError("This photographer is marked unavailable for the selected date and time slot.")

            record = {
                "booking_id": booking_id,
                "user_id": booking_data["user_id"],
                "user_name": booking_data["user_name"],
                "user_email": booking_data["user_email"],
                "user_phone": booking_data["user_phone"],
                "photographer_id": booking_data["photographer_id"],
                "photographer_name": photographer["name"],
                "event_type": booking_data["event_type"],
                "event_date": booking_data["event_date"],
                "time_slot": booking_data["time_slot"],
                "event_location": booking_data["event_location"].strip(),
                "package_name": booking_data["package_name"],
                "total_price": float(booking_data["total_price"]),
                "notes": booking_data.get("notes", "").strip(),
                "status": "Pending",
                "created_at": now,
                "updated_at": now,
            }

            conn.execute(
                """
                INSERT INTO bookings (
                    booking_id, user_id, user_name, user_email, user_phone,
                    photographer_id, photographer_name, event_type, event_date,
                    time_slot, event_location, package_name, total_price,
                    notes, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["booking_id"],
                    record["user_id"],
                    record["user_name"],
                    record["user_email"],
                    record["user_phone"],
                    record["photographer_id"],
                    record["photographer_name"],
                    record["event_type"],
                    record["event_date"],
                    record["time_slot"],
                    record["event_location"],
                    record["package_name"],
                    record["total_price"],
                    record["notes"],
                    record["status"],
                    record["created_at"],
                    record["updated_at"],
                ),
            )
            conn.execute(
                """
                INSERT INTO availability (availability_id, photographer_id, slot_date, time_slot, is_available, booking_id, updated_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(photographer_id, slot_date, time_slot) DO UPDATE SET
                    is_available = 0,
                    booking_id = excluded.booking_id,
                    updated_at = excluded.updated_at
                """,
                (
                    f"av-{uuid.uuid4().hex[:10]}",
                    record["photographer_id"],
                    record["event_date"],
                    record["time_slot"],
                    record["booking_id"],
                    now,
                ),
            )
            conn.commit()
            return record
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def get_booking_by_id(self, booking_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM bookings WHERE booking_id = ?", (booking_id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def list_bookings_by_user(self, user_id: str) -> list[dict]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM bookings WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_all_bookings(self, status_filter: str | None = None) -> list[dict]:
        conn = self._conn()
        try:
            if status_filter and status_filter != "All":
                rows = conn.execute(
                    "SELECT * FROM bookings WHERE status = ? ORDER BY created_at DESC",
                    (status_filter,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM bookings ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def update_booking_status(self, booking_id: str, new_status: str) -> dict | None:
        if new_status not in Config.BOOKING_STATUSES:
            raise ValueError(f"Invalid booking status: {new_status}")

        now = _utc_now_iso()
        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM bookings WHERE booking_id = ?", (booking_id,)
            ).fetchone()
            if not existing:
                conn.rollback()
                return None

            # If transitioning from Cancelled back to Pending/Confirmed, verify no conflict
            if existing["status"] == "Cancelled" and new_status in ("Pending", "Confirmed"):
                conflict = conn.execute(
                    """
                    SELECT booking_id FROM bookings
                    WHERE photographer_id = ? AND event_date = ? AND time_slot = ?
                      AND status IN ('Pending', 'Confirmed') AND booking_id != ?
                    """,
                    (
                        existing["photographer_id"],
                        existing["event_date"],
                        existing["time_slot"],
                        booking_id,
                    ),
                ).fetchone()
                if conflict:
                    conn.rollback()
                    raise ValueError(
                        "Cannot reactivate booking: another active booking now holds this time slot."
                    )

            conn.execute(
                "UPDATE bookings SET status = ?, updated_at = ? WHERE booking_id = ?",
                (new_status, now, booking_id),
            )

            if new_status == "Cancelled":
                conn.execute(
                    """
                    UPDATE availability
                    SET is_available = 1, booking_id = NULL, updated_at = ?
                    WHERE photographer_id = ? AND slot_date = ? AND time_slot = ? AND booking_id = ?
                    """,
                    (
                        now,
                        existing["photographer_id"],
                        existing["event_date"],
                        existing["time_slot"],
                        booking_id,
                    ),
                )
            elif new_status in ("Pending", "Confirmed"):
                conn.execute(
                    """
                    INSERT INTO availability (availability_id, photographer_id, slot_date, time_slot, is_available, booking_id, updated_at)
                    VALUES (?, ?, ?, ?, 0, ?, ?)
                    ON CONFLICT(photographer_id, slot_date, time_slot) DO UPDATE SET
                        is_available = 0,
                        booking_id = excluded.booking_id,
                        updated_at = excluded.updated_at
                    """,
                    (
                        f"av-{uuid.uuid4().hex[:10]}",
                        existing["photographer_id"],
                        existing["event_date"],
                        existing["time_slot"],
                        booking_id,
                        now,
                    ),
                )

            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()
        return self.get_booking_by_id(booking_id)

    def cancel_booking(
        self, booking_id: str, requesting_user_id: str, is_admin: bool = False
    ) -> dict:
        existing = self.get_booking_by_id(booking_id)
        if not existing:
            raise ValueError("Booking not found.")
        if not is_admin and existing["user_id"] != requesting_user_id:
            raise PermissionError("You are not authorized to cancel this booking.")
        if existing["status"] == "Cancelled":
            raise ValueError("This booking is already cancelled.")
        if existing["status"] == "Completed" and not is_admin:
            raise ValueError("Completed sessions cannot be cancelled.")
        return self.update_booking_status(booking_id, "Cancelled")

    # ---------------- Admin Stats & Logs ----------------
    def get_admin_stats(self) -> dict:
        conn = self._conn()
        try:
            total_customers = conn.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'client'"
            ).fetchone()[0]
            total_photographers = conn.execute("SELECT COUNT(*) FROM photographers").fetchone()[0]
            total_bookings = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
            pending_bookings = conn.execute(
                "SELECT COUNT(*) FROM bookings WHERE status = 'Pending'"
            ).fetchone()[0]
            confirmed_bookings = conn.execute(
                "SELECT COUNT(*) FROM bookings WHERE status = 'Confirmed'"
            ).fetchone()[0]
            completed_bookings = conn.execute(
                "SELECT COUNT(*) FROM bookings WHERE status = 'Completed'"
            ).fetchone()[0]
            cancelled_bookings = conn.execute(
                "SELECT COUNT(*) FROM bookings WHERE status = 'Cancelled'"
            ).fetchone()[0]
            revenue_row = conn.execute(
                "SELECT COALESCE(SUM(total_price), 0) FROM bookings WHERE status IN ('Confirmed', 'Completed')"
            ).fetchone()
            return {
                "total_customers": total_customers,
                "total_photographers": total_photographers,
                "total_bookings": total_bookings,
                "pending_bookings": pending_bookings,
                "confirmed_bookings": confirmed_bookings,
                "completed_bookings": completed_bookings,
                "cancelled_bookings": cancelled_bookings,
                "total_revenue": float(revenue_row[0] or 0.0),
            }
        finally:
            conn.close()

    def record_notification(self, record: dict) -> None:
        conn = self._conn()
        try:
            conn.execute(
                """
                INSERT INTO notifications (
                    notification_id, event_type, recipient_email, subject, message,
                    booking_id, delivery_mode, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["notification_id"],
                    record["event_type"],
                    record["recipient_email"],
                    record["subject"],
                    record["message"],
                    record.get("booking_id"),
                    record["delivery_mode"],
                    record["status"],
                    record["created_at"],
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def list_notifications(self, limit: int = 20) -> list[dict]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def save_contact_message(self, data: dict) -> dict:
        record = {
            "message_id": f"msg-{uuid.uuid4().hex[:8]}",
            "name": data["name"].strip(),
            "email": data["email"].strip(),
            "subject": data["subject"].strip(),
            "message": data["message"].strip(),
            "created_at": _utc_now_iso(),
        }
        conn = self._conn()
        try:
            conn.execute(
                """
                INSERT INTO contact_messages (message_id, name, email, subject, message, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record["message_id"],
                    record["name"],
                    record["email"],
                    record["subject"],
                    record["message"],
                    record["created_at"],
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return record

    def list_contact_messages(self, limit: int = 20) -> list[dict]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM contact_messages ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


class DynamoDBBackend:
    """
    Amazon DynamoDB implementation of the CaptureMoments data store.
    Uses EC2 IAM role / default boto3 credential chain — never hardcoded keys.
    """

    def __init__(self):
        if boto3 is None:
            raise RuntimeError("boto3 is required when APP_MODE=AWS.")
        self.dynamodb = boto3.resource("dynamodb", region_name=Config.AWS_REGION)
        self.client = boto3.client("dynamodb", region_name=Config.AWS_REGION)
        self.users_table = self.dynamodb.Table(Config.DYNAMODB_USERS_TABLE)
        self.photographers_table = self.dynamodb.Table(Config.DYNAMODB_PHOTOGRAPHERS_TABLE)
        self.bookings_table = self.dynamodb.Table(Config.DYNAMODB_BOOKINGS_TABLE)
        self.availability_table = self.dynamodb.Table(Config.DYNAMODB_AVAILABILITY_TABLE)
        self._local_notifications: list[dict] = []
        self._local_contacts: list[dict] = []

    def ensure_dynamodb_tables(self) -> None:
        """Create DynamoDB tables if missing and seed sample data on first AWS launch."""
        existing = self.client.list_tables().get("TableNames", [])
        specs = [
            {
                "TableName": Config.DYNAMODB_USERS_TABLE,
                "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}],
                "AttributeDefinitions": [
                    {"AttributeName": "user_id", "AttributeType": "S"},
                    {"AttributeName": "email", "AttributeType": "S"},
                ],
                "GlobalSecondaryIndexes": [
                    {
                        "IndexName": "EmailIndex",
                        "KeySchema": [{"AttributeName": "email", "KeyType": "HASH"}],
                        "Projection": {"ProjectionType": "ALL"},
                    }
                ],
                "BillingMode": "PAY_PER_REQUEST",
            },
            {
                "TableName": Config.DYNAMODB_PHOTOGRAPHERS_TABLE,
                "KeySchema": [{"AttributeName": "photographer_id", "KeyType": "HASH"}],
                "AttributeDefinitions": [
                    {"AttributeName": "photographer_id", "AttributeType": "S"}
                ],
                "BillingMode": "PAY_PER_REQUEST",
            },
            {
                "TableName": Config.DYNAMODB_BOOKINGS_TABLE,
                "KeySchema": [{"AttributeName": "booking_id", "KeyType": "HASH"}],
                "AttributeDefinitions": [
                    {"AttributeName": "booking_id", "AttributeType": "S"},
                    {"AttributeName": "user_id", "AttributeType": "S"},
                    {"AttributeName": "photographer_id", "AttributeType": "S"},
                ],
                "GlobalSecondaryIndexes": [
                    {
                        "IndexName": "UserBookingsIndex",
                        "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}],
                        "Projection": {"ProjectionType": "ALL"},
                    },
                    {
                        "IndexName": "PhotographerBookingsIndex",
                        "KeySchema": [{"AttributeName": "photographer_id", "KeyType": "HASH"}],
                        "Projection": {"ProjectionType": "ALL"},
                    },
                ],
                "BillingMode": "PAY_PER_REQUEST",
            },
            {
                "TableName": Config.DYNAMODB_AVAILABILITY_TABLE,
                "KeySchema": [
                    {"AttributeName": "photographer_id", "KeyType": "HASH"},
                    {"AttributeName": "slot_key", "KeyType": "RANGE"},
                ],
                "AttributeDefinitions": [
                    {"AttributeName": "photographer_id", "AttributeType": "S"},
                    {"AttributeName": "slot_key", "AttributeType": "S"},
                ],
                "BillingMode": "PAY_PER_REQUEST",
            },
        ]
        for spec in specs:
            if spec["TableName"] not in existing:
                self.client.create_table(**spec)
                waiter = self.client.get_waiter("table_exists")
                waiter.wait(TableName=spec["TableName"])

        # Seed only if photographers table is empty
        if not self.photographers_table.scan(Limit=1).get("Items"):
            for u in get_default_users():
                self.users_table.put_item(Item=_to_dynamo(u))
            for p in get_sample_photographers():
                self.photographers_table.put_item(Item=_to_dynamo(p))
            for av in get_sample_availability():
                item = dict(av)
                item["slot_key"] = f"{av['slot_date']}#{av['time_slot']}"
                self.availability_table.put_item(Item=_to_dynamo(item))
            for b in get_sample_bookings():
                self.bookings_table.put_item(Item=_to_dynamo(b))

    # ---------------- Users ----------------
    def create_user(self, user_data: dict) -> dict:
        email = user_data["email"].strip().lower()
        if self.get_user_by_email(email):
            raise ValueError("An account with this email address already exists.")
        now = _utc_now_iso()
        record = {
            "user_id": user_data.get("user_id") or f"usr-{uuid.uuid4().hex[:10]}",
            "full_name": user_data["full_name"].strip(),
            "email": email,
            "phone": user_data["phone"].strip(),
            "password_hash": user_data["password_hash"],
            "role": user_data.get("role", "client"),
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
        self.users_table.put_item(Item=_to_dynamo(record))
        return record

    def get_user_by_email(self, email: str) -> dict | None:
        resp = self.users_table.query(
            IndexName="EmailIndex",
            KeyConditionExpression=Key("email").eq(email.strip().lower()),
        )
        items = resp.get("Items", [])
        return _from_dynamo(items[0]) if items else None

    def get_user_by_id(self, user_id: str) -> dict | None:
        resp = self.users_table.get_item(Key={"user_id": user_id})
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def list_users(self, role: str | None = None) -> list[dict]:
        if role:
            resp = self.users_table.scan(FilterExpression=Attr("role").eq(role))
        else:
            resp = self.users_table.scan()
        items = [_from_dynamo(i) for i in resp.get("Items", [])]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items

    def update_user(self, user_id: str, full_name: str, phone: str) -> dict | None:
        self.users_table.update_item(
            Key={"user_id": user_id},
            UpdateExpression="SET full_name = :n, phone = :p, updated_at = :u",
            ExpressionAttributeValues={
                ":n": full_name.strip(),
                ":p": phone.strip(),
                ":u": _utc_now_iso(),
            },
        )
        return self.get_user_by_id(user_id)

    def update_user_password(self, user_id: str, password_hash: str) -> None:
        self.users_table.update_item(
            Key={"user_id": user_id},
            UpdateExpression="SET password_hash = :ph, updated_at = :u",
            ExpressionAttributeValues={":ph": password_hash, ":u": _utc_now_iso()},
        )

    def toggle_user_active(self, user_id: str) -> dict | None:
        user = self.get_user_by_id(user_id)
        if not user:
            return None
        self.users_table.update_item(
            Key={"user_id": user_id},
            UpdateExpression="SET is_active = :a, updated_at = :u",
            ExpressionAttributeValues={
                ":a": not bool(user.get("is_active", True)),
                ":u": _utc_now_iso(),
            },
        )
        return self.get_user_by_id(user_id)

    # ---------------- Photographers ----------------
    def list_photographers(
        self,
        search: str | None = None,
        specialization: str | None = None,
        location: str | None = None,
        max_price: float | None = None,
        available_only: bool = False,
        featured_only: bool = False,
    ) -> list[dict]:
        items = [_from_dynamo(i) for i in self.photographers_table.scan().get("Items", [])]
        filtered = []
        for p in items:
            if search:
                s = search.strip().lower()
                haystack = f"{p.get('name','')} {p.get('location','')} {p.get('specialization','')} {p.get('bio','')}".lower()
                if s not in haystack:
                    continue
            if specialization and specialization.lower() != "all":
                p_spec = p.get("specialization", "").lower()
                if p_spec != specialization.strip().lower() and p_spec != "both (photography & architecture)":
                    continue
            if location and location.lower() != "all":
                if location.strip().lower() not in p.get("location", "").lower():
                    continue
            if max_price is not None and float(p.get("base_price", 0)) > float(max_price):
                continue
            if available_only and not p.get("is_available", True):
                continue
            if featured_only and not p.get("featured", False):
                continue
            filtered.append(p)
        filtered.sort(key=lambda x: (not x.get("featured", False), -float(x.get("rating", 0)), x.get("name", "")))
        return filtered

    def get_photographer_by_id(self, photographer_id: str) -> dict | None:
        item = self.photographers_table.get_item(Key={"photographer_id": photographer_id}).get("Item")
        return _from_dynamo(item) if item else None

    def create_photographer(self, data: dict) -> dict:
        pid = f"pht-{uuid.uuid4().hex[:8]}"
        now = _utc_now_iso()
        base_price = float(data["base_price"])
        spec = data["specialization"].strip()
        profile_img = data.get("profile_image") or "/static/images/portrait.svg"
        record = {
            "photographer_id": pid,
            "name": data["name"].strip(),
            "location": data["location"].strip(),
            "specialization": spec,
            "bio": data["bio"].strip(),
            "experience_years": int(data["experience_years"]),
            "rating": float(data.get("rating", 4.8)),
            "review_count": int(data.get("review_count", 1)),
            "base_price": base_price,
            "profile_image": profile_img,
            "portfolio_images": data.get("portfolio_images")
            or [profile_img, "/static/images/hero.svg", "/static/images/commercial.svg"],
            "packages": data.get("packages")
            or [
                {
                    "name": "Essential Session",
                    "price": int(base_price),
                    "duration_hours": 2,
                    "deliverables": "35 Edited Photos + Online Gallery",
                    "description": f"Focused {spec.lower()} session.",
                },
                {
                    "name": "Signature Collection",
                    "price": int(base_price * 1.75),
                    "duration_hours": 5,
                    "deliverables": "90 Edited Photos + Print Release",
                    "description": f"Extended {spec.lower()} package.",
                },
                {
                    "name": "Luxury Full-Day",
                    "price": int(base_price * 2.8),
                    "duration_hours": 9,
                    "deliverables": "220+ Edited Photos + Fine-Art Album",
                    "description": f"Full-day flagship {spec.lower()} production.",
                },
            ],
            "reviews": data.get("reviews", []),
            "featured": bool(data.get("featured", False)),
            "is_available": bool(data.get("is_available", True)),
            "created_at": now,
        }
        self.photographers_table.put_item(Item=_to_dynamo(record))
        return record

    def update_photographer(self, photographer_id: str, data: dict) -> dict | None:
        existing = self.get_photographer_by_id(photographer_id)
        if not existing:
            return None
        self.photographers_table.update_item(
            Key={"photographer_id": photographer_id},
            UpdateExpression=(
                "SET #nm = :n, #loc = :l, specialization = :s, bio = :b, "
                "experience_years = :e, base_price = :bp, featured = :f, is_available = :a"
            ),
            ExpressionAttributeNames={"#nm": "name", "#loc": "location"},
            ExpressionAttributeValues=_to_dynamo(
                {
                    ":n": data.get("name", existing["name"]).strip(),
                    ":l": data.get("location", existing["location"]).strip(),
                    ":s": data.get("specialization", existing["specialization"]).strip(),
                    ":b": data.get("bio", existing["bio"]).strip(),
                    ":e": int(data.get("experience_years", existing["experience_years"])),
                    ":bp": float(data.get("base_price", existing["base_price"])),
                    ":f": bool(data.get("featured", existing["featured"])),
                    ":a": bool(data.get("is_available", existing["is_available"])),
                }
            ),
        )
        return self.get_photographer_by_id(photographer_id)

    def delete_photographer(self, photographer_id: str) -> bool:
        self.photographers_table.delete_item(Key={"photographer_id": photographer_id})
        return True

    def add_photographer_review(
        self, photographer_id: str, author: str, rating: int, comment: str
    ) -> dict | None:
        p = self.get_photographer_by_id(photographer_id)
        if not p:
            return None
        reviews = p.get("reviews", [])
        reviews.insert(
            0,
            {
                "author": author.strip(),
                "rating": max(1, min(5, int(rating))),
                "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "comment": comment.strip(),
            },
        )
        new_count = p.get("review_count", 0) + 1
        avg = round(((float(p.get("rating", 4.8)) * p.get("review_count", 0)) + int(rating)) / new_count, 1)
        self.photographers_table.update_item(
            Key={"photographer_id": photographer_id},
            UpdateExpression="SET reviews = :r, review_count = :rc, rating = :rt",
            ExpressionAttributeValues=_to_dynamo({":r": reviews, ":rc": new_count, ":rt": avg}),
        )
        return self.get_photographer_by_id(photographer_id)

    # ---------------- Availability ----------------
    def get_photographer_availability(
        self, photographer_id: str, start_date: str | None = None, days: int = 14
    ) -> list[dict]:
        base_date = (
            datetime.strptime(start_date, "%Y-%m-%d").date()
            if start_date
            else datetime.now(timezone.utc).date() + timedelta(days=1)
        )
        dates = [(base_date + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]

        av_items = self.availability_table.query(
            KeyConditionExpression=Key("photographer_id").eq(photographer_id)
        ).get("Items", [])
        slot_map = {
            (i.get("slot_date"), i.get("time_slot")): _from_dynamo(i) for i in av_items
        }

        bookings = self.bookings_table.query(
            IndexName="PhotographerBookingsIndex",
            KeyConditionExpression=Key("photographer_id").eq(photographer_id),
        ).get("Items", [])
        booked_map = {
            (b["event_date"], b["time_slot"]): b["booking_id"]
            for b in bookings
            if b.get("status") in ("Pending", "Confirmed")
        }

        calendar = []
        for d in dates:
            day_slots = []
            for ts in Config.STANDARD_TIME_SLOTS:
                booked_id = booked_map.get((d, ts))
                explicit = slot_map.get((d, ts))
                if booked_id:
                    available, reason = False, "Booked"
                elif explicit is not None:
                    available = bool(explicit.get("is_available", True))
                    reason = "Available" if available else "Blocked by Admin"
                else:
                    available, reason = True, "Available"
                day_slots.append(
                    {
                        "slot_date": d,
                        "time_slot": ts,
                        "is_available": available,
                        "booking_id": booked_id,
                        "reason": reason,
                    }
                )
            calendar.append({"date": d, "slots": day_slots})
        return calendar

    def is_slot_available(self, photographer_id: str, slot_date: str, time_slot: str) -> tuple[bool, str]:
        p = self.get_photographer_by_id(photographer_id)
        if not p:
            return False, "Photographer not found."
        if not p.get("is_available", True):
            return False, "This photographer is currently marked as unavailable."

        bookings = self.bookings_table.query(
            IndexName="PhotographerBookingsIndex",
            KeyConditionExpression=Key("photographer_id").eq(photographer_id),
        ).get("Items", [])
        for b in bookings:
            if (
                b.get("event_date") == slot_date
                and b.get("time_slot") == time_slot
                and b.get("status") in ("Pending", "Confirmed")
            ):
                return False, "This photographer already has an active reservation for that date and time slot."

        slot_key = f"{slot_date}#{time_slot}"
        av = self.availability_table.get_item(
            Key={"photographer_id": photographer_id, "slot_key": slot_key}
        ).get("Item")
        if av and not av.get("is_available", True):
            return False, "The selected date and time slot is unavailable."
        return True, "Available"

    def set_slot_availability(
        self, photographer_id: str, slot_date: str, time_slot: str, is_available: bool
    ) -> tuple[bool, str]:
        slot_key = f"{slot_date}#{time_slot}"
        item = {
            "availability_id": f"av-{uuid.uuid4().hex[:10]}",
            "photographer_id": photographer_id,
            "slot_key": slot_key,
            "slot_date": slot_date,
            "time_slot": time_slot,
            "is_available": bool(is_available),
            "updated_at": _utc_now_iso(),
        }
        self.availability_table.put_item(Item=_to_dynamo(item))
        return True, "Availability updated."

    # ---------------- Bookings ----------------
    def create_booking(self, booking_data: dict) -> dict:
        p = self.get_photographer_by_id(booking_data["photographer_id"])
        if not p:
            raise ValueError("Selected photographer does not exist.")
        ok, msg = self.is_slot_available(
            booking_data["photographer_id"],
            booking_data["event_date"],
            booking_data["time_slot"],
        )
        if not ok:
            raise ValueError(f"Duplicate booking prevented: {msg}")

        booking_id = f"bkg-{uuid.uuid4().hex[:8].upper()}"
        now = _utc_now_iso()
        record = {
            "booking_id": booking_id,
            "user_id": booking_data["user_id"],
            "user_name": booking_data["user_name"],
            "user_email": booking_data["user_email"],
            "user_phone": booking_data["user_phone"],
            "photographer_id": booking_data["photographer_id"],
            "photographer_name": p["name"],
            "event_type": booking_data["event_type"],
            "event_date": booking_data["event_date"],
            "time_slot": booking_data["time_slot"],
            "event_location": booking_data["event_location"].strip(),
            "package_name": booking_data["package_name"],
            "total_price": float(booking_data["total_price"]),
            "notes": booking_data.get("notes", "").strip(),
            "status": "Pending",
            "created_at": now,
            "updated_at": now,
        }
        slot_key = f"{record['event_date']}#{record['time_slot']}"

        try:
            self.client.transact_write_items(
                TransactItems=[
                    {
                        "Put": {
                            "TableName": Config.DYNAMODB_BOOKINGS_TABLE,
                            "Item": {
                                k: boto3.dynamodb.types.TypeSerializer().serialize(v)
                                for k, v in _to_dynamo(record).items()
                            },
                            "ConditionExpression": "attribute_not_exists(booking_id)",
                        }
                    },
                    {
                        "Put": {
                            "TableName": Config.DYNAMODB_AVAILABILITY_TABLE,
                            "Item": {
                                k: boto3.dynamodb.types.TypeSerializer().serialize(v)
                                for k, v in _to_dynamo(
                                    {
                                        "photographer_id": record["photographer_id"],
                                        "slot_key": slot_key,
                                        "slot_date": record["event_date"],
                                        "time_slot": record["time_slot"],
                                        "is_available": False,
                                        "booking_id": booking_id,
                                        "updated_at": now,
                                    }
                                ).items()
                            },
                            "ConditionExpression": "attribute_not_exists(booking_id) OR is_available = :true",
                            "ExpressionAttributeValues": {":true": {"BOOL": True}},
                        }
                    },
                ]
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "TransactionCanceledException":
                raise ValueError(
                    "Duplicate booking prevented: this time slot was just reserved."
                ) from exc
            raise
        return record

    def get_booking_by_id(self, booking_id: str) -> dict | None:
        item = self.bookings_table.get_item(Key={"booking_id": booking_id}).get("Item")
        return _from_dynamo(item) if item else None

    def list_bookings_by_user(self, user_id: str) -> list[dict]:
        resp = self.bookings_table.query(
            IndexName="UserBookingsIndex",
            KeyConditionExpression=Key("user_id").eq(user_id),
        )
        items = [_from_dynamo(i) for i in resp.get("Items", [])]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items

    def list_all_bookings(self, status_filter: str | None = None) -> list[dict]:
        if status_filter and status_filter != "All":
            resp = self.bookings_table.scan(FilterExpression=Attr("status").eq(status_filter))
        else:
            resp = self.bookings_table.scan()
        items = [_from_dynamo(i) for i in resp.get("Items", [])]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items

    def update_booking_status(self, booking_id: str, new_status: str) -> dict | None:
        if new_status not in Config.BOOKING_STATUSES:
            raise ValueError(f"Invalid booking status: {new_status}")
        existing = self.get_booking_by_id(booking_id)
        if not existing:
            return None
        now = _utc_now_iso()
        self.bookings_table.update_item(
            Key={"booking_id": booking_id},
            UpdateExpression="SET #st = :s, updated_at = :u",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":s": new_status, ":u": now},
        )
        slot_key = f"{existing['event_date']}#{existing['time_slot']}"
        if new_status == "Cancelled":
            self.availability_table.put_item(
                Item=_to_dynamo(
                    {
                        "photographer_id": existing["photographer_id"],
                        "slot_key": slot_key,
                        "slot_date": existing["event_date"],
                        "time_slot": existing["time_slot"],
                        "is_available": True,
                        "updated_at": now,
                    }
                )
            )
        return self.get_booking_by_id(booking_id)

    def cancel_booking(
        self, booking_id: str, requesting_user_id: str, is_admin: bool = False
    ) -> dict:
        existing = self.get_booking_by_id(booking_id)
        if not existing:
            raise ValueError("Booking not found.")
        if not is_admin and existing["user_id"] != requesting_user_id:
            raise PermissionError("You are not authorized to cancel this booking.")
        if existing["status"] == "Cancelled":
            raise ValueError("This booking is already cancelled.")
        return self.update_booking_status(booking_id, "Cancelled")

    def get_admin_stats(self) -> dict:
        users = self.list_users(role="client")
        photographers = self.list_photographers()
        bookings = self.list_all_bookings()
        return {
            "total_customers": len(users),
            "total_photographers": len(photographers),
            "total_bookings": len(bookings),
            "pending_bookings": sum(1 for b in bookings if b.get("status") == "Pending"),
            "confirmed_bookings": sum(1 for b in bookings if b.get("status") == "Confirmed"),
            "completed_bookings": sum(1 for b in bookings if b.get("status") == "Completed"),
            "cancelled_bookings": sum(1 for b in bookings if b.get("status") == "Cancelled"),
            "total_revenue": sum(
                float(b.get("total_price", 0))
                for b in bookings
                if b.get("status") in ("Confirmed", "Completed")
            ),
        }

    def record_notification(self, record: dict) -> None:
        self._local_notifications.insert(0, record)
        self._local_notifications = self._local_notifications[:50]

    def list_notifications(self, limit: int = 20) -> list[dict]:
        return self._local_notifications[:limit]

    def save_contact_message(self, data: dict) -> dict:
        record = {
            "message_id": f"msg-{uuid.uuid4().hex[:8]}",
            "name": data["name"].strip(),
            "email": data["email"].strip(),
            "subject": data["subject"].strip(),
            "message": data["message"].strip(),
            "created_at": _utc_now_iso(),
        }
        self._local_contacts.insert(0, record)
        return record

    def list_contact_messages(self, limit: int = 20) -> list[dict]:
        return self._local_contacts[:limit]


def get_database_service():
    """Factory returning the configured database backend (SQLite or DynamoDB)."""
    if Config.is_aws_mode():
        backend = DynamoDBBackend()
        backend.ensure_dynamodb_tables()
        return backend
    return SQLiteBackend()
