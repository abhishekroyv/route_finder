import math
import os
import secrets
from functools import wraps

import mysql.connector
from mysql.connector import pooling
import requests
from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "1234")

DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", "1234"),  
    "database": os.environ.get("DB_NAME", "route_finder"),
}

# OpenStreetMap-based public routing servers (one per travel mode)
ROUTING = {
    "driving": "routed-car",
    "cycling": "routed-bike",
    "walking": "routed-foot",
}
HEADERS = {"User-Agent": "RouteCompare/1.0 (learning project)"}

_pool = None


# ---------- database ----------
def get_pool():
    global _pool
    if _pool is None:
        _pool = pooling.MySQLConnectionPool(pool_name="rf", pool_size=5, **DB_CONFIG)
    return _pool


def query(sql, params=(), one=False, write=False):
    conn = get_pool().get_connection()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params)
        if write:
            conn.commit()
            return cur.lastrowid
        rows = cur.fetchall()
        return (rows[0] if rows else None) if one else rows
    finally:
        conn.close()


# ---------- security helpers ----------
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token") or ""
        if not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, "Invalid CSRF token")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                return jsonify(error="Please log in first."), 401
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


# ---------- auth ----------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if len(username) < 3 or "@" not in email or len(password) < 8:
            flash("Use a username of 3+ characters, a valid email, and a password of 8+ characters.")
        elif query("SELECT id FROM users WHERE username=%s OR email=%s",
                   (username, email), one=True):
            flash("That username or email is already registered.")
        else:
            query("INSERT INTO users (username, email, password_hash) VALUES (%s,%s,%s)",
                  (username, email, generate_password_hash(password)), write=True)
            flash("Account created. Log in to continue.")
            return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        user = query("SELECT * FROM users WHERE username=%s", (username,), one=True)
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))
        flash("Wrong username or password.")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------- routing ----------
def geocode(text):
    r = requests.get("https://nominatim.openstreetmap.org/search",
                     params={"q": text, "format": "json", "limit": 1},
                     headers=HEADERS, timeout=10)
    r.raise_for_status()
    data = r.json()
    if not data:
        return None
    return float(data[0]["lat"]), float(data[0]["lon"]), data[0]["display_name"]


def haversine_km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2 +
         math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(h))


def fetch_routes(src, dst, mode):
    url = (f"https://routing.openstreetmap.de/{ROUTING[mode]}/route/v1/driving/"
           f"{src[1]},{src[0]};{dst[1]},{dst[0]}")
    r = requests.get(url, params={"overview": "full", "geometries": "geojson",
                                  "alternatives": "true", "steps": "true"},
                     headers=HEADERS, timeout=20)
    r.raise_for_status()
    data = r.json()
    if data.get("code") != "Ok":
        return []
    routes = []
    for i, rt in enumerate(data["routes"]):
        roads = {}
        for leg in rt["legs"]:
            for step in leg["steps"]:
                if step.get("name"):
                    roads[step["name"]] = roads.get(step["name"], 0) + step["distance"]
        via = [n for n, _ in sorted(roads.items(), key=lambda kv: -kv[1])[:3]]
        routes.append({
            "id": i,
            "distance_km": round(rt["distance"] / 1000, 2),
            "duration_min": round(rt["duration"] / 60, 1),
            "via": via,
            "geometry": rt["geometry"],
        })
    shortest = min(routes, key=lambda x: x["distance_km"])["id"]
    fastest = min(routes, key=lambda x: x["duration_min"])["id"]
    for rt in routes:
        rt["is_shortest"] = rt["id"] == shortest
        rt["is_fastest"] = rt["id"] == fastest
    routes.sort(key=lambda x: x["distance_km"])
    return routes


@app.route("/api/routes", methods=["POST"])
@login_required
def api_routes():
    body = request.get_json(silent=True) or {}
    source = (body.get("source") or "").strip()
    destination = (body.get("destination") or "").strip()
    mode = body.get("mode", "driving")
    if not source or not destination or mode not in ROUTING:
        return jsonify(error="Enter a start, a destination, and a travel mode."), 400
    try:
        src, dst = geocode(source), geocode(destination)
        if not src:
            return jsonify(error=f"Couldn't find “{source}”. Try adding the city or country."), 404
        if not dst:
            return jsonify(error=f"Couldn't find “{destination}”. Try adding the city or country."), 404
        routes = fetch_routes(src, dst, mode)
    except requests.RequestException:
        return jsonify(error="The map service didn't respond. Try again in a moment."), 502
    if not routes:
        return jsonify(error=f"No {mode} route exists between these places."), 404

    query("INSERT INTO searches (user_id, source, destination, mode, shortest_km, route_count) "
          "VALUES (%s,%s,%s,%s,%s,%s)",
          (session["user_id"], source, destination, mode, routes[0]["distance_km"], len(routes)),
          write=True)
    return jsonify(
        source={"lat": src[0], "lon": src[1], "name": src[2]},
        destination={"lat": dst[0], "lon": dst[1], "name": dst[2]},
        straight_line_km=round(haversine_km(src, dst), 2),
        routes=routes,
    )


@app.route("/")
@login_required
def dashboard():
    history = query("SELECT source, destination, mode, shortest_km FROM searches "
                    "WHERE user_id=%s ORDER BY id DESC LIMIT 6", (session["user_id"],))
    return render_template("dashboard.html", history=history)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
