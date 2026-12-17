"""
SQLite schema definition, connection management, and realistic sample dataset
for CaptureMoments LOCAL mode (and initial DynamoDB seeding).
"""

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from werkzeug.security import generate_password_hash
from config import Config


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_sqlite_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Create a SQLite connection with Row factory and foreign keys enabled."""
    target_path = db_path or Config.SQLITE_DB_PATH
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    conn = sqlite3.connect(target_path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_sqlite_db(db_path: str | None = None) -> None:
    """Initialize SQLite tables if they do not exist and seed initial records if empty."""
    conn = get_sqlite_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                phone TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'client',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS photographers (
                photographer_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                location TEXT NOT NULL,
                specialization TEXT NOT NULL,
                bio TEXT NOT NULL,
                experience_years INTEGER NOT NULL,
                rating REAL NOT NULL DEFAULT 4.8,
                review_count INTEGER NOT NULL DEFAULT 0,
                base_price REAL NOT NULL,
                profile_image TEXT NOT NULL,
                portfolio_images TEXT NOT NULL,
                packages TEXT NOT NULL,
                reviews TEXT NOT NULL,
                featured INTEGER NOT NULL DEFAULT 0,
                is_available INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS availability (
                availability_id TEXT PRIMARY KEY,
                photographer_id TEXT NOT NULL,
                slot_date TEXT NOT NULL,
                time_slot TEXT NOT NULL,
                is_available INTEGER NOT NULL DEFAULT 1,
                booking_id TEXT,
                updated_at TEXT NOT NULL,
                UNIQUE (photographer_id, slot_date, time_slot),
                FOREIGN KEY (photographer_id) REFERENCES photographers(photographer_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS bookings (
                booking_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                user_name TEXT NOT NULL,
                user_email TEXT NOT NULL,
                user_phone TEXT NOT NULL,
                photographer_id TEXT NOT NULL,
                photographer_name TEXT NOT NULL,
                event_type TEXT NOT NULL,
                event_date TEXT NOT NULL,
                time_slot TEXT NOT NULL,
                event_location TEXT NOT NULL,
                package_name TEXT NOT NULL,
                total_price REAL NOT NULL,
                notes TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
                FOREIGN KEY (photographer_id) REFERENCES photographers(photographer_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS notifications (
                notification_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                recipient_email TEXT NOT NULL,
                subject TEXT NOT NULL,
                message TEXT NOT NULL,
                booking_id TEXT,
                delivery_mode TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS contact_messages (
                message_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                subject TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
            CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id);
            CREATE INDEX IF NOT EXISTS idx_bookings_photographer_slot ON bookings(photographer_id, event_date, time_slot);
            CREATE INDEX IF NOT EXISTS idx_availability_photographer_date ON availability(photographer_id, slot_date);
            """
        )
        conn.commit()
        _seed_sqlite_if_empty(conn)
    finally:
        conn.close()


def _seed_sqlite_if_empty(conn: sqlite3.Connection) -> None:
    """Populate realistic sample users, 18 photographers, availability, and sample bookings once."""
    user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if user_count == 0:
        for user in get_default_users():
            conn.execute(
                """
                INSERT INTO users (user_id, full_name, email, phone, password_hash, role, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user["user_id"],
                    user["full_name"],
                    user["email"],
                    user["phone"],
                    user["password_hash"],
                    user["role"],
                    1 if user["is_active"] else 0,
                    user["created_at"],
                    user["updated_at"],
                ),
            )

    photog_count = conn.execute("SELECT COUNT(*) FROM photographers").fetchone()[0]
    if photog_count == 0:
        photogs = get_sample_photographers()
        conn.executemany(
            """
            INSERT INTO photographers (
                photographer_id, name, location, specialization, bio, experience_years,
                rating, review_count, base_price, profile_image, portfolio_images,
                packages, reviews, featured, is_available, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    p["photographer_id"],
                    p["name"],
                    p["location"],
                    p["specialization"],
                    p["bio"],
                    p["experience_years"],
                    p["rating"],
                    p["review_count"],
                    p["base_price"],
                    p["profile_image"],
                    json.dumps(p["portfolio_images"]),
                    json.dumps(p["packages"]),
                    json.dumps(p["reviews"]),
                    1 if p["featured"] else 0,
                    1 if p["is_available"] else 0,
                    p["created_at"],
                )
                for p in photogs
            ],
        )

        av_slots = get_sample_availability()
        conn.executemany(
            """
            INSERT OR IGNORE INTO availability (
                availability_id, photographer_id, slot_date, time_slot, is_available, booking_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    slot["availability_id"],
                    slot["photographer_id"],
                    slot["slot_date"],
                    slot["time_slot"],
                    1 if slot["is_available"] else 0,
                    slot["booking_id"],
                    slot["updated_at"],
                )
                for slot in av_slots
            ],
        )

    booking_count = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
    if booking_count == 0:
        for b in get_sample_bookings():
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
                    b["booking_id"],
                    b["user_id"],
                    b["user_name"],
                    b["user_email"],
                    b["user_phone"],
                    b["photographer_id"],
                    b["photographer_name"],
                    b["event_type"],
                    b["event_date"],
                    b["time_slot"],
                    b["event_location"],
                    b["package_name"],
                    b["total_price"],
                    b["notes"],
                    b["status"],
                    b["created_at"],
                    b["updated_at"],
                ),
            )
            if b["status"] in ("Pending", "Confirmed"):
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
                        f"av-{b['photographer_id']}-{b['event_date']}-{b['time_slot'][:2]}",
                        b["photographer_id"],
                        b["event_date"],
                        b["time_slot"],
                        b["booking_id"],
                        b["updated_at"],
                    ),
                )

    conn.commit()


def get_default_users() -> list[dict]:
    now = _utc_now_iso()
    return [
        {
            "user_id": "usr-admin-001",
            "full_name": "Venkateswara Rao (Admin)",
            "email": "admin@capturemoments.com",
            "phone": "+91 98480 44200",
            "password_hash": generate_password_hash("Admin@123"),
            "role": "admin",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        },
        {
            "user_id": "usr-client-001",
            "full_name": "Lakshmi Prasanna",
            "email": "client@capturemoments.com",
            "phone": "+91 98480 11223",
            "password_hash": generate_password_hash("Client@123"),
            "role": "client",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        },
        {
            "user_id": "usr-client-002",
            "full_name": "Sai Kiran Reddy",
            "email": "saikiran.reddy@example.com",
            "phone": "+91 98480 22334",
            "password_hash": generate_password_hash("Client@123"),
            "role": "client",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        },
        {
            "user_id": "usr-client-003",
            "full_name": "Anusha Chowdary",
            "email": "anusha.chowdary@example.com",
            "phone": "+91 98480 33445",
            "password_hash": generate_password_hash("Client@123"),
            "role": "client",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        },
        {
            "user_id": "usr-client-004",
            "full_name": "Srinivasa Murthy",
            "email": "srinivasa.murthy@example.com",
            "phone": "+91 98480 55667",
            "password_hash": generate_password_hash("Client@123"),
            "role": "client",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        },
        {
            "user_id": "usr-client-005",
            "full_name": "Harika Devi Naidu",
            "email": "harika.naidu@example.com",
            "phone": "+91 98480 77889",
            "password_hash": generate_password_hash("Client@123"),
            "role": "client",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        },
    ]


def _price_for_rating(rating: float) -> int:
    """Calculate base price from rating (4.5 -> 255,000; +10,000 per +0.1; 5.0 -> 300,000)."""
    steps = int(round((rating - 4.5) * 10))
    return min(300000, max(255000, 255000 + steps * 10000))


def _build_packages(base_price: int, spec: str) -> list[dict]:
    if spec == "Architecture":
        return [
            {
                "name": "Standard Property Shoot",
                "price": base_price,
                "duration_hours": 4,
                "deliverables": "45 Tilt-Shift Interior & Exterior Stills + Color Correction",
                "description": "Precision daylight architectural coverage for homes, villas, interiors, and commercial offices.",
            },
            {
                "name": "Twilight & Tilt-Shift Pro",
                "price": base_price + 85000,
                "duration_hours": 8,
                "deliverables": "95 HDR + Dusk Blue-Hour Stills + Elevation Framing + Priority Delivery",
                "description": "Full daylight-to-twilight architectural production with balanced interior lighting and hero elevations.",
            },
            {
                "name": "Full Estate & Heritage Production",
                "price": base_price + 180000,
                "duration_hours": 16,
                "deliverables": "200+ Architectural Stills + Multi-Wing Coverage + Archival Coffee-Table Book",
                "description": "Two-day flagship documentation for resorts, heritage mandapams, temples, and luxury real estate developments.",
            },
        ]

    return [
        {
            "name": "Essential Session",
            "price": base_price,
            "duration_hours": 2,
            "deliverables": "35 High-Res Edited Photos + Online Gallery",
            "description": f"Ideal for focused {spec.lower()} coverage with full color grading and digital delivery within 5 days.",
        },
        {
            "name": "Signature Collection",
            "price": int(base_price * 1.4),
            "duration_hours": 5,
            "deliverables": "90 High-Res Edited Photos + Print Release + Priority Delivery",
            "description": f"Comprehensive {spec.lower()} storytelling package including multiple setups, retouching, and sneak peeks in 48 hours.",
        },
        {
            "name": "Luxury Full-Day",
            "price": int(base_price * 2.0),
            "duration_hours": 9,
            "deliverables": "220+ Edited Photos + Fine-Art Album + Second Assistant",
            "description": f"Full-day flagship {spec.lower()} production with archival prints, heirloom album design, and dedicated creative direction.",
        },
    ]


def get_sample_photographers() -> list[dict]:
    now = _utc_now_iso()
    specs = [
        (
            "pht-001", "Aarav Reddy", "Hyderabad, TG", "Wedding", 9, 5.0, 148, 300000, True,
            "wedding.png", ["wedding.png", "hero.png", "portrait.png"],
            "Senior AP & Telangana traditional wedding specialist capturing Telugu Muhurtham, Mangalasnanam, Pellikoduku rituals, and royal Jubilee Hills celebrations in classic Panchekattu and silk attire.",
            [
                {"author": "Sneha & Karthik", "rating": 5, "date": "2026-10-14", "comment": "Aarav captured every Telugu wedding ritual and Pellikoduku custom with timeless grace."},
                {"author": "Divya Rao", "rating": 5, "date": "2026-09-02", "comment": "Worth every rupee! His eye for golden-hour Muhurtham light is unmatched."},
            ],
        ),
        (
            "pht-002", "Rohan Naidu", "Kadapa, AP", "Portrait", 7, 4.9, 112, 295000, True,
            "portrait.png", ["portrait.png", "commercial.png", "hero.png"],
            "Professional Kadapa portrait & Rayalaseema heritage specialist known for traditional Panchekattu, silk kurta, and classical studio lighting with executive precision.",
            [
                {"author": "Prakash Varma", "rating": 5, "date": "2026-11-01", "comment": "Rohan directed every traditional and executive portrait with confidence."},
                {"author": "Anitha Reddy", "rating": 5, "date": "2026-08-19", "comment": "Super clean lighting and rapid turnaround in Kadapa."},
            ],
        ),
        (
            "pht-003", "Karthik Varma", "Visakhapatnam (Vizag), AP", "Commercial", 11, 4.8, 94, 285000, True,
            "commercial.png", ["commercial.png", "architecture.png", "portrait.png"],
            "Commercial handloom, Pochampally/Dharmavaram silk, hospitality, and luxury brand photographer partnering with Andhra & Telangana heritage houses across Vizag.",
            [
                {"author": "Bayview Hospitality", "rating": 5, "date": "2026-10-22", "comment": "Delivered crisp brand and silk handloom campaign shots immediately."},
                {"author": "Sora Interiors Vizag", "rating": 5, "date": "2026-09-11", "comment": "Punctual, methodical, and deeply collaborative."},
            ],
        ),
        (
            "pht-004", "Arjun Sharma", "Vijayawada, AP", "Fashion", 6, 4.9, 86, 295000, True,
            "fashion.png", ["fashion.png", "portrait.png", "hero.png"],
            "AP & Telangana ethnic couture and editorial fashion photographer blending Kalamkari, Gadwal silk, and contemporary lookbooks across Vijayawada and Hyderabad.",
            [
                {"author": "Verve Boutique", "rating": 5, "date": "2026-10-05", "comment": "Arjun brought our festive Telugu silk collection to life with incredible composition."},
                {"author": "Kiranmai K.", "rating": 5, "date": "2026-07-28", "comment": "Creative direction was seamless from moodboard to final selects."},
            ],
        ),
        (
            "pht-005", "Suresh Chowdary", "Tirupati, AP", "Wildlife & Nature", 12, 4.8, 77, 285000, True,
            "nature.png", ["nature.png", "hero.png", "wedding.png"],
            "Eastern Ghats, Tirumala hills, and Araku Valley outdoor specialist capturing traditional pre-wedding customs amidst misty coastal and forest landscapes.",
            [
                {"author": "Meghna & Sai", "rating": 5, "date": "2026-09-30", "comment": "Trekked at sunrise with us and delivered breathtaking photos."},
                {"author": "Deccan Trail Journal", "rating": 5, "date": "2026-08-14", "comment": "Master of atmospheric outdoor lighting."},
            ],
        ),
        (
            "pht-006", "Nikhil Goud", "Warangal, TG", "Event", 8, 4.7, 131, 275000, True,
            "event.png", ["event.png", "wedding.png", "fashion.png"],
            "Telangana cultural festivals, Bathukamma/Bonalu celebrations, corporate summits, and grand milestone event photographer across Warangal and Hyderabad.",
            [
                {"author": "Kakatiya Tech Summit", "rating": 5, "date": "2026-11-12", "comment": "Nikhil captured every keynote speaker and traditional cultural performance effortlessly."},
                {"author": "Mahesh Babu R.", "rating": 5, "date": "2026-09-18", "comment": "Fast gallery delivery the very next morning!"},
            ],
        ),
        (
            "pht-007", "Vikramaditya Rao", "Guntur, AP", "Architecture", 10, 4.8, 64, 285000, False,
            "architecture.png", ["architecture.png", "commercial.png", "nature.png"],
            "Heritage mandapam, temple architecture, and luxury villa photographer using tilt-shift precision across Guntur, Amaravati, and Vijayawada.",
            [
                {"author": "Capital Skyline Realty", "rating": 5, "date": "2026-10-08", "comment": "Every interior line and traditional courtyard detail is razor-sharp."},
            ],
        ),
        (
            "pht-008", "Kiran Siddharth", "Hyderabad, TG", "Maternity & Family", 5, 4.9, 103, 295000, False,
            "family.png", ["family.png", "wedding.png", "portrait.png"],
            "Hyderabad specialist in Seemantham, Cradle Ceremony (Barasala), Langa Voni, and golden-hour multi-generation family storytelling.",
            [
                {"author": "The Kulkarni Family", "rating": 5, "date": "2026-10-25", "comment": "Kiran captured our baby's naming ceremony customs with warmth and zero stress."},
            ],
        ),
        (
            "pht-009", "Tarun Tej", "Kurnool, AP", "Wedding", 8, 4.7, 89, 275000, False,
            "wedding.png", ["wedding.png", "event.png", "portrait.png"],
            "Documentary-style Rayalaseema wedding and Kalyanam photographer in Kurnool known for authentic Pellikuthuru, Jeelakarra-Bellam, and reception coverage.",
            [
                {"author": "Sowmya & Teja", "rating": 5, "date": "2026-09-21", "comment": "Tarun did not miss a single Telugu wedding custom or family blessing."},
            ],
        ),
        (
            "pht-010", "Siddharth Menon", "Tirupati, AP", "Portrait", 6, 4.6, 71, 265000, False,
            "portrait.png", ["portrait.png", "nature.png", "fashion.png"],
            "Classical Kuchipudi portraitist, traditional silk attire editorialist, and executive branding photographer serving Tirupati and Chittoor.",
            [
                {"author": "Aravind Krishna", "rating": 5, "date": "2026-08-12", "comment": "Loved the classical tones Siddharth achieved."},
            ],
        ),
        (
            "pht-011", "Varun Deshmukh", "Visakhapatnam (Vizag), AP", "Fashion", 9, 5.0, 118, 300000, False,
            "fashion.png", ["fashion.png", "commercial.png", "portrait.png"],
            "Coastal Vizag editorial and traditional Uppada & Dharmavaram silk designer lookbook photographer working along Rushikonda and studio sets.",
            [
                {"author": "Coastline Atelier", "rating": 5, "date": "2026-10-19", "comment": "Consistent silk color accuracy and effortless on-set direction."},
            ],
        ),
        (
            "pht-012", "Harshavardhan Reddy", "Kadapa, AP", "Maternity & Family", 7, 4.8, 92, 285000, False,
            "family.png", ["family.png", "portrait.png", "nature.png"],
            "Kadapa traditional family customs photographer specializing in Half-Saree (Langa Voni), Dhoti ceremonies, Annaprasana, and joint-family portraits.",
            [
                {"author": "Srinivas & Lakshmi", "rating": 5, "date": "2026-09-14", "comment": "Our framed Langa Voni and family ceremony gallery looks timeless."},
            ],
        ),
        (
            "pht-013", "Rajeshwar Kulkarni", "Rajahmundry, AP", "Architecture", 8, 4.6, 58, 265000, False,
            "architecture.png", ["architecture.png", "nature.png", "commercial.png"],
            "Godavari heritage homes, riverfront resorts, and traditional courtyard architecture photographer across Rajahmundry and East Godavari.",
            [
                {"author": "Godavari Resorts", "rating": 5, "date": "2026-10-03", "comment": "Captures riverfront twilight and Konaseema heritage like nobody else."},
            ],
        ),
        (
            "pht-014", "Gaurav Chaitanya", "Nellore, AP", "Event", 6, 4.7, 84, 275000, False,
            "event.png", ["event.png", "portrait.png", "fashion.png"],
            "Sangeet, Mehendi, Ugadi/Sankranti cultural galas, and convention photographer capturing dynamic lighting across Nellore.",
            [
                {"author": "Nellore Trade Expo", "rating": 5, "date": "2026-11-04", "comment": "Crisp low-light shots without intrusive flash."},
            ],
        ),
        (
            "pht-015", "Anirudh Bhat", "Hyderabad, TG", "Commercial", 14, 5.0, 156, 300000, False,
            "commercial.png", ["commercial.png", "architecture.png", "fashion.png"],
            "Senior Hyderabad commercial, bridal jewellery, and culinary photographer producing luxury campaign imagery for Nizami & Telugu heritage brands.",
            [
                {"author": "Dakshin Jewels", "rating": 5, "date": "2026-10-29", "comment": "Every gold bridal piece looked museum-grade and editorial."},
            ],
        ),
        (
            "pht-016", "Subramanyam Nair", "Kakinada, AP", "Wildlife & Nature", 7, 4.5, 63, 255000, False,
            "nature.png", ["nature.png", "family.png", "wedding.png"],
            "Coastal wildlife, Coringa mangrove conservation, and outdoor traditional couple session photographer based in Kakinada.",
            [
                {"author": "Coringa Eco Tours", "rating": 5, "date": "2026-08-27", "comment": "Authentic outdoor storytelling with zero artificial staging."},
            ],
        ),
        (
            "pht-017", "Mahesh Babu Yadav", "Karimnagar, TG", "Wedding", 10, 4.9, 127, 295000, False,
            "wedding.png", ["wedding.png", "hero.png", "family.png"],
            "Telangana wedding & custom ritual specialist capturing Haldi, Edurukolu, Talambralu, and grand reception celebrations across Karimnagar.",
            [
                {"author": "Keerthi & Pranay", "rating": 5, "date": "2026-10-11", "comment": "Mahesh's candid Talambralu edits gave our wedding celebrations pure magic."},
            ],
        ),
        (
            "pht-018", "Pranav Sharma", "Nizamabad, TG", "Portrait", 5, 4.5, 69, 255000, False,
            "portrait.png", ["portrait.png", "event.png", "family.png"],
            "Traditional attire, Panchekattu, silk saree cultural portraits, and founder headshot photographer in Nizamabad.",
            [
                {"author": "Neha Gupta", "rating": 5, "date": "2026-11-09", "comment": "Pranav guided everything smoothly and delivered galleries in 72 hours."},
            ],
        ),
    ]

    result = [
        {
            "photographer_id": "pht-vip-001",
            "name": "Srikanth (VIP)",
            "location": "Kadapa & Hyderabad, AP / TG",
            "specialization": "Both (Photography & Architecture)",
            "bio": "Exclusive Personal Special Dual-Talent Master in BOTH Luxury Photography (Weddings, Portraits, Cultural Customs) AND Architectural/Heritage Photography. Charges ₹5,00,000 per 1 Hour for elite bespoke productions across Andhra Pradesh & Telangana.",
            "experience_years": 15,
            "rating": 5.0,
            "review_count": 250,
            "base_price": 500000,
            "profile_image": "/static/images/special_vip_suit.jpg",
            "portfolio_images": [
                "/static/images/special_vip_suit.jpg",
                "/static/images/special_vip.jpg",
                "/static/images/real/hero.jpg",
                "/static/images/real/architecture.jpg",
            ],
            "packages": [
                {
                    "name": "1 Hour VIP Dual Session",
                    "price": 500000,
                    "duration_hours": 1,
                    "deliverables": "50 Master Edited Photos (Photography + Architecture) + Express 24h Delivery",
                    "description": "Personal 1-hour exclusive session combining luxury portrait/ceremony photography and architectural framing at ₹5,00,000/hr.",
                },
                {
                    "name": "2 Hours Royal Dual Session",
                    "price": 1000000,
                    "duration_hours": 2,
                    "deliverables": "110 Master Edits + Twilight Architecture + Priority Raw Access",
                    "description": "Two-hour dual mastery booking for high-profile ceremonies and luxury villas/mandapams.",
                },
                {
                    "name": "4 Hours Grand Master Production",
                    "price": 2000000,
                    "duration_hours": 4,
                    "deliverables": "250+ Master Edits + Architectural Elevation Pack + Heirloom Fine-Art Book",
                    "description": "Flagship 4-hour full dual-talent production across any AP or Telangana destination.",
                },
            ],
            "reviews": [
                {
                    "author": "Srikanth & Kavitha Reddy",
                    "rating": 5,
                    "date": "2026-11-18",
                    "comment": "Booked Srikanth (VIP) for both our Jubilee Hills villa architecture and bridal Muhurtham portraits. Extraordinary dual talent!",
                }
            ],
            "featured": True,
            "is_available": True,
            "created_at": now,
        }
    ]
    for pid, name, loc, spec, exp, rating, rcount, price, featured, img, gallery, bio, reviews in specs:
        result.append(
            {
                "photographer_id": pid,
                "name": name,
                "location": loc,
                "specialization": spec,
                "bio": bio,
                "experience_years": exp,
                "rating": rating,
                "review_count": rcount,
                "base_price": price,
                "profile_image": f"/static/images/real/{img.replace('.png', '.jpg')}",
                "portfolio_images": [f"/static/images/real/{g.replace('.png', '.jpg')}" for g in gallery],
                "packages": _build_packages(price, spec),
                "reviews": reviews,
                "featured": featured,
                "is_available": True,
                "created_at": now,
            }
        )

    # Generate 82 additional curated male profiles (pht-019 to pht-100) for a 100-photographer men-only roster
    first_names = [
        "Vivaan", "Aditya", "Rohan", "Kabir", "Karan", "Dev", "Vikram", "Ishaan",
        "Rahul", "Varun", "Manav", "Yash", "Rishi", "Kunal", "Samar", "Anirudh",
        "Tarun", "Nitin", "Abhishek", "Deepak", "Suresh", "Rajesh", "Karthik", "Vikas",
        "Aman", "Akash", "Mohit", "Mayank", "Sahil", "Raghav", "Tushar", "Ayush",
        "Dhruv", "Lakshay", "Piyush", "Sameer", "Omkar", "Naman", "Tejas", "Shubham",
        "Hrithik", "Mihir",
    ]
    last_names = [
        "Mehta", "Kapoor", "Nair", "Iyer", "Deshmukh", "Verma", "Joshi", "Rao",
        "Kulkarni", "Malhotra", "Bhat", "Chatterjee", "Sen", "Reddy", "Menon", "Agarwal",
        "Bansal", "Chopra", "Gill", "Pillai", "Subramanian", "Patwardhan",
    ]
    cities = [
        "Kadapa, AP", "Hyderabad, TG", "Visakhapatnam (Vizag), AP", "Tirupati, AP",
        "Vijayawada, AP", "Guntur, AP", "Warangal, TG", "Kurnool, AP",
        "Nellore, AP", "Rajahmundry, AP", "Kakinada, AP", "Anantapur, AP",
        "Karimnagar, TG", "Nizamabad, TG", "Khammam, TG", "Ongole, AP",
        "Chittoor, AP", "Nalgonda, TG", "Eluru, AP", "Srikakulam, AP",
        "Machilipatnam, AP", "Mahbubnagar, TG", "Siddipet, TG", "Adilabad, TG",
    ]
    spec_asset_map = {
        "Wedding": ("wedding.jpg", ["wedding.jpg", "hero.jpg", "fashion.jpg"]),
        "Portrait": ("portrait.jpg", ["portrait.jpg", "fashion.jpg", "hero.jpg"]),
        "Commercial": ("commercial.jpg", ["commercial.jpg", "architecture.jpg", "portrait.jpg"]),
        "Fashion": ("fashion.jpg", ["fashion.jpg", "portrait.jpg", "commercial.jpg"]),
        "Event": ("event.jpg", ["event.jpg", "wedding.jpg", "ladies.jpg"]),
        "Wildlife & Nature": ("nature.jpg", ["nature.jpg", "beach.jpg", "architecture2.jpg"]),
        "Architecture": ("architecture.jpg", ["architecture.jpg", "architecture2.jpg", "commercial.jpg"]),
        "Maternity & Family": ("family.jpg", ["family.jpg", "ladies.jpg", "wedding.jpg"]),
        "Beach Shoot": ("beach.jpg", ["beach.jpg", "nature.jpg", "wedding.jpg"]),
        "Ladies Special": ("ladies.jpg", ["ladies.jpg", "fashion.jpg", "wedding.jpg"]),
    }
    # 82 slots so total across all 100 photographers has 30 Architecture + balanced other categories including Beach Shoot & Ladies Special
    remaining_specs = (
        ["Architecture"] * 28
        + ["Wedding"] * 5
        + ["Portrait"] * 5
        + ["Commercial"] * 6
        + ["Fashion"] * 6
        + ["Event"] * 6
        + ["Wildlife & Nature"] * 6
        + ["Maternity & Family"] * 6
        + ["Beach Shoot"] * 7
        + ["Ladies Special"] * 7
    )
    bio_templates = [
        "Professional AP & Telangana {spec} specialist in {city}, skilled in Telugu Muhurtham, Panchekattu, and traditional ceremony customs.",
        "Senior {spec} photographer based in {city}, delivering editorial coverage for Langa Voni, Mangalasnanam, Sangeet, and luxury heritage events.",
        "Experienced {spec} artist in {city} crafting refined imagery for South Indian silk attire, cultural rituals, and modern studio productions.",
        "Dedicated {spec} professional in {city} trusted across Andhra Pradesh & Telangana for traditional customs, family ceremonies, and brand shoots.",
    ]
    arch_bio_templates = [
        "Senior AP & Telangana architectural photographer in {city}, specializing in traditional mandapams, heritage courtyards, and luxury villas.",
        "Tilt-shift architecture specialist in {city} capturing Dravidian temple stonework, Kakatiya heritage structures, and modern interiors.",
        "Architectural and twilight interior photographer based in {city}, delivering editorial visuals for resorts, estates, and cultural landmarks.",
    ]
    beach_bio_templates = [
        "Coastal and sunrise beach shoot specialist from {city}, capturing golden-hour waves, pre-wedding silhouettes, and coastal resort stories along Vizag & AP beaches.",
        "Experienced beach photography artist in {city} crafting breezy sunset portraits, couple shoots, and traditional silk attire against scenic Bay of Bengal shores.",
    ]
    ladies_bio_templates = [
        "Dedicated ladies special photographer in {city}, specializing in Bridal Pellikuthuru, Half-Saree (Langa Voni), Mehendi, Seemantham, and silk saree editorial portraits.",
        "Senior women's ceremony & bridal portrait artist in {city} capturing Sangeet, Haldi, classical Kuchipudi styling, and family celebrations with utmost care.",
    ]
    review_authors = ["Anjali & Rohan", "Telangana Silks House", "Kiran Reddy", "Neha & Kabir", "Rayalaseema Heritage", "Sonal Verma"]
    ratings_pool = [4.5, 4.6, 4.7, 4.8, 4.9, 5.0]

    for idx in range(19, 101):
        pid = f"pht-{idx:03d}"
        offset = idx - 19
        fn = first_names[offset % len(first_names)]
        ln = last_names[(offset // len(first_names) + offset) % len(last_names)]
        city = cities[(idx * 3) % len(cities)]
        spec = remaining_specs[offset]
        img_svg, gallery_svgs = spec_asset_map[spec]
        exp = 5 + (idx % 10)
        rating = ratings_pool[offset % len(ratings_pool)]
        rcount = 42 + ((idx * 11) % 140)
        price = _price_for_rating(rating)
        city_short = city.split(",")[0]
        if spec == "Architecture":
            bio = arch_bio_templates[idx % len(arch_bio_templates)].format(city=city_short)
        elif spec == "Beach Shoot":
            bio = beach_bio_templates[idx % len(beach_bio_templates)].format(city=city_short)
        elif spec == "Ladies Special":
            bio = ladies_bio_templates[idx % len(ladies_bio_templates)].format(city=city_short)
        else:
            bio = bio_templates[idx % len(bio_templates)].format(spec=spec.lower(), city=city_short)
        rev_author = review_authors[idx % len(review_authors)]
        result.append(
            {
                "photographer_id": pid,
                "name": f"{fn} {ln}",
                "location": city,
                "specialization": spec,
                "bio": bio,
                "experience_years": exp,
                "rating": rating,
                "review_count": rcount,
                "base_price": price,
                "profile_image": f"/static/images/real/{img_svg}",
                "portfolio_images": [f"/static/images/real/{g}" for g in gallery_svgs],
                "packages": _build_packages(price, spec),
                "reviews": [
                    {
                        "author": rev_author,
                        "rating": 5,
                        "date": "2026-10-18",
                        "comment": f"Wonderful {spec.lower()} session with {fn}! Very punctual and delivered stunning high-res edits.",
                    }
                ],
                "featured": False,
                "is_available": True,
                "created_at": now,
            }
        )
    return result


def get_sample_availability() -> list[dict]:
    """Generate clean availability slots for the next 14 days for all 100 photographers."""
    now = _utc_now_iso()
    today = datetime.now(timezone.utc).date()
    slots = []
    photographer_ids = ["pht-vip-001"] + [f"pht-{i:03d}" for i in range(1, 101)]
    for day_offset in range(1, 15):
        slot_date = (today + timedelta(days=day_offset)).strftime("%Y-%m-%d")
        for pid in photographer_ids:
            for idx, time_slot in enumerate(Config.STANDARD_TIME_SLOTS):
                slots.append(
                    {
                        "availability_id": f"av-{pid}-{slot_date}-{idx+1}",
                        "photographer_id": pid,
                        "slot_date": slot_date,
                        "time_slot": time_slot,
                        "is_available": True,
                        "booking_id": None,
                        "updated_at": now,
                    }
                )
    return slots


def get_sample_bookings() -> list[dict]:
    """Generate realistic sample bookings across statuses so dashboards have live data."""
    now = _utc_now_iso()
    today = datetime.now(timezone.utc).date()
    d1 = (today + timedelta(days=3)).strftime("%Y-%m-%d")
    d2 = (today + timedelta(days=6)).strftime("%Y-%m-%d")
    d3 = (today + timedelta(days=10)).strftime("%Y-%m-%d")
    d_past = (today - timedelta(days=12)).strftime("%Y-%m-%d")

    return [
        {
            "booking_id": "bkg-1001",
            "user_id": "usr-client-001",
            "user_name": "Lakshmi Prasanna",
            "user_email": "client@capturemoments.com",
            "user_phone": "+91 98480 11223",
            "photographer_id": "pht-001",
            "photographer_name": "Aarav Reddy",
            "event_type": "Wedding",
            "event_date": d2,
            "time_slot": "01:00 PM - 04:00 PM",
            "event_location": "Taj Falaknuma Lawns, Hyderabad, TG",
            "package_name": "Signature Collection",
            "total_price": 420000.0,
            "notes": "Golden hour Telugu Muhurtham couple portraits.",
            "status": "Confirmed",
            "created_at": now,
            "updated_at": now,
        },
        {
            "booking_id": "bkg-1002",
            "user_id": "usr-client-001",
            "user_name": "Lakshmi Prasanna",
            "user_email": "client@capturemoments.com",
            "user_phone": "+91 98480 11223",
            "photographer_id": "pht-002",
            "photographer_name": "Rohan Naidu",
            "event_type": "Portrait",
            "event_date": d1,
            "time_slot": "09:00 AM - 12:00 PM",
            "event_location": "Seven Roads Studio, Kadapa, AP",
            "package_name": "Essential Session",
            "total_price": 295000.0,
            "notes": "Traditional Panchekattu & silk family portraits.",
            "status": "Pending",
            "created_at": now,
            "updated_at": now,
        },
        {
            "booking_id": "bkg-1003",
            "user_id": "usr-client-002",
            "user_name": "Sai Kiran Reddy",
            "user_email": "saikiran.reddy@example.com",
            "user_phone": "+91 98480 22334",
            "photographer_id": "pht-003",
            "photographer_name": "Karthik Varma",
            "event_type": "Commercial",
            "event_date": d3,
            "time_slot": "09:00 AM - 12:00 PM",
            "event_location": "Beach Road Convention Centre, Visakhapatnam, AP",
            "package_name": "Luxury Full-Day",
            "total_price": 570000.0,
            "notes": "Handloom & hospitality campaign shoot.",
            "status": "Pending",
            "created_at": now,
            "updated_at": now,
        },
        {
            "booking_id": "bkg-1004",
            "user_id": "usr-client-003",
            "user_name": "Anusha Chowdary",
            "user_email": "anusha.chowdary@example.com",
            "user_phone": "+91 98480 33445",
            "photographer_id": "pht-004",
            "photographer_name": "Arjun Sharma",
            "event_type": "Fashion",
            "event_date": d_past,
            "time_slot": "05:00 PM - 08:00 PM",
            "event_location": "MG Road Fashion Gallery, Vijayawada, AP",
            "package_name": "Signature Collection",
            "total_price": 413000.0,
            "notes": "Gadwal & Kalamkari evening lookbook.",
            "status": "Completed",
            "created_at": now,
            "updated_at": now,
        },
        {
            "booking_id": "bkg-1005",
            "user_id": "usr-client-004",
            "user_name": "Srinivasa Murthy",
            "user_email": "srinivasa.murthy@example.com",
            "user_phone": "+91 98480 55667",
            "photographer_id": "pht-007",
            "photographer_name": "Vikramaditya Rao",
            "event_type": "Residential Villa & Home",
            "event_date": d3,
            "time_slot": "05:00 PM - 08:00 PM",
            "event_location": "Brundavan Gardens Luxury Villa, Guntur, AP",
            "package_name": "Twilight & Tilt-Shift Pro",
            "total_price": 370000.0,
            "notes": "[Architecture | UPI | 30% Advance ₹1,11,000] Dusk blue-hour exterior & courtyard framing.",
            "status": "Confirmed",
            "created_at": now,
            "updated_at": now,
        },
        {
            "booking_id": "bkg-1006",
            "user_id": "usr-client-005",
            "user_name": "Harika Devi Naidu",
            "user_email": "harika.naidu@example.com",
            "user_phone": "+91 98480 77889",
            "photographer_id": "pht-013",
            "photographer_name": "Rajeshwar Kulkarni",
            "event_type": "Temple & Heritage Mandapam",
            "event_date": d2,
            "time_slot": "09:00 AM - 12:00 PM",
            "event_location": "Godavari Riverfront Mandapam, Rajahmundry, AP",
            "package_name": "Standard Property Shoot",
            "total_price": 265000.0,
            "notes": "[Architecture | Net Banking | 30% Advance ₹79,500] Heritage courtyard & stonework coverage.",
            "status": "Pending",
            "created_at": now,
            "updated_at": now,
        },
        {
            "booking_id": "bkg-1007",
            "user_id": "usr-client-001",
            "user_name": "Lakshmi Prasanna",
            "user_email": "client@capturemoments.com",
            "user_phone": "+91 98480 11223",
            "photographer_id": "pht-vip-001",
            "photographer_name": "Srikanth (VIP)",
            "event_type": "Both (Photography & Architecture)",
            "event_date": d1,
            "time_slot": "05:00 PM - 08:00 PM",
            "event_location": "Jubilee Hills Royal Villa & Mandapam, Hyderabad, TG",
            "package_name": "1 Hour VIP Dual Session",
            "total_price": 500000.0,
            "notes": "[VIP Dual Talent | UPI | 30% Advance ₹1,50,000] 1-Hour Photography + Architecture Master Session.",
            "status": "Confirmed",
            "created_at": now,
            "updated_at": now,
        },
    ]
