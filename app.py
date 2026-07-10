from flask import Flask, render_template, request, redirect, url_for, flash
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import or_, text
from datetime import datetime
import os
from models import db, User, Ticket, TicketComment, AuditLog

APP_VERSION = "0.4.0"
ROLES = ["admin", "it_manager", "technician", "store_manager", "readonly", "user"]
AGENT_ROLES = ["admin", "it_manager", "technician"]

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "slytherdesk-v04-secret")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///slytherdesk.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"


@app.context_processor
def inject_globals():
    return {"APP_VERSION": APP_VERSION, "ROLES": ROLES, "AGENT_ROLES": AGENT_ROLES}


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


def audit(action, entity="", entity_id=None):
    uid = current_user.id if getattr(current_user, "is_authenticated", False) else None
    db.session.add(AuditLog(user_id=uid, action=action, entity=entity, entity_id=entity_id))
    db.session.commit()


def admin_required():
    if current_user.role != "admin":
        flash("Administrator access required.")
        return False
    return True


def assign_ticket_number(ticket):
    if not ticket.ticket_number:
        year = ticket.created_at.year if ticket.created_at else datetime.utcnow().year
        ticket.ticket_number = f"SD-{year}-{ticket.id:06d}"


def ensure_schema():
    """Small SQLite-safe migrations for early releases."""
    rows = db.session.execute(text("PRAGMA table_info(ticket)")).fetchall()
    existing_columns = {row[1] for row in rows}
    if "ticket_number" not in existing_columns:
        db.session.execute(text("ALTER TABLE ticket ADD COLUMN ticket_number VARCHAR(32)"))
        db.session.commit()
    try:
        db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_ticket_ticket_number ON ticket (ticket_number)"))
        db.session.commit()
    except Exception:
        db.session.rollback()


def seed():
    db.create_all()
    ensure_schema()

    if not User.query.filter_by(username="admin").first():
        users = [
            User(username="admin", full_name="System Administrator", email="admin@slytherdesk.local", role="admin", password_hash=generate_password_hash("admin123")),
            User(username="agent", full_name="Demo Support Agent", email="agent@slytherdesk.local", role="technician", password_hash=generate_password_hash("agent123")),
            User(username="requester", full_name="Demo Requester", email="requester@slytherdesk.local", role="user", password_hash=generate_password_hash("user123")),
        ]
        db.session.add_all(users)
        db.session.commit()

    if Ticket.query.count() == 0:
        admin = User.query.filter_by(username="admin").first()
        agent = User.query.filter_by(username="agent").first() or User.query.filter_by(username="tech").first()
        t = Ticket(
            title="Microsoft 365 mailbox access issue",
            description="Requester cannot access mailbox after password reset. Business email service is affected.",
            status="Open",
            priority="High",
            category="Email / Collaboration",
            store="Headquarters Athens",
            asset="Microsoft 365 Account",
            created_by=admin.id,
            assigned_to=agent.id if agent else None,
        )
        db.session.add(t)
        db.session.commit()
        assign_ticket_number(t)
        db.session.commit()
        db.session.add(TicketComment(ticket_id=t.id, user_id=admin.id, body="Initial enterprise demo incident created for presentation.", is_internal=False))
        db.session.add(AuditLog(user_id=admin.id, action=f"Created demo ticket {t.display_number}", entity="ticket", entity_id=t.id))
        db.session.commit()

    for t in Ticket.query.all():
        if not t.ticket_number:
            assign_ticket_number(t)
    db.session.commit()


with app.app_context():
    seed()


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
    if current_user.role == "user":
        query = query.filter_by(created_by=current_user.id)
    if q:
        query = query.filter(or_(
            Ticket.ticket_number.contains(q),
            Ticket.title.contains(q),
            Ticket.description.contains(q),
            Ticket.store.contains(q),
            Ticket.asset.contains(q),
            Ticket.category.contains(q),
        ))
    if status:
        query = query.filter_by(status=status)
    if priority:
        query = query.filter_by(priority=priority)
    tickets = query.order_by(Ticket.created_at.desc()).all()
    all_tickets = Ticket.query.all()
    stats = {
        "total": len(all_tickets),
        "open": len([t for t in all_tickets if t.status == "Open"]),
        "progress": len([t for t in all_tickets if t.status == "In Progress"]),
        "critical": len([t for t in all_tickets if t.priority == "Critical"]),
        "closed": len([t for t in all_tickets if t.status == "Closed"]),
    }
    return render_template("dashboard.html", tickets=tickets, stats=stats, q=q, status=status, priority=priority)


@app.route("/tickets/new", methods=["GET", "POST"])
@login_required
def new_ticket():
    if request.method == "POST":
        t = Ticket(
            title=request.form["title"],
            description=request.form["description"],
            priority=request.form["priority"],
            category=request.form["category"],
            store=request.form["store"],
            asset=request.form["asset"],
            created_by=current_user.id,
        )
        db.session.add(t)
        db.session.commit()
        assign_ticket_number(t)
        db.session.commit()
        audit(f"Created ticket {t.display_number}", "ticket", t.id)
        return redirect(url_for("ticket_detail", ticket_id=t.id))
    return render_template("new_ticket.html")


@app.route("/tickets/<int:ticket_id>")
@login_required
def ticket_detail(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    if current_user.role == "user" and ticket.created_by != current_user.id:
        return redirect(url_for("dashboard"))
    if current_user.role == "technician" and ticket.assigned_to != current_user.id:
        return redirect(url_for("dashboard"))
    agents = User.query.filter(User.role.in_(AGENT_ROLES), User.is_active.is_(True)).all()
    comments = TicketComment.query.filter_by(ticket_id=ticket.id).order_by(TicketComment.created_at.asc()).all()
    users = {u.id: u for u in User.query.all()}
    return render_template("ticket_detail.html", ticket=ticket, technicians=agents, comments=comments, users=users)


@app.post("/tickets/<int:ticket_id>/update")
@login_required
def update_ticket(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    if current_user.role in AGENT_ROLES:
        old = f"{ticket.status}/{ticket.priority}/{ticket.assigned_to}"
        ticket.status = request.form["status"]
        ticket.priority = request.form["priority"]
        ticket.updated_at = datetime.utcnow()
        if current_user.role in ["admin", "it_manager"]:
            assigned_to = request.form.get("assigned_to")
            ticket.assigned_to = int(assigned_to) if assigned_to else None
        db.session.commit()
        audit(f"Updated ticket {ticket.display_number} from {old} to {ticket.status}/{ticket.priority}/{ticket.assigned_to}", "ticket", ticket.id)
    return redirect(url_for("ticket_detail", ticket_id=ticket.id))


@app.post("/tickets/<int:ticket_id>/comment")
@login_required
def add_comment(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    internal = bool(request.form.get("is_internal")) and current_user.role in AGENT_ROLES
    body = request.form.get("body", "").strip()
    if body:
        db.session.add(TicketComment(ticket_id=ticket.id, user_id=current_user.id, body=body, is_internal=internal))
        ticket.updated_at = datetime.utcnow()
        db.session.commit()
        audit(f"Added comment to ticket {ticket.display_number}", "ticket", ticket.id)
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
        u = User(
            username=username,
            full_name=request.form["full_name"],
            email=request.form.get("email", ""),
            role=request.form["role"],
            password_hash=generate_password_hash(request.form["password"]),
            is_active=True,
        )
        db.session.add(u)
        db.session.commit()
        audit(f"Created user {u.username}", "user", u.id)
        return redirect(url_for("users"))
    return render_template("users.html", users=query.order_by(User.id.asc()).all(), q=q, role=role)


@app.route("/admin/users/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
def edit_user(user_id):
    if not admin_required():
        return redirect(url_for("dashboard"))
    u = User.query.get_or_404(user_id)
    if request.method == "POST":
        old = f"{u.full_name}/{u.email}/{u.role}/{u.is_active}"
        u.full_name = request.form["full_name"]
        u.email = request.form.get("email", "")
        u.role = request.form["role"]
        u.is_active = bool(request.form.get("is_active"))
        db.session.commit()
        audit(f"Edited user {u.username} from {old} to {u.full_name}/{u.email}/{u.role}/{u.is_active}", "user", u.id)
        return redirect(url_for("users"))
    return render_template("edit_user.html", target=u)


@app.post("/admin/users/<int:user_id>/toggle")
@login_required
def toggle_user(user_id):
    if not admin_required():
        return redirect(url_for("dashboard"))
    u = User.query.get_or_404(user_id)
    if u.id == current_user.id:
        flash("You cannot disable your own account.")
        return redirect(url_for("users"))
    u.is_active = not u.is_active
    db.session.commit()
    audit(f"Toggled user {u.username} to {u.is_active}", "user", u.id)
    return redirect(url_for("users"))


@app.post("/admin/users/<int:user_id>/password")
@login_required
def change_password(user_id):
    if not admin_required():
        return redirect(url_for("dashboard"))
    u = User.query.get_or_404(user_id)
    new_password = request.form.get("password", "").strip()
    if new_password:
        u.password_hash = generate_password_hash(new_password)
        db.session.commit()
        audit(f"Changed password for {u.username}", "user", u.id)
    return redirect(url_for("users"))


@app.route("/audit")
@login_required
def audit_page():
    if current_user.role != "admin":
        return redirect(url_for("dashboard"))
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(150).all()
    return render_template("audit.html", logs=logs, users={u.id: u for u in User.query.all()})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
