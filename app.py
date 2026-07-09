from flask import Flask, render_template, request, redirect, url_for, flash
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import os
from models import db, User, Ticket, TicketComment, AuditLog

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "slytherdesk-v02-secret")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///slytherdesk.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

def audit(action, entity="", entity_id=None):
    uid = current_user.id if getattr(current_user, "is_authenticated", False) else None
    db.session.add(AuditLog(user_id=uid, action=action, entity=entity, entity_id=entity_id))
    db.session.commit()

def seed():
    db.create_all()
    if not User.query.filter_by(username="admin").first():
        admin = User(username="admin", full_name="System Administrator", email="admin@slytherdesk.local", role="admin", password_hash=generate_password_hash("admin123"))
        tech = User(username="tech", full_name="Demo Technician", email="tech@slytherdesk.local", role="technician", password_hash=generate_password_hash("tech123"))
        user = User(username="user", full_name="Demo User", email="user@slytherdesk.local", role="user", password_hash=generate_password_hash("user123"))
        db.session.add_all([admin, tech, user]); db.session.commit()
    if Ticket.query.count() == 0:
        admin = User.query.filter_by(username="admin").first(); tech = User.query.filter_by(username="tech").first()
        t = Ticket(title="Fiscal printer driver initialization failed", description="POS cannot complete sale because fiscal printer driver failed to initialize.", status="Open", priority="Critical", category="Fiscal Device", store="Sinsay Demo Store", asset="POS01 / Fiscal Printer", created_by=admin.id, assigned_to=tech.id)
        db.session.add(t); db.session.commit()
        db.session.add(TicketComment(ticket_id=t.id, user_id=admin.id, body="Initial demo incident created for presentation.", is_internal=False))
        db.session.add(AuditLog(user_id=admin.id, action="Created demo ticket", entity="ticket", entity_id=t.id)); db.session.commit()

with app.app_context():
    seed()

@app.route("/")
def index():
    return redirect(url_for("dashboard") if current_user.is_authenticated else url_for("login"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = User.query.filter_by(username=request.form.get("username", "").strip()).first()
        if not user or not check_password_hash(user.password_hash, request.form.get("password", "")):
            flash("Wrong username or password."); return redirect(url_for("login"))
        if not user.is_active:
            flash("This user is disabled."); return redirect(url_for("login"))
        login_user(user); audit("Logged in", "user", user.id)
        return redirect(url_for("dashboard"))
    return render_template("login.html")

@app.route("/logout")
@login_required
def logout():
    audit("Logged out", "user", current_user.id); logout_user(); return redirect(url_for("login"))

@app.route("/dashboard")
@login_required
def dashboard():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    priority = request.args.get("priority", "")
    query = Ticket.query
    if current_user.role == "technician": query = query.filter_by(assigned_to=current_user.id)
    if current_user.role == "user": query = query.filter_by(created_by=current_user.id)
    if q: query = query.filter(Ticket.title.contains(q) | Ticket.description.contains(q) | Ticket.store.contains(q) | Ticket.asset.contains(q))
    if status: query = query.filter_by(status=status)
    if priority: query = query.filter_by(priority=priority)
    tickets = query.order_by(Ticket.created_at.desc()).all()
    all_tickets = Ticket.query.all()
    stats = {
        "total": len(all_tickets), "open": len([t for t in all_tickets if t.status == "Open"]),
        "progress": len([t for t in all_tickets if t.status == "In Progress"]),
        "critical": len([t for t in all_tickets if t.priority == "Critical"]),
        "closed": len([t for t in all_tickets if t.status == "Closed"]),
    }
    return render_template("dashboard.html", tickets=tickets, stats=stats, q=q, status=status, priority=priority)

@app.route("/tickets/new", methods=["GET", "POST"])
@login_required
def new_ticket():
    if request.method == "POST":
        t = Ticket(title=request.form["title"], description=request.form["description"], priority=request.form["priority"], category=request.form["category"], store=request.form["store"], asset=request.form["asset"], created_by=current_user.id)
        db.session.add(t); db.session.commit(); audit(f"Created ticket #{t.id}", "ticket", t.id)
        return redirect(url_for("ticket_detail", ticket_id=t.id))
    return render_template("new_ticket.html")

@app.route("/tickets/<int:ticket_id>", methods=["GET", "POST"])
@login_required
def ticket_detail(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    if current_user.role == "user" and ticket.created_by != current_user.id: return redirect(url_for("dashboard"))
    if current_user.role == "technician" and ticket.assigned_to != current_user.id: return redirect(url_for("dashboard"))
    technicians = User.query.filter_by(role="technician", is_active=True).all()
    comments = TicketComment.query.filter_by(ticket_id=ticket.id).order_by(TicketComment.created_at.asc()).all()
    return render_template("ticket_detail.html", ticket=ticket, technicians=technicians, comments=comments)

@app.post("/tickets/<int:ticket_id>/update")
@login_required
def update_ticket(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    if current_user.role in ["admin", "technician"]:
        old = f"{ticket.status}/{ticket.priority}"
        ticket.status = request.form["status"]; ticket.priority = request.form["priority"]; ticket.updated_at = datetime.utcnow()
        if current_user.role == "admin":
            assigned_to = request.form.get("assigned_to"); ticket.assigned_to = int(assigned_to) if assigned_to else None
        db.session.commit(); audit(f"Updated ticket #{ticket.id} from {old} to {ticket.status}/{ticket.priority}", "ticket", ticket.id)
    return redirect(url_for("ticket_detail", ticket_id=ticket.id))

@app.post("/tickets/<int:ticket_id>/comment")
@login_required
def add_comment(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    internal = bool(request.form.get("is_internal")) and current_user.role in ["admin", "technician"]
    body = request.form.get("body", "").strip()
    if body:
        db.session.add(TicketComment(ticket_id=ticket.id, user_id=current_user.id, body=body, is_internal=internal))
        ticket.updated_at = datetime.utcnow(); db.session.commit(); audit(f"Added comment to ticket #{ticket.id}", "ticket", ticket.id)
    return redirect(url_for("ticket_detail", ticket_id=ticket.id))

@app.route("/admin/users", methods=["GET", "POST"])
@login_required
def users():
    if current_user.role != "admin": return redirect(url_for("dashboard"))
    if request.method == "POST":
        u = User(username=request.form["username"], full_name=request.form["full_name"], email=request.form.get("email", ""), role=request.form["role"], password_hash=generate_password_hash(request.form["password"]), is_active=True)
        db.session.add(u); db.session.commit(); audit(f"Created user {u.username}", "user", u.id)
        return redirect(url_for("users"))
    return render_template("users.html", users=User.query.order_by(User.id.asc()).all())

@app.post("/admin/users/<int:user_id>/toggle")
@login_required
def toggle_user(user_id):
    if current_user.role != "admin": return redirect(url_for("dashboard"))
    u = User.query.get_or_404(user_id); u.is_active = not u.is_active; db.session.commit(); audit(f"Toggled user {u.username}", "user", u.id)
    return redirect(url_for("users"))

@app.post("/admin/users/<int:user_id>/password")
@login_required
def change_password(user_id):
    if current_user.role != "admin": return redirect(url_for("dashboard"))
    u = User.query.get_or_404(user_id); u.password_hash = generate_password_hash(request.form["password"]); db.session.commit(); audit(f"Changed password for {u.username}", "user", u.id)
    return redirect(url_for("users"))

@app.route("/audit")
@login_required
def audit_page():
    if current_user.role != "admin": return redirect(url_for("dashboard"))
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(100).all()
    return render_template("audit.html", logs=logs, users={u.id:u for u in User.query.all()})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
