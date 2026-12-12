import hmac
import os
import re
import secrets
import uuid
from datetime import date
from functools import wraps
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from services import ai_matcher, db_service

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
# Serverless platforms (e.g. Vercel) mount the project read-only, so uploads
# must go to the writable temp directory instead of static/uploads.
if os.environ.get("VERCEL") or os.environ.get("UPLOAD_DIR"):
    UPLOAD_FOLDER = Path(os.environ.get("UPLOAD_DIR", "/tmp/uploads"))
else:
    UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB upload limit
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
db_service.init_db()


@app.route("/uploads/<path:filename>")
def uploaded_file(filename: str):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def save_uploaded_image(file_storage) -> tuple[str, Optional[str]]:
    if not file_storage or not file_storage.filename:
        return "", None
    original = secure_filename(file_storage.filename)
    if not original or not allowed_file(original):
        return "", "Invalid image format. Please upload PNG, JPG, JPEG, GIF, or WEBP."
    ext = original.rsplit(".", 1)[1].lower()
    unique_name = f"{uuid.uuid4().hex}.{ext}"
    dest = (UPLOAD_FOLDER / unique_name).resolve()
    if not str(dest).startswith(str(UPLOAD_FOLDER.resolve()) + os.sep):
        return "", "Invalid file destination."
    file_storage.save(str(dest))
    return unique_name, None


def remove_uploaded_image(filename: str) -> None:
    if not filename:
        return
    candidate = (UPLOAD_FOLDER / filename).resolve()
    if str(candidate).startswith(str(UPLOAD_FOLDER.resolve()) + os.sep) and candidate.is_file():
        try:
            candidate.unlink()
        except OSError:
            pass


def get_csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def validate_csrf() -> None:
    expected = session.get("csrf_token", "")
    provided = request.form.get("csrf_token") or request.headers.get("X-CSRFToken") or ""
    if not expected or not provided or not hmac.compare_digest(expected, provided):
        abort(403)


@app.before_request
def load_current_user_and_csrf() -> None:
    g.user = None
    user_id = session.get("user_id")
    if user_id:
        user = db_service.get_user_by_id(int(user_id))
        if user:
            g.user = user
        else:
            session.clear()

    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        validate_csrf()


@app.context_processor
def inject_globals():
    return {
        "current_user": g.user,
        "csrf_token": get_csrf_token(),
        "categories": db_service.ITEM_CATEGORIES,
        "locations": db_service.CAMPUS_LOCATIONS,
        "has_admin": db_service.has_admin_user(),
        "today_iso": date.today().isoformat(),
    }


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please sign in with your campus account to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Administrator sign-in is required to access that page.", "warning")
            return redirect(url_for("login", next=request.path))
        if g.user.get("role") != "admin":
            abort(403)
        return view(*args, **kwargs)

    return wrapped


@app.errorhandler(403)
def forbidden(_err):
    return render_template("error.html", code=403, title="Access Restricted", message="You do not have permission to view this page or your session token expired."), 403


@app.errorhandler(404)
def not_found(_err):
    return render_template("error.html", code=404, title="Page Not Found", message="The requested campus portal page or item record could not be located."), 404


@app.errorhandler(RequestEntityTooLarge)
def file_too_large(_err):
    flash("Uploaded image exceeds the 5 MB size limit.", "danger")
    return redirect(request.referrer or url_for("dashboard"))


@app.errorhandler(500)
def internal_error(_err):
    return render_template("error.html", code=500, title="Server Error", message="An unexpected server error occurred. Please try again."), 500


@app.route("/")
def index():
    stats = db_service.get_campus_stats()
    recent_lost = db_service.search_items(report_type="lost", status="open", limit=3)
    recent_found = db_service.search_items(report_type="found", status="open", limit=3)
    return render_template(
        "index.html",
        stats=stats,
        recent_lost=recent_lost,
        recent_found=recent_found,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("dashboard"))

    form_data = {}
    if request.method == "POST":
        student_id = request.form.get("student_id", "").strip()
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        department = request.form.get("department", "").strip()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        form_data = {
            "student_id": student_id,
            "full_name": full_name,
            "email": email,
            "department": department,
            "phone": phone,
        }

        errors = []
        if len(student_id) < 3:
            errors.append("Please enter a valid Student ID (at least 3 characters).")
        if len(full_name) < 2:
            errors.append("Please enter your full name.")
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            errors.append("Please enter a valid university email address.")
        if not department:
            errors.append("Please select or enter your academic department.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Password and confirmation password do not match.")

        if errors:
            for msg in errors:
                flash(msg, "danger")
        else:
            user_id, err = db_service.create_user(
                student_id=student_id,
                full_name=full_name,
                email=email,
                department=department,
                phone=phone,
                password=password,
                role="student",
            )

            print("REGISTRATION DEBUG - User ID:", user_id)
            print("REGISTRATION DEBUG - Error:", err)
            print("REGISTRATION DEBUG - DATABASE_URL loaded:", bool(db_service.get_db_path()))
            
            if err:
                flash(err, "danger")
            else:
                session.clear()
                session["user_id"] = user_id
                session["csrf_token"] = secrets.token_urlsafe(32)
                flash("Registration complete. Welcome to CampusFind.", "success")
                return redirect(url_for("dashboard"))

    return render_template("register.html", form_data=form_data)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        if g.user["role"] == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        next_url = request.args.get("next", "")

        if not email or not password:
            flash("Please provide both your university email and password.", "danger")
        else:
            user = db_service.authenticate_user(email, password)
            if not user:
                flash("Invalid email or password. Please verify your credentials.", "danger")
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["csrf_token"] = secrets.token_urlsafe(32)
                flash(f"Signed in as {user['full_name']}.", "success")

                if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                    return redirect(next_url)
                if user["role"] == "admin":
                    return redirect(url_for("admin_dashboard"))
                return redirect(url_for("dashboard"))

    return render_template("login.html")


@app.route("/admin/setup", methods=["GET", "POST"])
def admin_setup():
    if db_service.has_admin_user():
        flash("An administrator account is already configured. Please sign in.", "info")
        return redirect(url_for("login"))

    configured_passcode = os.environ.get("ADMIN_PASSCODE", "").strip()
    form_data = {}

    if request.method == "POST":
        staff_id = request.form.get("student_id", "").strip() or "ADMIN-001"
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        department = request.form.get("department", "").strip() or "Campus Security & Operations"
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        passcode = request.form.get("admin_passcode", "").strip()

        form_data = {
            "student_id": staff_id,
            "full_name": full_name,
            "email": email,
            "department": department,
        }

        errors = []
        if configured_passcode and not hmac.compare_digest(passcode, configured_passcode):
            errors.append("Invalid administrator setup passcode.")
        if len(full_name) < 2:
            errors.append("Please enter the administrator's full name.")
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            errors.append("Please enter a valid university administrator email.")
        if len(password) < 8:
            errors.append("Administrator password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        if errors:
            for msg in errors:
                flash(msg, "danger")
        else:
            user_id, err = db_service.create_user(
                student_id=staff_id,
                full_name=full_name,
                email=email,
                department=department,
                phone="",
                password=password,
                role="admin",
            )
            if err:
                flash(err, "danger")
            else:
                session.clear()
                session["user_id"] = user_id
                session["csrf_token"] = secrets.token_urlsafe(32)
                flash("Administrator account initialized successfully.", "success")
                return redirect(url_for("admin_dashboard"))

    return render_template(
        "admin_setup.html",
        requires_passcode=bool(configured_passcode),
        form_data=form_data,
    )


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard():
    stats = db_service.get_student_stats(g.user["id"])
    my_items = db_service.get_user_items(g.user["id"])[:5]
    my_claims = db_service.get_claims_by_claimant(g.user["id"])[:5]
    ai_suggestions = db_service.get_ai_matches_for_user(g.user["id"], limit=5)
    return render_template(
        "dashboard.html",
        stats=stats,
        my_items=my_items,
        my_claims=my_claims,
        ai_suggestions=ai_suggestions,
    )


@app.route("/report/lost", methods=["GET", "POST"])
@login_required
def report_lost():
    form_data = {}
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "").strip()
        description = request.form.get("description", "").strip()
        location = request.form.get("location", "").strip()
        event_date = request.form.get("event_date", "").strip()
        custody_info = request.form.get("custody_info", "").strip()

        form_data = {
            "title": title,
            "category": category,
            "description": description,
            "location": location,
            "event_date": event_date,
            "custody_info": custody_info,
        }

        errors = []
        if len(title) < 3:
            errors.append("Please enter an item title (at least 3 characters).")
        if category not in db_service.ITEM_CATEGORIES:
            errors.append("Please select a valid item category.")
        if len(description) < 12:
            errors.append("Please provide a detailed description (at least 12 characters).")
        if not location:
            errors.append("Please specify the last seen campus location.")
        if not event_date:
            errors.append("Please specify the date the item was lost.")

        image_filename, img_err = save_uploaded_image(request.files.get("image"))
        if img_err:
            errors.append(img_err)

        if errors:
            if image_filename:
                remove_uploaded_image(image_filename)
            for msg in errors:
                flash(msg, "danger")
        else:
            item_id = db_service.create_item(
                user_id=g.user["id"],
                reporter_label=g.user["full_name"],
                report_type="lost",
                title=title,
                category=category,
                description=description,
                location=location,
                event_date=event_date,
                custody_info=custody_info,
                image_filename=image_filename,
            )
            flash("Lost item report submitted. You can now run AI Smart Matching to check found items.", "success")
            return redirect(url_for("item_detail", item_id=item_id))

    return render_template("report_lost.html", form_data=form_data)


@app.route("/report/found", methods=["GET", "POST"])
@login_required
def report_found():
    form_data = {}
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "").strip()
        description = request.form.get("description", "").strip()
        location = request.form.get("location", "").strip()
        event_date = request.form.get("event_date", "").strip()
        custody_info = request.form.get("custody_info", "").strip()

        form_data = {
            "title": title,
            "category": category,
            "description": description,
            "location": location,
            "event_date": event_date,
            "custody_info": custody_info,
        }

        errors = []
        if len(title) < 3:
            errors.append("Please enter an item title (at least 3 characters).")
        if category not in db_service.ITEM_CATEGORIES:
            errors.append("Please select a valid item category.")
        if len(description) < 12:
            errors.append("Please provide a detailed description (at least 12 characters).")
        if not location:
            errors.append("Please specify where on campus the item was found.")
        if not event_date:
            errors.append("Please specify the date the item was found.")
        if len(custody_info) < 4:
            errors.append("Please specify where the found item is being held (e.g. Library Desk, Security Office).")

        image_filename, img_err = save_uploaded_image(request.files.get("image"))
        if img_err:
            errors.append(img_err)

        if errors:
            if image_filename:
                remove_uploaded_image(image_filename)
            for msg in errors:
                flash(msg, "danger")
        else:
            item_id = db_service.create_item(
                user_id=g.user["id"],
                reporter_label=g.user["full_name"],
                report_type="found",
                title=title,
                category=category,
                description=description,
                location=location,
                event_date=event_date,
                custody_info=custody_info,
                image_filename=image_filename,
            )
            flash("Found item report published. Thank you for helping return campus property.", "success")
            return redirect(url_for("item_detail", item_id=item_id))

    return render_template("report_found.html", form_data=form_data)


@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    report_type = request.args.get("type", "all").strip()
    category = request.args.get("category", "all").strip()
    location = request.args.get("location", "all").strip()
    status = request.args.get("status", "all").strip()

    items = db_service.search_items(
        query=q,
        report_type=report_type,
        category=category,
        location=location,
        status=status,
    )

    return render_template(
        "search.html",
        items=items,
        filters={
            "q": q,
            "type": report_type,
            "category": category,
            "location": location,
            "status": status,
        },
    )


@app.route("/items/<int:item_id>")
def item_detail(item_id: int):
    item = db_service.get_item_by_id(item_id)
    if not item:
        abort(404)

    matches = db_service.get_ai_matches_for_item(item_id)
    can_manage = bool(
        g.user and (g.user["role"] == "admin" or item["user_id"] == g.user["id"])
    )
    can_claim = bool(
        g.user
        and item["report_type"] == "found"
        and item["status"] in ("open", "claimed")
        and item["user_id"] != g.user["id"]
    )
    user_lost_items = (
        db_service.get_user_items(g.user["id"], report_type="lost") if g.user else []
    )

    return render_template(
        "item_detail.html",
        item=item,
        matches=matches,
        can_manage=can_manage,
        can_claim=can_claim,
        user_lost_items=user_lost_items,
    )


@app.route("/items/<int:item_id>/resolve", methods=["POST"])
@login_required
def resolve_item(item_id: int):
    item = db_service.get_item_by_id(item_id)
    if not item:
        abort(404)
    if g.user["role"] != "admin" and item["user_id"] != g.user["id"]:
        abort(403)
    db_service.update_item_status(item_id, "resolved")
    flash(f"Report #{item_id} marked as resolved.", "success")
    return redirect(request.referrer or url_for("my_reports"))


@app.route("/items/<int:item_id>/delete", methods=["POST"])
@login_required
def delete_item_route(item_id: int):
    item = db_service.get_item_by_id(item_id)
    if not item:
        abort(404)
    if g.user["role"] != "admin" and item["user_id"] != g.user["id"]:
        abort(403)
    image_filename = db_service.delete_item(item_id)
    if image_filename:
        remove_uploaded_image(image_filename)
    flash(f"Report #{item_id} has been deleted.", "info")
    if g.user["role"] == "admin":
        return redirect(url_for("admin_dashboard"))
    return redirect(url_for("my_reports"))


@app.route("/my-reports")
@login_required
def my_reports():
    report_type = request.args.get("type", "all").strip()
    items = db_service.get_user_items(g.user["id"], report_type=report_type)
    matches_by_item = {}
    for item in items:
        matches_by_item[item["id"]] = db_service.get_ai_matches_for_item(item["id"])
    return render_template(
        "my_reports.html",
        items=items,
        active_type=report_type,
        matches_by_item=matches_by_item,
    )


@app.route("/claims", methods=["GET", "POST"])
@login_required
def claims():
    selected_item_id = request.args.get("item_id", type=int)

    if request.method == "POST":
        item_id = request.form.get("item_id", type=int)
        lost_item_id = request.form.get("lost_item_id", type=int)
        proof_description = request.form.get("proof_description", "").strip()
        identifying_marks = request.form.get("identifying_marks", "").strip()
        contact_phone = request.form.get("contact_phone", "").strip()

        errors = []
        if not item_id:
            errors.append("Please select the found item you are claiming.")
        if len(proof_description) < 15:
            errors.append("Please describe specific proof of ownership (at least 15 characters).")
        if len(identifying_marks) < 5:
            errors.append("Please specify unique identifying marks, contents, or serial details.")

        if errors:
            for msg in errors:
                flash(msg, "danger")
            selected_item_id = item_id
        else:
            claim_id, err = db_service.create_claim(
                item_id=item_id,
                claimant_id=g.user["id"],
                lost_item_id=lost_item_id,
                proof_description=proof_description,
                identifying_marks=identifying_marks,
                contact_phone=contact_phone,
            )
            if err:
                flash(err, "danger")
                selected_item_id = item_id
            else:
                flash(
                    f"Ownership claim #{claim_id} submitted for administrator review. Claims are verified manually before release.",
                    "success",
                )
                return redirect(url_for("claims"))

    claimable_items = [
        item
        for item in db_service.search_items(report_type="found")
        if item["status"] in ("open", "claimed") and item["user_id"] != g.user["id"]
    ]
    my_lost_items = db_service.get_user_items(g.user["id"], report_type="lost")
    my_claims = db_service.get_claims_by_claimant(g.user["id"])
    incoming_claims = db_service.get_claims_for_reporter(g.user["id"])

    return render_template(
        "claims.html",
        claimable_items=claimable_items,
        my_lost_items=my_lost_items,
        my_claims=my_claims,
        incoming_claims=incoming_claims,
        selected_item_id=selected_item_id,
    )


@app.route("/admin")
@admin_required
def admin_dashboard():
    claim_filter = request.args.get("claim_status", "all").strip()
    item_filter = request.args.get("item_status", "all").strip()

    stats = db_service.get_campus_stats()
    all_claims = db_service.get_all_claims(status=claim_filter)
    all_items = db_service.search_items(status=item_filter)
    ai_matches = db_service.get_all_ai_matches(limit=20)

    return render_template(
        "admin_dashboard.html",
        stats=stats,
        claims=all_claims,
        items=all_items,
        ai_matches=ai_matches,
        claim_filter=claim_filter,
        item_filter=item_filter,
    )


@app.route("/admin/claims/<int:claim_id>/<decision>", methods=["POST"])
@admin_required
def admin_review_claim(claim_id: int, decision: str):
    if decision not in ("approve", "reject"):
        abort(404)
    mapped_decision = "approved" if decision == "approve" else "rejected"
    admin_notes = request.form.get("admin_notes", "").strip()
    ok, msg = db_service.review_claim(
        claim_id=claim_id,
        decision=mapped_decision,
        admin_notes=admin_notes,
        admin_id=g.user["id"],
    )
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/items/<int:item_id>/status", methods=["POST"])
@admin_required
def admin_update_item_status(item_id: int):
    new_status = request.form.get("status", "").strip()
    if db_service.update_item_status(item_id, new_status):
        flash(f"Item #{item_id} status updated to {new_status}.", "success")
    else:
        flash("Unable to update item status.", "danger")
    return redirect(url_for("admin_dashboard"))


@app.route("/api/ai-match/<int:item_id>", methods=["POST"])
@login_required
def api_ai_match(item_id: int):
    source_item, candidates = db_service.get_open_opposite_items(item_id)
    if not source_item:
        return jsonify({"error": "Item record not found."}), 404

    if g.user["role"] != "admin" and source_item["user_id"] != g.user["id"]:
        return jsonify({"error": "You can only run AI matching on your own reports."}), 403

    if not candidates:
        return jsonify(
            {
                "source_item_id": item_id,
                "matches": [],
                "message": "No open opposite-type campus items are currently available to compare.",
            }
        )

    try:
        matches, model_used = ai_matcher.find_smart_matches(source_item, candidates)
        if matches:
            db_service.save_ai_matches(source_item, matches)
        return jsonify(
            {
                "source_item_id": item_id,
                "model": model_used,
                "matches": matches,
                "notice": "Advisory AI results only. Ownership claims always require administrator verification.",
            }
        )
    except ai_matcher.GeminiMatchError as exc:
        return jsonify({"error": str(exc)}), 502


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    port = int(os.environ.get("PORT", 5000))
    app.run(host="127.0.0.1", port=port, debug=debug_mode)
