"""
CaptureMoments - AWS-Powered Photographer Booking System
Main Flask application entry point with LOCAL (SQLite) and AWS (DynamoDB/SNS/CloudWatch) support.
"""

import re
import time
from datetime import datetime, timedelta, timezone
from functools import wraps
from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from services import CloudWatchService, SNSService, get_database_service


def create_app() -> Flask:
    """Application factory creating and configuring the CaptureMoments Flask app."""
    app = Flask(__name__)
    app.config.from_object(Config)
    app.permanent_session_lifetime = timedelta(days=Config.REMEMBER_COOKIE_DAYS)

    monitor = CloudWatchService()
    db = get_database_service()
    sns = SNSService(db_service=db, monitor_service=monitor)

    app.extensions["db"] = db
    app.extensions["sns"] = sns
    app.extensions["monitor"] = monitor

    monitor.log_event(
        "INFO",
        "APP_STARTUP",
        f"CaptureMoments started in {Config.APP_MODE} mode.",
        Config.mode_details(),
    )

    # ---------------- Request Lifecycle & Context ----------------
    @app.before_request
    def load_request_context():
        g.start_time = time.perf_counter()
        g.current_user = None
        user_id = session.get("user_id")
        if user_id:
            user = db.get_user_by_id(user_id)
            if user and user.get("is_active", True):
                g.current_user = user
            else:
                session.clear()

    @app.after_request
    def log_request_metrics(response):
        if hasattr(g, "start_time") and not request.path.startswith("/static"):
            latency_ms = round((time.perf_counter() - g.start_time) * 1000, 2)
            if response.status_code >= 500:
                monitor.log_event(
                    "ERROR",
                    "HTTP_5XX",
                    f"{request.method} {request.path} -> {response.status_code} ({latency_ms}ms)",
                )
        return response

    @app.context_processor
    def inject_globals():
        return {
            "current_user": g.get("current_user"),
            "mode_details": Config.mode_details(),
            "categories": Config.PHOTOGRAPHY_CATEGORIES,
            "time_slots": Config.STANDARD_TIME_SLOTS,
            "booking_statuses": Config.BOOKING_STATUSES,
            "current_year": datetime.now(timezone.utc).year,
        }

    @app.template_filter("inr")
    def format_inr(value) -> str:
        """Format numeric amount in Indian Rupee grouping (e.g., 1,25,000)."""
        try:
            num = int(round(float(value)))
        except (TypeError, ValueError):
            return "0"
        s = str(abs(num))
        if len(s) <= 3:
            formatted = s
        else:
            last3 = s[-3:]
            rest = s[:-3]
            groups = []
            while len(rest) > 2:
                groups.append(rest[-2:])
                rest = rest[:-2]
            if rest:
                groups.append(rest)
            formatted = ",".join(reversed(groups)) + "," + last3
        return f"-{formatted}" if num < 0 else formatted

    @app.template_filter("face_url")
    def face_url(value, specialization: str | None = None) -> str:
        """Return special VIP portrait, formal suit for Architecture, or traditional Indian attire."""
        if isinstance(value, dict):
            photographer_id = value.get("photographer_id", "")
            spec = value.get("specialization", "")
        else:
            photographer_id = str(value or "")
            spec = specialization or ""

        if photographer_id == "pht-vip-001" or spec == "Both (Photography & Architecture)":
            return url_for("static", filename="images/special_vip_suit.jpg")

        if photographer_id.startswith("pht-") and photographer_id[4:].isdigit():
            num = int(photographer_id[4:]) - 1
        else:
            num = sum(ord(c) for c in (photographer_id or "1"))

        if spec == "Architecture":
            idx = (num % 5) + 1
            return url_for("static", filename=f"images/suit_faces/suit_{idx:03d}.jpg")
        idx = (num % 13) + 1
        return url_for("static", filename=f"images/trad_faces/trad_{idx:03d}.jpg")

    # ---------------- Auth Decorators ----------------
    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.current_user:
                flash("Please sign in to access this page.", "warning")
                return redirect(url_for("login", next=request.full_path))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.current_user:
                flash("Administrator sign-in required.", "warning")
                return redirect(url_for("admin_login", next=request.full_path))
            if g.current_user.get("role") != "admin":
                flash("Access denied: administrator privileges are required.", "danger")
                return redirect(url_for("index"))
            return view(*args, **kwargs)

        return wrapped

    # ---------------- Validators ----------------
    EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

    def _validate_password(password: str) -> str | None:
        if len(password) < 8:
            return "Password must be at least 8 characters long."
        if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
            return "Password must contain at least one letter and one number."
        return None

    # ---------------- Public Routes ----------------
    @app.route("/")
    def index():
        vip_photographer = db.get_photographer_by_id("pht-vip-001")
        featured = [p for p in db.list_photographers(featured_only=True) if p["photographer_id"] != "pht-vip-001"][:6]
        architecture_featured = [
            p for p in db.list_photographers(specialization="Architecture") if p["photographer_id"] != "pht-vip-001"
        ][:6]
        all_photographers = db.list_photographers()
        category_counts = {}
        for cat in Config.PHOTOGRAPHY_CATEGORIES:
            category_counts[cat] = sum(
                1
                for p in all_photographers
                if p["specialization"].lower() == cat.lower()
                or p["specialization"] == "Both (Photography & Architecture)"
            )
        location_counts = {}
        for p in all_photographers:
            loc = p["location"]
            location_counts[loc] = location_counts.get(loc, 0) + 1
        locations = sorted(location_counts.keys())
        return render_template(
            "index.html",
            vip_photographer=vip_photographer,
            featured_photographers=featured,
            architecture_photographers=architecture_featured,
            category_counts=category_counts,
            locations=locations,
            location_counts=location_counts,
            total_photographers=len(all_photographers),
        )

    @app.route("/architecture")
    def architecture():
        return redirect(url_for("photographers", category="Architecture"))

    @app.route("/about")
    def about():
        return render_template("about.html")

    @app.route("/contact", methods=["GET", "POST"])
    def contact():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip()
            subject = request.form.get("subject", "").strip()
            message = request.form.get("message", "").strip()

            if not name or not EMAIL_RE.match(email) or not subject or len(message) < 10:
                flash(
                    "Please provide your name, a valid email, a subject, and a message (at least 10 characters).",
                    "danger",
                )
                return render_template("contact.html", form_data=request.form), 400

            saved = db.save_contact_message(
                {"name": name, "email": email, "subject": subject, "message": message}
            )
            notif = sns.send_contact_notification(saved)
            monitor.put_metric("ContactInquirySubmitted", 1.0)
            flash(
                f"Thank you, {name}! Your message has been received ({notif['delivery_mode']}).",
                "success",
            )
            return redirect(url_for("contact"))

        return render_template("contact.html", form_data={})

    @app.route("/photographers")
    def photographers():
        search = request.args.get("q", "").strip()
        specialization = request.args.get("category", "All").strip()
        location = request.args.get("location", "").strip()
        max_price_raw = request.args.get("max_price", "").strip()
        available_only = request.args.get("available") == "1"

        max_price = None
        if max_price_raw:
            try:
                max_price = float(max_price_raw)
            except ValueError:
                max_price = None

        results = db.list_photographers(
            search=search or None,
            specialization=specialization,
            location=location or None,
            max_price=max_price,
            available_only=available_only,
        )
        all_photogs = db.list_photographers()
        locations = sorted({p["location"] for p in all_photogs})

        return render_template(
            "photographers.html",
            photographers=results,
            locations=locations,
            filters={
                "q": search,
                "category": specialization,
                "location": location,
                "max_price": max_price_raw,
                "available": available_only,
            },
        )

    @app.route("/photographers/<photographer_id>")
    def photographer_details(photographer_id: str):
        photographer = db.get_photographer_by_id(photographer_id)
        if not photographer:
            return render_template("404.html", message="Photographer profile not found."), 404

        availability_calendar = db.get_photographer_availability(photographer_id, days=14)
        return render_template(
            "photographer_details.html",
            photographer=photographer,
            availability_calendar=availability_calendar,
        )

    @app.route("/photographers/<photographer_id>/review", methods=["POST"])
    @login_required
    def add_review(photographer_id: str):
        photographer = db.get_photographer_by_id(photographer_id)
        if not photographer:
            return render_template("404.html", message="Photographer not found."), 404

        rating_raw = request.form.get("rating", "5")
        comment = request.form.get("comment", "").strip()
        try:
            rating = int(rating_raw)
        except ValueError:
            rating = 5

        if len(comment) < 5:
            flash("Please enter a review comment of at least 5 characters.", "danger")
            return redirect(url_for("photographer_details", photographer_id=photographer_id))

        db.add_photographer_review(
            photographer_id=photographer_id,
            author=g.current_user["full_name"],
            rating=rating,
            comment=comment,
        )
        flash("Thank you! Your review has been published.", "success")
        return redirect(url_for("photographer_details", photographer_id=photographer_id))

    @app.route("/api/availability/<photographer_id>")
    def api_availability(photographer_id: str):
        date_str = request.args.get("date", "").strip()
        photographer = db.get_photographer_by_id(photographer_id)
        if not photographer:
            return jsonify({"error": "Photographer not found"}), 404

        if date_str:
            slots = []
            for ts in Config.STANDARD_TIME_SLOTS:
                ok, reason = db.is_slot_available(photographer_id, date_str, ts)
                slots.append({"time_slot": ts, "is_available": ok, "reason": reason})
            return jsonify(
                {
                    "photographer_id": photographer_id,
                    "date": date_str,
                    "slots": slots,
                    "packages": photographer.get("packages", []),
                }
            )

        cal = db.get_photographer_availability(photographer_id, days=14)
        return jsonify(
            {
                "photographer_id": photographer_id,
                "calendar": cal,
                "packages": photographer.get("packages", []),
            }
        )

    # ---------------- Authentication Routes ----------------
    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.current_user:
            return redirect(url_for("photographers"))

        if request.method == "POST":
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            phone = request.form.get("phone", "").strip()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            errors = []
            if len(full_name) < 2:
                errors.append("Full name must be at least 2 characters.")
            if not EMAIL_RE.match(email):
                errors.append("Please enter a valid email address.")
            if len(re.sub(r"\D", "", phone)) < 7:
                errors.append("Please enter a valid phone number.")
            pw_err = _validate_password(password)
            if pw_err:
                errors.append(pw_err)
            if password != confirm_password:
                errors.append("Password and confirmation password do not match.")

            if errors:
                for err in errors:
                    flash(err, "danger")
                return render_template("register.html", form_data=request.form), 400

            try:
                user = db.create_user(
                    {
                        "full_name": full_name,
                        "email": email,
                        "phone": phone,
                        "password_hash": generate_password_hash(password),
                        "role": "client",
                    }
                )
                monitor.log_event("INFO", "USER_REGISTERED", f"New user registered: {user['email']}")
                monitor.put_metric("UserRegistered", 1.0)
                flash("Registration successful! You can now sign in with your credentials.", "success")
                return redirect(url_for("login"))
            except ValueError as exc:
                flash(str(exc), "danger")
                return render_template("register.html", form_data=request.form), 400

        return render_template("register.html", form_data={})

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.current_user:
            return redirect(
                url_for("admin_dashboard") if g.current_user["role"] == "admin" else url_for("photographers")
            )

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            remember = request.form.get("remember") == "on"

            user = db.get_user_by_email(email)
            if not user or not check_password_hash(user["password_hash"], password):
                monitor.log_event("WARNING", "LOGIN_FAILED", f"Failed login attempt for {email}")
                monitor.put_metric("AuthFailures", 1.0)
                flash("Invalid email address or password.", "danger")
                return render_template("login.html", email=email), 401

            if not user.get("is_active", True):
                flash("Your account has been suspended. Please contact support.", "danger")
                return render_template("login.html", email=email), 403

            session.clear()
            session["user_id"] = user["user_id"]
            session["user_role"] = user["role"]
            session.permanent = remember

            monitor.log_event("INFO", "LOGIN_SUCCESS", f"User signed in: {user['email']} ({user['role']})")
            flash(f"Welcome back, {user['full_name']}!", "success")

            next_url = request.args.get("next", "")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            if user["role"] == "admin":
                return redirect(url_for("admin_dashboard"))
            return redirect(url_for("photographers"))

        return render_template("login.html", email="")

    @app.route("/admin-login", methods=["GET", "POST"])
    def admin_login():
        if g.current_user:
            if g.current_user["role"] == "admin":
                return redirect(url_for("admin_dashboard"))
            flash("You are signed in as a client. Sign out first to switch to an administrator account.", "warning")
            return redirect(url_for("index"))

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            remember = request.form.get("remember") == "on"

            user = db.get_user_by_email(email)
            if not user or not check_password_hash(user["password_hash"], password):
                monitor.log_event("WARNING", "ADMIN_LOGIN_FAILED", f"Failed admin login attempt for {email}")
                monitor.put_metric("AuthFailures", 1.0)
                flash("Invalid administrator email or password.", "danger")
                return render_template("admin_login.html", email=email), 401

            if user.get("role") != "admin":
                monitor.log_event("WARNING", "ADMIN_LOGIN_DENIED", f"Non-admin user tried admin portal: {email}")
                flash("Access denied: this portal is restricted to administrators. Use Client Login instead.", "danger")
                return render_template("admin_login.html", email=email), 403

            if not user.get("is_active", True):
                flash("Administrator account is inactive.", "danger")
                return render_template("admin_login.html", email=email), 403

            session.clear()
            session["user_id"] = user["user_id"]
            session["user_role"] = user["role"]
            session.permanent = remember

            monitor.log_event("INFO", "ADMIN_LOGIN_SUCCESS", f"Admin signed in: {user['email']}")
            flash(f"Welcome back, {user['full_name']}!", "success")
            next_url = request.args.get("next", "")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("admin_dashboard"))

        return render_template("admin_login.html", email="")

    @app.route("/logout", methods=["GET", "POST"])
    def logout():
        if g.current_user:
            monitor.log_event("INFO", "LOGOUT", f"User signed out: {g.current_user['email']}")
        session.clear()
        flash("You have been logged out securely.", "info")
        return redirect(url_for("index"))

    # ---------------- Client Booking & Profile Routes ----------------
    def _handle_booking_flow(booking_mode: str, photographer_id: str | None = None):
        all_avail = db.list_photographers(available_only=True)
        requested_id = request.form.get("photographer_id") or photographer_id or request.args.get("photographer_id")
        requested_photog = db.get_photographer_by_id(requested_id) if requested_id else None

        # Auto-select architecture mode when booking an Architecture photographer directly
        if requested_photog and requested_photog.get("specialization") == "Architecture":
            booking_mode = "architecture"

        if booking_mode == "architecture":
            filtered_photographers = [
                p for p in all_avail
                if p.get("specialization") in ("Architecture", "Both (Photography & Architecture)")
            ]
            event_type_choices = ["Both (Photography & Architecture)"] + Config.ARCHITECTURE_PROJECT_TYPES
        else:
            filtered_photographers = [
                p for p in all_avail
                if p.get("specialization") != "Architecture"
            ]
            event_type_choices = ["Both (Photography & Architecture)"] + Config.GENERAL_EVENT_TYPES

        selected_id = requested_id or (filtered_photographers[0]["photographer_id"] if filtered_photographers else "")
        selected_photographer = db.get_photographer_by_id(selected_id) if selected_id else None
        if selected_photographer and filtered_photographers and selected_photographer not in filtered_photographers:
            if not any(p["photographer_id"] == selected_photographer["photographer_id"] for p in filtered_photographers):
                selected_photographer = filtered_photographers[0]

        preselected_date = (
            request.form.get("event_date")
            or request.args.get("date")
            or (datetime.now(timezone.utc).date() + timedelta(days=2)).strftime("%Y-%m-%d")
        )
        preselected_slot = request.form.get("time_slot") or request.args.get("slot") or Config.STANDARD_TIME_SLOTS[0]
        preselected_pkg = request.form.get("package_name") or request.args.get("package") or ""

        if request.method == "POST":
            if not selected_photographer:
                flash("Please choose a valid photographer.", "danger")
                return redirect(url_for("booking_architecture" if booking_mode == "architecture" else "booking"))

            customer_name = request.form.get("customer_name", "").strip() or g.current_user["full_name"]
            customer_email = request.form.get("customer_email", "").strip() or g.current_user["email"]
            customer_phone = request.form.get("customer_phone", "").strip() or g.current_user["phone"]
            event_type = request.form.get("event_type", "").strip()
            event_date = request.form.get("event_date", "").strip()
            time_slot = request.form.get("time_slot", "").strip()
            event_location = request.form.get("event_location", "").strip()
            package_name = request.form.get("package_name", "").strip()
            payment_method = request.form.get("payment_method", Config.PAYMENT_METHODS[0]).strip()
            payment_plan = request.form.get("payment_plan", "advance_30").strip()
            raw_notes = request.form.get("notes", "").strip()

            errors = []
            if not event_type:
                errors.append("Please select an event/project type.")
            if not event_date:
                errors.append("Please choose an event date.")
            else:
                try:
                    parsed_date = datetime.strptime(event_date, "%Y-%m-%d").date()
                    if parsed_date < datetime.now(timezone.utc).date():
                        errors.append("Event date cannot be in the past.")
                except ValueError:
                    errors.append("Invalid event date format.")
            if time_slot not in Config.STANDARD_TIME_SLOTS:
                errors.append("Please select a valid preferred time slot.")
            if len(event_location) < 3:
                errors.append("Please provide a complete event or property location.")

            # Authoritative server-side package pricing lookup
            matched_pkg = next(
                (p for p in selected_photographer.get("packages", []) if p["name"] == package_name),
                None,
            )
            if not matched_pkg:
                errors.append("Please select a valid package.")

            if errors:
                for err in errors:
                    flash(err, "danger")
                return (
                    render_template(
                        "booking.html",
                        booking_mode=booking_mode,
                        photographers=filtered_photographers,
                        selected_photographer=selected_photographer,
                        event_type_choices=event_type_choices,
                        payment_methods=Config.PAYMENT_METHODS,
                        preselected_date=event_date,
                        preselected_slot=time_slot,
                        preselected_pkg=package_name,
                        form_data=request.form,
                    ),
                    400,
                )

            total_price = float(matched_pkg["price"])
            due_now = round(total_price * 0.30) if payment_plan == "advance_30" else round(total_price)
            plan_label = f"30% Advance (₹{format_inr(due_now)})" if payment_plan == "advance_30" else f"100% Full (₹{format_inr(due_now)})"
            combined_notes = f"[{booking_mode.title()} | {payment_method} | {plan_label}]"
            if raw_notes:
                combined_notes = f"{combined_notes} {raw_notes}"

            try:
                created = db.create_booking(
                    {
                        "user_id": g.current_user["user_id"],
                        "user_name": customer_name,
                        "user_email": customer_email,
                        "user_phone": customer_phone,
                        "photographer_id": selected_photographer["photographer_id"],
                        "event_type": event_type,
                        "event_date": event_date,
                        "time_slot": time_slot,
                        "event_location": event_location,
                        "package_name": matched_pkg["name"],
                        "total_price": total_price,
                        "notes": combined_notes,
                    }
                )
                notif = sns.send_booking_notification("BOOKING_CREATED", created)
                monitor.put_metric("BookingCreated", 1.0)
                flash(
                    f"Booking {created['booking_id']} confirmed as Pending! Total: ₹{format_inr(total_price)} ({plan_label}). Notification: {notif['status']}.",
                    "success",
                )
                return redirect(url_for("my_bookings"))
            except ValueError as exc:
                flash(str(exc), "danger")
                return (
                    render_template(
                        "booking.html",
                        booking_mode=booking_mode,
                        photographers=filtered_photographers,
                        selected_photographer=selected_photographer,
                        event_type_choices=event_type_choices,
                        payment_methods=Config.PAYMENT_METHODS,
                        preselected_date=event_date,
                        preselected_slot=time_slot,
                        preselected_pkg=package_name,
                        form_data=request.form,
                    ),
                    409,
                )

        return render_template(
            "booking.html",
            booking_mode=booking_mode,
            photographers=filtered_photographers,
            selected_photographer=selected_photographer,
            event_type_choices=event_type_choices,
            payment_methods=Config.PAYMENT_METHODS,
            preselected_date=preselected_date,
            preselected_slot=preselected_slot,
            preselected_pkg=preselected_pkg,
            form_data={},
        )

    @app.route("/booking", methods=["GET", "POST"])
    @app.route("/booking/<photographer_id>", methods=["GET", "POST"])
    @login_required
    def booking(photographer_id: str | None = None):
        return _handle_booking_flow("photographer", photographer_id)

    @app.route("/booking/architecture", methods=["GET", "POST"])
    @app.route("/booking/architecture/<photographer_id>", methods=["GET", "POST"])
    @login_required
    def booking_architecture(photographer_id: str | None = None):
        return _handle_booking_flow("architecture", photographer_id)

    @app.route("/my-bookings")
    @login_required
    def my_bookings():
        all_photogs = db.list_photographers()
        photog_spec_map = {p["photographer_id"]: p["specialization"] for p in all_photogs}
        bookings = db.list_bookings_by_user(g.current_user["user_id"])
        photo_bookings = []
        arch_bookings = []
        booking_category_map = {}
        for b in bookings:
            if _is_architecture_booking(b, photog_spec_map):
                arch_bookings.append(b)
                booking_category_map[b["booking_id"]] = "Architecture"
            else:
                photo_bookings.append(b)
                booking_category_map[b["booking_id"]] = "Photography"
        return render_template(
            "my_bookings.html",
            bookings=bookings,
            photo_bookings=photo_bookings,
            arch_bookings=arch_bookings,
            booking_category_map=booking_category_map,
        )

    @app.route("/bookings/<booking_id>/cancel", methods=["POST"])
    @login_required
    def cancel_booking(booking_id: str):
        try:
            updated = db.cancel_booking(
                booking_id=booking_id,
                requesting_user_id=g.current_user["user_id"],
                is_admin=(g.current_user["role"] == "admin"),
            )
            notif = sns.send_booking_notification("BOOKING_CANCELLED", updated)
            monitor.put_metric("BookingCancelled", 1.0)
            flash(
                f"Booking {booking_id} has been cancelled and the time slot released ({notif['delivery_mode']}).",
                "info",
            )
        except PermissionError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("my_bookings")), 403
        except ValueError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("my_bookings"))

    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        if request.method == "POST":
            action = request.form.get("action", "update_info")
            if action == "update_info":
                full_name = request.form.get("full_name", "").strip()
                phone = request.form.get("phone", "").strip()
                if len(full_name) < 2 or len(re.sub(r"\D", "", phone)) < 7:
                    flash("Please provide a valid full name and phone number.", "danger")
                else:
                    db.update_user(g.current_user["user_id"], full_name, phone)
                    g.current_user = db.get_user_by_id(g.current_user["user_id"])
                    flash("Your profile information has been updated.", "success")
            elif action == "change_password":
                current_pw = request.form.get("current_password", "")
                new_pw = request.form.get("new_password", "")
                confirm_pw = request.form.get("confirm_password", "")
                if not check_password_hash(g.current_user["password_hash"], current_pw):
                    flash("Current password is incorrect.", "danger")
                else:
                    pw_err = _validate_password(new_pw)
                    if pw_err:
                        flash(pw_err, "danger")
                    elif new_pw != confirm_pw:
                        flash("New password and confirmation do not match.", "danger")
                    else:
                        db.update_user_password(
                            g.current_user["user_id"], generate_password_hash(new_pw)
                        )
                        flash("Password updated successfully.", "success")
            return redirect(url_for("profile"))

        bookings = db.list_bookings_by_user(g.current_user["user_id"])
        return render_template("profile.html", bookings=bookings)

    # ---------------- Admin Routes ----------------
    def _is_architecture_booking(booking: dict, photog_spec_map: dict) -> bool:
        return (
            photog_spec_map.get(booking.get("photographer_id")) == "Architecture"
            or booking.get("event_type") in Config.ARCHITECTURE_PROJECT_TYPES
            or booking.get("event_type") == "Architecture"
        )

    @app.route("/admin")
    @admin_required
    def admin_dashboard():
        stats = db.get_admin_stats()
        customers = db.list_users(role="client")
        all_photogs = db.list_photographers()
        photog_spec_map = {p["photographer_id"]: p["specialization"] for p in all_photogs}

        all_bookings = db.list_all_bookings()
        booking_counts = {}
        arch_bookings = []
        photo_bookings = []
        booking_category_map = {}

        for b in all_bookings:
            booking_counts[b["user_id"]] = booking_counts.get(b["user_id"], 0) + 1
            if _is_architecture_booking(b, photog_spec_map):
                arch_bookings.append(b)
                booking_category_map[b["booking_id"]] = "Architecture"
            else:
                photo_bookings.append(b)
                booking_category_map[b["booking_id"]] = "Photography"

        vip_photographer = db.get_photographer_by_id("pht-vip-001")
        vip_bookings = [b for b in all_bookings if b.get("photographer_id") == "pht-vip-001"]
        vip_stats = {
            "total": len(vip_bookings),
            "pending": sum(1 for b in vip_bookings if b["status"] == "Pending"),
            "confirmed": sum(1 for b in vip_bookings if b["status"] == "Confirmed"),
            "revenue": sum(
                float(b["total_price"]) for b in vip_bookings if b["status"] in ("Confirmed", "Completed")
            ),
        }

        arch_photographers = [
            p for p in all_photogs
            if p["specialization"] in ("Architecture", "Both (Photography & Architecture)")
        ]
        photo_photographers = [
            p for p in all_photogs
            if p["specialization"] != "Architecture"
        ]
        arch_photog_count = len(arch_photographers)
        photo_photog_count = len(photo_photographers)

        photo_stats = {
            "photographers": photo_photog_count,
            "total": len(photo_bookings),
            "pending": sum(1 for b in photo_bookings if b["status"] == "Pending"),
            "confirmed": sum(1 for b in photo_bookings if b["status"] == "Confirmed"),
            "revenue": sum(
                float(b["total_price"]) for b in photo_bookings if b["status"] in ("Confirmed", "Completed")
            ),
        }
        arch_stats = {
            "photographers": arch_photog_count,
            "total": len(arch_bookings),
            "pending": sum(1 for b in arch_bookings if b["status"] == "Pending"),
            "confirmed": sum(1 for b in arch_bookings if b["status"] == "Confirmed"),
            "revenue": sum(
                float(b["total_price"]) for b in arch_bookings if b["status"] in ("Confirmed", "Completed")
            ),
        }

        notifications = db.list_notifications(limit=12)
        monitor_logs = monitor.get_recent_logs(limit=12)
        contact_messages = db.list_contact_messages(limit=8)

        return render_template(
            "admin_dashboard.html",
            stats=stats,
            vip_photographer=vip_photographer,
            vip_bookings=vip_bookings[:5],
            vip_stats=vip_stats,
            recent_bookings=all_bookings[:8],
            photo_bookings=photo_bookings[:6],
            arch_bookings=arch_bookings[:6],
            photo_photographers=photo_photographers,
            arch_photographers=arch_photographers,
            photo_stats=photo_stats,
            arch_stats=arch_stats,
            booking_category_map=booking_category_map,
            customers=customers,
            booking_counts=booking_counts,
            notifications=notifications,
            monitor_logs=monitor_logs,
            contact_messages=contact_messages,
        )

    @app.route("/admin/customers/<user_id>/toggle", methods=["POST"])
    @admin_required
    def admin_toggle_customer(user_id: str):
        target = db.get_user_by_id(user_id)
        if not target:
            flash("Customer not found.", "danger")
            return redirect(url_for("admin_dashboard"))
        if target["role"] == "admin":
            flash("Admin accounts cannot be suspended here.", "warning")
            return redirect(url_for("admin_dashboard"))
        updated = db.toggle_user_active(user_id)
        state = "activated" if updated["is_active"] else "suspended"
        monitor.log_event("INFO", "ADMIN_CUSTOMER_TOGGLE", f"Customer {updated['email']} {state}")
        flash(f"Customer {updated['full_name']} has been {state}.", "info")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/photographers", methods=["GET", "POST"])
    @admin_required
    def manage_photographers():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            location = request.form.get("location", "").strip()
            specialization = request.form.get("specialization", "").strip()
            bio = request.form.get("bio", "").strip()
            exp_raw = request.form.get("experience_years", "3")
            price_raw = request.form.get("base_price", "250")
            featured = request.form.get("featured") == "on"

            if not name or not location or not specialization or len(bio) < 10:
                flash("Please fill all photographer fields (bio at least 10 characters).", "danger")
                return redirect(url_for("manage_photographers"))

            image_map = {
                "Wedding": "/static/images/real/wedding.jpg",
                "Portrait": "/static/images/real/portrait.jpg",
                "Commercial": "/static/images/real/commercial.jpg",
                "Fashion": "/static/images/real/fashion.jpg",
                "Wildlife & Nature": "/static/images/real/nature.jpg",
                "Event": "/static/images/real/event.jpg",
                "Architecture": "/static/images/real/architecture.jpg",
                "Maternity & Family": "/static/images/real/family.jpg",
                "Beach Shoot": "/static/images/real/beach.jpg",
                "Ladies Special": "/static/images/real/ladies.jpg",
                "Both (Photography & Architecture)": "/static/images/special_vip_suit.jpg",
            }
            created = db.create_photographer(
                {
                    "name": name,
                    "location": location,
                    "specialization": specialization,
                    "bio": bio,
                    "experience_years": int(exp_raw),
                    "base_price": float(price_raw),
                    "featured": featured,
                    "is_available": True,
                    "profile_image": image_map.get(specialization, "/static/images/portrait.svg"),
                }
            )
            monitor.log_event(
                "INFO",
                "PHOTOGRAPHER_CREATED",
                f"Admin added photographer {created['name']} ({created['photographer_id']})",
            )
            flash(f"Photographer {created['name']} added successfully!", "success")
            return redirect(url_for("manage_photographers"))

        all_photographers = db.list_photographers()
        roster_filter = request.args.get("roster", "All")
        if roster_filter == "Architecture":
            photographers_list = [
                p for p in all_photographers
                if p["specialization"] in ("Architecture", "Both (Photography & Architecture)")
            ]
        elif roster_filter == "Photography":
            photographers_list = [
                p for p in all_photographers if p["specialization"] != "Architecture"
            ]
        else:
            photographers_list = all_photographers

        photo_count = sum(1 for p in all_photographers if p["specialization"] != "Architecture")
        arch_count = sum(
            1 for p in all_photographers
            if p["specialization"] in ("Architecture", "Both (Photography & Architecture)")
        )
        selected_pid = request.args.get("availability_for") or (
            all_photographers[0]["photographer_id"] if all_photographers else ""
        )
        availability = (
            db.get_photographer_availability(selected_pid, days=7) if selected_pid else []
        )
        return render_template(
            "manage_photographers.html",
            photographers=photographers_list,
            all_photographers=all_photographers,
            roster_filter=roster_filter,
            total_roster=len(all_photographers),
            photo_count=photo_count,
            arch_count=arch_count,
            selected_pid=selected_pid,
            availability=availability,
        )

    @app.route("/admin/photographers/<photographer_id>/edit", methods=["POST"])
    @admin_required
    def edit_photographer(photographer_id: str):
        updated = db.update_photographer(
            photographer_id,
            {
                "name": request.form.get("name", ""),
                "location": request.form.get("location", ""),
                "specialization": request.form.get("specialization", ""),
                "bio": request.form.get("bio", ""),
                "experience_years": int(request.form.get("experience_years", 1)),
                "base_price": float(request.form.get("base_price", 200)),
                "featured": request.form.get("featured") == "on",
                "is_available": request.form.get("is_available") == "on",
            },
        )
        if not updated:
            flash("Photographer not found.", "danger")
        else:
            flash(f"Updated profile for {updated['name']}.", "success")
        return redirect(url_for("manage_photographers"))

    @app.route("/admin/photographers/<photographer_id>/delete", methods=["POST"])
    @admin_required
    def delete_photographer(photographer_id: str):
        if db.delete_photographer(photographer_id):
            monitor.log_event("INFO", "PHOTOGRAPHER_DELETED", f"Deleted {photographer_id}")
            flash("Photographer profile removed.", "info")
        else:
            flash("Photographer not found.", "danger")
        return redirect(url_for("manage_photographers"))

    @app.route("/admin/availability", methods=["POST"])
    @admin_required
    def admin_update_availability():
        photographer_id = request.form.get("photographer_id", "").strip()
        slot_date = request.form.get("slot_date", "").strip()
        time_slot = request.form.get("time_slot", "").strip()
        is_available = request.form.get("is_available") == "1"

        ok, msg = db.set_slot_availability(photographer_id, slot_date, time_slot, is_available)
        flash(msg, "success" if ok else "danger")
        return redirect(url_for("manage_photographers", availability_for=photographer_id))

    @app.route("/admin/bookings")
    @admin_required
    def manage_bookings():
        status_filter = request.args.get("status", "All")
        booking_type = request.args.get("booking_type", "All")
        all_photogs = db.list_photographers()
        photog_spec_map = {p["photographer_id"]: p["specialization"] for p in all_photogs}

        bookings = db.list_all_bookings(status_filter=status_filter)
        booking_category_map = {}
        filtered = []
        for b in bookings:
            cat = "Architecture" if _is_architecture_booking(b, photog_spec_map) else "Photography"
            booking_category_map[b["booking_id"]] = cat
            if booking_type == "All" or booking_type == cat:
                filtered.append(b)

        return render_template(
            "manage_bookings.html",
            bookings=filtered,
            status_filter=status_filter,
            booking_type=booking_type,
            booking_category_map=booking_category_map,
        )

    @app.route("/admin/bookings/<booking_id>/status", methods=["POST"])
    @admin_required
    def admin_update_booking_status(booking_id: str):
        new_status = request.form.get("status", "").strip()
        try:
            updated = db.update_booking_status(booking_id, new_status)
            if not updated:
                flash("Booking not found.", "danger")
                return redirect(url_for("manage_bookings"))

            event_map = {
                "Confirmed": "BOOKING_CONFIRMED",
                "Cancelled": "BOOKING_CANCELLED",
            }
            notif_event = event_map.get(new_status, "BOOKING_STATUS_CHANGED")
            notif = sns.send_booking_notification(notif_event, updated)
            monitor.put_metric(f"BookingStatus_{new_status}", 1.0)
            flash(
                f"Booking {booking_id} updated to {new_status}. Notification: {notif['delivery_mode']}.",
                "success",
            )
        except ValueError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("manage_bookings"))

    # ---------------- Health & Error Handlers ----------------
    @app.route("/health")
    def health():
        return jsonify(
            {
                "status": "healthy",
                "app": Config.APP_NAME,
                **Config.mode_details(),
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )

    @app.route("/favicon.ico")
    def favicon():
        return "", 204

    @app.errorhandler(404)
    def page_not_found(_err):
        return render_template("404.html", message="The page you requested could not be found."), 404

    @app.errorhandler(500)
    def internal_error(err):
        monitor.log_event("ERROR", "INTERNAL_SERVER_ERROR", str(err))
        return (
            render_template(
                "404.html",
                error_code="500",
                message="An unexpected server error occurred. The incident has been logged.",
            ),
            500,
        )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host=Config.HOST, port=Config.PORT, debug=Config.DEBUG, use_reloader=False)
