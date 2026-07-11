from datetime import datetime
import os
from pathlib import Path
import secrets

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from sqlalchemy import or_, text
from werkzeug.security import check_password_hash, generate_password_hash

from models import AuditLog, Feedback, Ticket, TicketComment, TicketEvent, User, db

APP_VERSION = "0.5 Public Beta"
APP_BUILD = "PB-001"
FEEDBACK_CATEGORIES = ["Bug", "Feature Request", "UX Improvement", "Performance", "Other"]
FEEDBACK_STATUSES = ["New", "Reviewed", "Planned", "Closed"]
ROLES = ["admin", "it_manager", "technician", "store_manager", "readonly", "user"]
AGENT_ROLES = ["admin", "it_manager", "technician"]
TICKET_STATUSES = ["New", "Open", "In Progress", "Pending User", "Pending Vendor", "Resolved", "Closed"]
TICKET_PRIORITIES = ["Low", "Medium", "High", "Critical"]

def load_secret_key():
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return env_key

    instance_dir = Path(__file__).resolve().parent / "instance"
    instance_dir.mkdir(parents=True, exist_ok=True)
    secret_file = instance_dir / ".secret_key"
    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip()

    key = secrets.token_hex(64)
    secret_file.write_text(key, encoding="utf-8")
    try:
        secret_file.chmod(0o600)
    except OSError:
        pass
    return key


app = Flask(__name__)
app.config["SECRET_KEY"] = load_secret_key()
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///slytherdesk.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"


@app.context_processor
def inject_globals():
    return {
        "APP_VERSION": APP_VERSION,
        "APP_BUILD": APP_BUILD,
        "FEEDBACK_CATEGORIES": FEEDBACK_CATEGORIES,
        "FEEDBACK_STATUSES": FEEDBACK_STATUSES,
        "ROLES": ROLES,
        "AGENT_ROLES": AGENT_ROLES,
        "TICKET_STATUSES": TICKET_STATUSES,
        "TICKET_PRIORITIES": TICKET_PRIORITIES,
    }


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def audit(action, entity="", entity_id=None):
    uid = current_user.id if getattr(current_user, "is_authenticated", False) else None
    db.session.add(AuditLog(user_id=uid, action=action, entity=entity, entity_id=entity_id))
    db.session.commit()


def add_event(ticket, event_type, message, *, internal=False, user_id=None):
    if user_id is None and getattr(current_user, "is_authenticated", False):
        user_id = current_user.id
    db.session.add(
        TicketEvent(
            ticket_id=ticket.id,
            user_id=user_id,
            event_type=event_type,
            message=message,
            is_internal=internal,
        )
    )


def admin_required():
    if current_user.role != "admin":
        flash("Administrator access required.")
        return False
    return True


def can_view_ticket(ticket):
    if current_user.role in ["admin", "it_manager", "readonly", "store_manager"]:
        return True
    if current_user.role == "technician":
        return ticket.assigned_to == current_user.id
    return ticket.created_by == current_user.id


def assign_ticket_number(ticket):
    if not ticket.ticket_number:
        year = ticket.created_at.year if ticket.created_at else datetime.utcnow().year
        ticket.ticket_number = f"SD-{year}-{ticket.id:06d}"


def ensure_schema():
    """SQLite-safe migrations for v0.5 without deleting existing beta data."""
    rows = db.session.execute(text("PRAGMA table_info(ticket)")).fetchall()
    existing_columns = {row[1] for row in rows}
    migrations = {
        "ticket_number": "ALTER TABLE ticket ADD COLUMN ticket_number VARCHAR(32)",
        "resolution": "ALTER TABLE ticket ADD COLUMN resolution TEXT DEFAULT ''",
        "root_cause": "ALTER TABLE ticket ADD COLUMN root_cause TEXT DEFAULT ''",
        "closed_at": "ALTER TABLE ticket ADD COLUMN closed_at DATETIME",
    }
    for column, statement in migrations.items():
        if column not in existing_columns:
            db.session.execute(text(statement))
            db.session.commit()

    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_ticket_ticket_number ON ticket (ticket_number)"))
    db.session.commit()
    db.create_all()  # Creates the new ticket_event table.


def initialize_database():
    db.create_all()
    ensure_schema()

    for ticket in Ticket.query.all():
        if not ticket.ticket_number:
            assign_ticket_number(ticket)
        if ticket.status == "Closed" and ticket.closed_at is None:
            ticket.closed_at = ticket.updated_at or datetime.utcnow()
        if not TicketEvent.query.filter_by(ticket_id=ticket.id).first():
            add_event(ticket, "created", f"Request {ticket.display_number} was created.", user_id=ticket.created_by)
    db.session.commit()


with app.app_context():
    initialize_database()


@app.before_request
def require_initial_setup():
    if request.endpoint in {"setup", "health", "static"}:
        return None
    if User.query.count() == 0:
        return redirect(url_for("setup"))
    return None


@app.route("/setup", methods=["GET", "POST"])
def setup():
    if User.query.count() > 0:
        return redirect(url_for("dashboard") if current_user.is_authenticated else url_for("login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(username) < 3 or not full_name:
            flash("Username must be at least 3 characters and full name is required.")
            return redirect(url_for("setup"))
        if len(password) < 12:
            flash("Administrator password must be at least 12 characters.")
            return redirect(url_for("setup"))
        if password != confirm_password:
            flash("Passwords do not match.")
            return redirect(url_for("setup"))
        if User.query.count() > 0:
            return redirect(url_for("login"))

        admin = User(
            username=username,
            full_name=full_name,
            email=email,
            role="admin",
            password_hash=generate_password_hash(password),
            is_active=True,
        )
        db.session.add(admin)
        db.session.commit()
        db.session.add(AuditLog(user_id=admin.id, action="Created initial administrator", entity="user", entity_id=admin.id))
        db.session.commit()
        login_user(admin)
        flash("Initial administrator created. Welcome to SlytherDesk Public Beta.")
        return redirect(url_for("dashboard"))

    return render_template("setup.html")


@app.route("/")
def index():
    return redirect(url_for("dashboard") if current_user.is_authenticated else url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        if not user or not check_password_hash(user.password_hash, password):
            flash("Wrong username or password.")
            return redirect(url_for("login"))
        if not user.is_active:
            flash("This user is disabled.")
            return redirect(url_for("login"))
        login_user(user)
        user.last_login = datetime.utcnow()
        db.session.commit()
        audit("Logged in", "user", user.id)
        return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    audit("Logged out", "user", current_user.id)
    logout_user()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    priority = request.args.get("priority", "")
    query = Ticket.query

    if current_user.role == "technician":
        query = query.filter_by(assigned_to=current_user.id)
    elif current_user.role == "user":
        query = query.filter_by(created_by=current_user.id)

    if q:
        query = query.filter(
            or_(
                Ticket.ticket_number.contains(q),
                Ticket.title.contains(q),
                Ticket.description.contains(q),
                Ticket.store.contains(q),
                Ticket.asset.contains(q),
                Ticket.category.contains(q),
                Ticket.resolution.contains(q),
                Ticket.root_cause.contains(q),
            )
        )
    if status:
        query = query.filter_by(status=status)
    if priority:
        query = query.filter_by(priority=priority)

    tickets = query.order_by(Ticket.updated_at.desc()).all()
    visible_tickets = query.order_by(Ticket.updated_at.desc()).all() if not (q or status or priority) else tickets
    stats = {
        "total": len(visible_tickets),
        "new": len([t for t in visible_tickets if t.status == "New"]),
        "open": len([t for t in visible_tickets if t.status == "Open"]),
        "progress": len([t for t in visible_tickets if t.status == "In Progress"]),
        "critical": len([t for t in visible_tickets if t.priority == "Critical" and t.status != "Closed"]),
        "closed": len([t for t in visible_tickets if t.status == "Closed"]),
    }
    return render_template("dashboard.html", tickets=tickets, stats=stats, q=q, status=status, priority=priority)


@app.route("/tickets/new", methods=["GET", "POST"])
@login_required
def new_ticket():
    if current_user.role in ["readonly"]:
        flash("Your role cannot create requests.")
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        ticket = Ticket(
            title=request.form["title"].strip(),
            description=request.form["description"].strip(),
            priority=request.form["priority"],
            category=request.form.get("category", "").strip() or "General",
            store=request.form.get("store", "").strip(),
            asset=request.form.get("asset", "").strip(),
            status="New",
            created_by=current_user.id,
        )
        db.session.add(ticket)
        db.session.commit()
        assign_ticket_number(ticket)
        add_event(ticket, "created", f"Request {ticket.display_number} was created.")
        db.session.commit()
        audit(f"Created ticket {ticket.display_number}", "ticket", ticket.id)
        return redirect(url_for("ticket_detail", ticket_id=ticket.id))
    return render_template("new_ticket.html")


@app.route("/tickets/<int:ticket_id>")
@login_required
def ticket_detail(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    if not can_view_ticket(ticket):
        flash("You do not have access to this request.")
        return redirect(url_for("dashboard"))

    agents = User.query.filter(User.role.in_(AGENT_ROLES), User.is_active.is_(True)).order_by(User.full_name).all()
    comment_query = TicketComment.query.filter_by(ticket_id=ticket.id)
    event_query = TicketEvent.query.filter_by(ticket_id=ticket.id)
    if current_user.role not in AGENT_ROLES:
        comment_query = comment_query.filter_by(is_internal=False)
        event_query = event_query.filter_by(is_internal=False)

    comments = comment_query.order_by(TicketComment.created_at.asc()).all()
    events = event_query.order_by(TicketEvent.created_at.asc()).all()
    users = {user.id: user for user in User.query.all()}
    read_only = ticket.is_closed and current_user.role != "admin"
    return render_template(
        "ticket_detail.html",
        ticket=ticket,
        technicians=agents,
        comments=comments,
        events=events,
        users=users,
        read_only=read_only,
    )


@app.post("/tickets/<int:ticket_id>/update")
@login_required
def update_ticket(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    if not can_view_ticket(ticket):
        return redirect(url_for("dashboard"))
    if current_user.role not in AGENT_ROLES:
        flash("Only support agents can update requests.")
        return redirect(url_for("ticket_detail", ticket_id=ticket.id))
    if ticket.is_closed and current_user.role != "admin":
        flash("Closed requests are read-only. Only an administrator can reopen them.")
        return redirect(url_for("ticket_detail", ticket_id=ticket.id))

    new_status = request.form.get("status", ticket.status)
    new_priority = request.form.get("priority", ticket.priority)
    resolution = request.form.get("resolution", "").strip()
    root_cause = request.form.get("root_cause", "").strip()

    if new_status == "Closed" and not resolution:
        flash("Resolution is required before closing a request.")
        return redirect(url_for("ticket_detail", ticket_id=ticket.id))

    old_status = ticket.status
    old_priority = ticket.priority
    old_assigned_to = ticket.assigned_to

    ticket.status = new_status
    ticket.priority = new_priority
    ticket.resolution = resolution
    ticket.root_cause = root_cause
    ticket.updated_at = datetime.utcnow()

    if current_user.role in ["admin", "it_manager"]:
        assigned_to = request.form.get("assigned_to")
        ticket.assigned_to = int(assigned_to) if assigned_to else None

    if new_status == "Closed" and old_status != "Closed":
        ticket.closed_at = datetime.utcnow()
        add_event(ticket, "closed", f"Request was closed by {current_user.full_name}.")
    elif old_status != new_status:
        add_event(ticket, "status", f"Status changed from {old_status} to {new_status}.")

    if old_priority != new_priority:
        add_event(ticket, "priority", f"Priority changed from {old_priority} to {new_priority}.")

    if old_assigned_to != ticket.assigned_to:
        assigned_user = db.session.get(User, ticket.assigned_to) if ticket.assigned_to else None
        add_event(ticket, "assignment", f"Assigned agent changed to {assigned_user.full_name if assigned_user else 'Unassigned'}.")

    db.session.commit()
    audit(f"Updated ticket {ticket.display_number}", "ticket", ticket.id)
    flash("Request updated.")
    return redirect(url_for("ticket_detail", ticket_id=ticket.id))


@app.post("/tickets/<int:ticket_id>/reopen")
@login_required
def reopen_ticket(ticket_id):
    if current_user.role != "admin":
        flash("Only an administrator can reopen a closed request.")
        return redirect(url_for("dashboard"))
    ticket = Ticket.query.get_or_404(ticket_id)
    if not ticket.is_closed:
        flash("This request is not closed.")
        return redirect(url_for("ticket_detail", ticket_id=ticket.id))
    ticket.status = "Open"
    ticket.closed_at = None
    ticket.updated_at = datetime.utcnow()
    add_event(ticket, "reopened", f"Request was reopened by {current_user.full_name}.")
    db.session.commit()
    audit(f"Reopened ticket {ticket.display_number}", "ticket", ticket.id)
    flash("Request reopened.")
    return redirect(url_for("ticket_detail", ticket_id=ticket.id))


@app.post("/tickets/<int:ticket_id>/comment")
@login_required
def add_comment(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    if not can_view_ticket(ticket):
        return redirect(url_for("dashboard"))
    if ticket.is_closed and current_user.role != "admin":
        flash("Closed requests are read-only.")
        return redirect(url_for("ticket_detail", ticket_id=ticket.id))

    body = request.form.get("body", "").strip()
    internal = bool(request.form.get("is_internal")) and current_user.role in AGENT_ROLES
    if body:
        db.session.add(TicketComment(ticket_id=ticket.id, user_id=current_user.id, body=body, is_internal=internal))
        ticket.updated_at = datetime.utcnow()
        add_event(ticket, "internal_note" if internal else "comment", f"{'Internal note' if internal else 'Public reply'} added by {current_user.full_name}.", internal=internal)
        db.session.commit()
        audit(f"Added {'internal note' if internal else 'comment'} to ticket {ticket.display_number}", "ticket", ticket.id)
    return redirect(url_for("ticket_detail", ticket_id=ticket.id))


@app.route("/admin/users", methods=["GET", "POST"])
@login_required
def users():
    if not admin_required():
        return redirect(url_for("dashboard"))
    q = request.args.get("q", "").strip()
    role = request.args.get("role", "")
    query = User.query
    if q:
        query = query.filter(or_(User.username.contains(q), User.full_name.contains(q), User.email.contains(q)))
    if role:
        query = query.filter_by(role=role)
    if request.method == "POST":
        username = request.form["username"].strip()
        if User.query.filter_by(username=username).first():
            flash("Username already exists.")
            return redirect(url_for("users"))
        user = User(
            username=username,
            full_name=request.form["full_name"].strip(),
            email=request.form.get("email", "").strip(),
            role=request.form["role"],
            password_hash=generate_password_hash(request.form["password"]),
            is_active=True,
        )
        db.session.add(user)
        db.session.commit()
        audit(f"Created user {user.username}", "user", user.id)
        return redirect(url_for("users"))
    return render_template("users.html", users=query.order_by(User.id.asc()).all(), q=q, role=role)


@app.route("/admin/users/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
def edit_user(user_id):
    if not admin_required():
        return redirect(url_for("dashboard"))
    user = User.query.get_or_404(user_id)
    if request.method == "POST":
        old = f"{user.full_name}/{user.email}/{user.role}/{user.is_active}"
        user.full_name = request.form["full_name"].strip()
        user.email = request.form.get("email", "").strip()
        user.role = request.form["role"]
        user.is_active = bool(request.form.get("is_active"))
        db.session.commit()
        audit(f"Edited user {user.username} from {old} to {user.full_name}/{user.email}/{user.role}/{user.is_active}", "user", user.id)
        return redirect(url_for("users"))
    return render_template("edit_user.html", target=user)


@app.post("/admin/users/<int:user_id>/toggle")
@login_required
def toggle_user(user_id):
    if not admin_required():
        return redirect(url_for("dashboard"))
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("You cannot disable your own account.")
        return redirect(url_for("users"))
    user.is_active = not user.is_active
    db.session.commit()
    audit(f"Toggled user {user.username} to {user.is_active}", "user", user.id)
    return redirect(url_for("users"))


@app.post("/admin/users/<int:user_id>/password")
@login_required
def change_password(user_id):
    if not admin_required():
        return redirect(url_for("dashboard"))
    user = User.query.get_or_404(user_id)
    new_password = request.form.get("password", "").strip()
    if new_password:
        user.password_hash = generate_password_hash(new_password)
        db.session.commit()
        audit(f"Changed password for {user.username}", "user", user.id)
    return redirect(url_for("users"))


@app.post("/admin/users/<int:user_id>/delete")
@login_required
def delete_user(user_id):
    if not admin_required():
        return redirect(url_for("dashboard"))
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("You cannot delete your own account.")
        return redirect(url_for("users"))
    referenced = Ticket.query.filter(or_(Ticket.created_by == user.id, Ticket.assigned_to == user.id)).first()
    if referenced:
        flash("User cannot be deleted because they are linked to requests. Disable the account instead.")
        return redirect(url_for("users"))
    username = user.username
    db.session.delete(user)
    db.session.commit()
    audit(f"Deleted user {username}", "user", user_id)
    return redirect(url_for("users"))


@app.route("/feedback", methods=["GET", "POST"])
@login_required
def feedback_center():
    if request.method == "POST":
        category = request.form.get("category", "Other")
        if category not in FEEDBACK_CATEGORIES:
            category = "Other"
        title = request.form.get("title", "").strip()
        body = request.form.get("body", "").strip()
        if not title or not body:
            flash("Title and feedback description are required.")
            return redirect(url_for("feedback_center"))
        item = Feedback(category=category, title=title, body=body, created_by=current_user.id)
        db.session.add(item)
        db.session.commit()
        audit(f"Submitted feedback #{item.id}: {item.category}", "feedback", item.id)
        flash("Thank you. Your feedback has been saved and will help shape SlytherDesk.")
        return redirect(url_for("feedback_center"))

    query = Feedback.query
    if current_user.role != "admin":
        query = query.filter_by(created_by=current_user.id)
    feedback_items = query.order_by(Feedback.created_at.desc()).all()
    all_items = Feedback.query.all() if current_user.role == "admin" else feedback_items
    stats = {category: len([x for x in all_items if x.category == category]) for category in FEEDBACK_CATEGORIES}
    users_map = {u.id: u for u in User.query.all()}
    return render_template("feedback.html", feedback_items=feedback_items, stats=stats, users=users_map)


@app.post("/feedback/<int:feedback_id>/status")
@login_required
def update_feedback_status(feedback_id):
    if current_user.role != "admin":
        flash("Administrator access required.")
        return redirect(url_for("feedback_center"))
    item = Feedback.query.get_or_404(feedback_id)
    status = request.form.get("status", "New")
    if status not in FEEDBACK_STATUSES:
        flash("Invalid feedback status.")
        return redirect(url_for("feedback_center"))
    old_status = item.status
    item.status = status
    item.updated_at = datetime.utcnow()
    db.session.commit()
    audit(f"Feedback #{item.id} changed from {old_status} to {status}", "feedback", item.id)
    flash("Feedback status updated.")
    return redirect(url_for("feedback_center"))


@app.route("/whats-new")
@login_required
def whats_new():
    return render_template("whats_new.html")


@app.route("/about")
@login_required
def about():
    return render_template("about.html")


@app.route("/audit")
@login_required
def audit_page():
    if current_user.role != "admin":
        return redirect(url_for("dashboard"))
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(150).all()
    return render_template("audit.html", logs=logs, users={user.id: user for user in User.query.all()})


@app.get("/health")
def health():
    return {"status": "ok", "version": APP_VERSION, "build": APP_BUILD}


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
