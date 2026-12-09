import base64
import io
import os
import re
import sqlite3
from datetime import datetime
from functools import wraps

import qrcode
from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from blockchain import Blockchain

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data", "users.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-in-production")
app.config["BLOCKCHAIN_PATH"] = os.environ.get("CHAIN_PATH")  # optional override (tests)

blockchain = Blockchain(app.config["BLOCKCHAIN_PATH"]) if app.config["BLOCKCHAIN_PATH"] else Blockchain()


# ---------- database (manufacturer accounts only) ----------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db:
        db.close()


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "CREATE TABLE IF NOT EXISTS manufacturers ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "company TEXT NOT NULL, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL)"
    )
    con.commit()
    con.close()


init_db()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user" not in session:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


# ---------- helpers ----------
def make_qr_base64(text):
    img = qrcode.make(text)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def verify_url(product_id, block_hash):
    return url_for("verify", pid=product_id, h=block_hash, _external=True)


# ---------- manufacturer module ----------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        company = request.form["company"].strip()
        username = request.form["username"].strip()
        password = request.form["password"]
        if not (company and username and len(password) >= 6):
            flash("Fill all fields (password min 6 characters).", "error")
            return render_template("register.html")
        try:
            db = get_db()
            db.execute(
                "INSERT INTO manufacturers (company, username, password) VALUES (?,?,?)",
                (company, username, generate_password_hash(password)),
            )
            db.commit()
        except sqlite3.IntegrityError:
            flash("Username already exists.", "error")
            return render_template("register.html")
        flash("Registered! Please log in.", "success")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        row = get_db().execute(
            "SELECT * FROM manufacturers WHERE username=?", (request.form["username"].strip(),)
        ).fetchone()
        if row and check_password_hash(row["password"], request.form["password"]):
            session["user"] = row["username"]
            session["company"] = row["company"]
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/dashboard", methods=["GET", "POST"])
@login_required
def dashboard():
    if request.method == "POST":
        pid = request.form["product_id"].strip()
        name = request.form["name"].strip()
        batch = request.form["batch"].strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", pid):
            flash("Product ID: letters, numbers, - or _ only (max 40).", "error")
        elif not name:
            flash("Product name is required.", "error")
        elif blockchain.find_product(pid):
            flash("This Product ID is already registered on the blockchain.", "error")
        else:
            block = blockchain.add_product(
                {
                    "product_id": pid,
                    "name": name,
                    "company": session["company"],
                    "manufacturer": session["user"],
                    "batch": batch,
                    "manufactured_on": request.form["mfg_date"] or datetime.now().strftime("%Y-%m-%d"),
                }
            )
            flash(f"Product added to block #{block.index}.", "success")
            return redirect(url_for("product_qr", pid=pid))
    mine = [b for b in blockchain.chain[1:] if b.data.get("manufacturer") == session["user"]]
    return render_template("dashboard.html", blocks=reversed(mine))


@app.route("/product/<pid>/qr")
@login_required
def product_qr(pid):
    block = blockchain.find_product(pid)
    if not block or block.data["manufacturer"] != session["user"]:
        flash("Product not found.", "error")
        return redirect(url_for("dashboard"))
    url = verify_url(pid, block.hash)
    return render_template("qr.html", block=block, qr=make_qr_base64(url), url=url)


# ---------- consumer module ----------
@app.route("/scan")
def scan():
    return render_template("scan.html")


@app.route("/verify")
def verify():
    pid = request.args.get("pid", "").strip()
    given_hash = request.args.get("h", "").strip()
    if not pid:
        return render_template("verify.html", status="empty")

    chain_ok, chain_msg = blockchain.is_valid()
    if not chain_ok:
        return render_template("verify.html", status="tampered", message=chain_msg)

    block = blockchain.find_product(pid)
    if block is None:
        return render_template("verify.html", status="fake", message="Product ID not found on the blockchain.")
    if given_hash and given_hash != block.hash:
        return render_template("verify.html", status="fake", message="QR hash does not match the blockchain record.")
    return render_template("verify.html", status="genuine", block=block, hash_checked=bool(given_hash))


@app.route("/chain")
def chain_view():
    ok, msg = blockchain.is_valid()
    return render_template("chain.html", chain=blockchain.chain, ok=ok, msg=msg)


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=True
    )
