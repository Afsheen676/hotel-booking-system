import os
from datetime import date
from functools import wraps

import psycopg2
from dotenv import load_dotenv
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from psycopg2.extras import RealDictCursor
from werkzeug.security import check_password_hash

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "dev-secret-change-me")


def get_db():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return psycopg2.connect(database_url, cursor_factory=RealDictCursor)
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "hotel_booking_system"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
        cursor_factory=RealDictCursor,
    )


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated


def fetch_one(query, params=()):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(query, params)
        return cur.fetchone()
    finally:
        cur.close()
        conn.close()


def fetch_all(query, params=()):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(query, params)
        return cur.fetchall()
    finally:
        cur.close()
        conn.close()


def execute(query, params=()):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(query, params)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def get_table_columns(table_name):
    rows = fetch_all(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        """,
        (table_name,),
    )
    return {r["column_name"] for r in rows}


def pick_col(cols, candidates, fallback=None):
    for name in candidates:
        if name in cols:
            return name
    return fallback


def table_exists(table_name):
    row = fetch_one(
        """
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = %s
        """,
        (table_name,),
    )
    return bool(row)


def resolve_table_name(candidates):
    for name in candidates:
        if table_exists(name):
            return name
    return candidates[0]


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = fetch_one(
            """
            SELECT "StaffID", "HotelID", "FirstName", "LastName", "Role", "Email", "PasswordHash"
            FROM public."Staff"
            WHERE LOWER("Email") = LOWER(%s)
            """,
            (username,),
        )

        stored_hash = (user.get("PasswordHash") or "").strip() if user else ""
        if user and stored_hash and check_password_hash(stored_hash, password):
            session["user_id"] = user["StaffID"]
            session["hotel_id"] = user.get("HotelID")
            session["username"] = user["Email"]
            session["role"] = user.get("Role", "Staff")
            session["full_name"] = f'{user.get("FirstName", "")} {user.get("LastName", "")}'.strip()
            return redirect(url_for("dashboard"))

        flash("Invalid username or password.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    q = (request.args.get("q") or "").strip()

    room_cols = get_table_columns("Room")
    room_pk = pick_col(room_cols, ["RoomID", "RoomNo.",
            "RoomNo", "room_id"], "RoomID")
    room_type_fk = pick_col(room_cols, ["TypeID", "RoomTypeID", "type_id"], "TypeID")

    total_rooms_row = fetch_one('SELECT COUNT(*) AS cnt FROM public."Room"')
    total_rooms = total_rooms_row["cnt"] if total_rooms_row else 0

    occupied_row = fetch_one(
        """
        SELECT COUNT(*) AS cnt
        FROM public."Room"
        WHERE LOWER(COALESCE("Status", '')) IN ('occupied', 'booked')
        """
    )
    occupied_rooms = occupied_row["cnt"] if occupied_row else 0

    active_bookings_row = fetch_one(
        """
        SELECT COUNT(*) AS cnt
        FROM public."Booking"
        WHERE LOWER(COALESCE("Status", '')) IN ('booked', 'checked-in', 'checked_in', 'confirmed', 'active')
        """
    )
    active_bookings = active_bookings_row["cnt"] if active_bookings_row else 0

    today_checkins_row = fetch_one(
        """
        SELECT COUNT(*) AS cnt
        FROM public."Booking"
        WHERE "CheckInDate"::date = CURRENT_DATE
        """
    )
    today_checkins = today_checkins_row["cnt"] if today_checkins_row else 0

    revenue_row = fetch_one(
        """
        SELECT COALESCE(SUM("Amount"), 0) AS total_revenue
        FROM public."Payment"
        WHERE LOWER(COALESCE("Status", '')) IN ('paid', 'completed', 'success')
        """
    )
    total_revenue = revenue_row["total_revenue"] if revenue_row else 0

    hotel_cols = get_table_columns("Hotel")
    hotel_name_col = pick_col(hotel_cols, ["HotelName", "Hotel Name", "hotel_name"], None)

    hotel_name = ""
    if hotel_name_col:
        hotel_id_col = pick_col(hotel_cols, ["HotelID", "Hotel ID", "hotel_id"], "HotelID")
        if session.get("hotel_id"):
            hotel_row = fetch_one(
                f'SELECT "{hotel_name_col}" AS hotel_name FROM public."Hotel" WHERE "{hotel_id_col}" = %s',
                (session.get("hotel_id"),),
            )
        else:
            hotel_row = fetch_one(
                f'SELECT "{hotel_name_col}" AS hotel_name FROM public."Hotel" LIMIT 1'
            )
        hotel_name = (hotel_row or {}).get("hotel_name") or ""

    booking_cols = get_table_columns("Booking")
    guest_cols = get_table_columns("Guest")
    type_cols = get_table_columns("RoomType")

    b_id = pick_col(booking_cols, ["BookingID", "Booking ID", "booking_id"], "BookingID")
    b_guest_fk = pick_col(booking_cols, ["GuestID", "Guest ID", "guest_id"], "GuestID")
    b_room_fk = pick_col(booking_cols, ["RoomID", "Room ID", "room_id"], "RoomID")
    b_checkin = pick_col(booking_cols, ["CheckInDate", "Check In Date", "checkin_date"], "CheckInDate")
    b_checkout = pick_col(booking_cols, ["CheckOutDate", "Check Out Date", "checkout_date"], "CheckOutDate")
    b_date = pick_col(booking_cols, ["BookingDate", "Booking Date", "booking_date"], "BookingDate")
    b_status = pick_col(booking_cols, ["Status", "status"], "Status")
    b_amount = pick_col(booking_cols, ["TotalAmount", "Total Amount", "total_amount"], "TotalAmount")

    r_pk = pick_col(room_cols, ["RoomID", "Room ID", "room_id"], room_pk)
    r_num = pick_col(room_cols, ["RoomNo.",
            "RoomNo", "RoomNumber", "Room No", "room_number"], None)
    r_type_fk = pick_col(room_cols, ["TypeID", "RoomTypeID", "type_id"], room_type_fk)

    g_pk = pick_col(guest_cols, ["GuestID", "Guest ID", "guest_id"], "GuestID")
    g_first = pick_col(guest_cols, ["FirstName", "First Name", "first_name"], "FirstName")
    g_last = pick_col(guest_cols, ["LastName", "Last Name", "last_name"], "LastName")
    g_email = pick_col(guest_cols, ["Email", "email"], "Email")
    g_phone = pick_col(guest_cols, ["Phone", "phone"], "Phone")

    t_pk = pick_col(type_cols, ["TypeID", "Type ID", "type_id"], "TypeID")
    t_name = pick_col(type_cols, ["TypeName", "Type Name", "type_name"], "TypeName")

    room_expr = f'rm."{r_num}"' if r_num else f'CAST(rm."{r_pk}" AS TEXT)'
    room_search_expr = f"COALESCE({room_expr}::TEXT, '')"

    sql = f"""
        SELECT
            b."{b_id}" AS booking_id,
            b."{b_checkin}" AS check_in,
            b."{b_checkout}" AS check_out,
            b."{b_date}" AS booking_date,
            b."{b_status}" AS booking_status,
            b."{b_amount}" AS total_amount,
            {room_expr} AS room_number,
            rt."{t_name}" AS room_type,
            TRIM(CONCAT(COALESCE(g."{g_first}", ''), ' ', COALESCE(g."{g_last}", ''))) AS guest_name,
            g."{g_email}" AS guest_email,
            g."{g_phone}" AS guest_phone
        FROM public."Booking" b
        LEFT JOIN public."Room" rm ON rm."{r_pk}" = b."{b_room_fk}"
        LEFT JOIN public."RoomType" rt ON rt."{t_pk}" = rm."{r_type_fk}"
        LEFT JOIN public."Guest" g ON g."{g_pk}" = b."{b_guest_fk}"
    """

    params = []
    if q:
        pattern = f"%{q}%"
        sql += f"""
            WHERE CAST(b."{b_id}" AS TEXT) ILIKE %s
               OR {room_search_expr} ILIKE %s
               OR COALESCE(rt."{t_name}", '') ILIKE %s
               OR COALESCE(g."{g_first}", '') ILIKE %s
               OR COALESCE(g."{g_last}", '') ILIKE %s
               OR COALESCE(b."{b_status}", '') ILIKE %s
        """
        params.extend([pattern] * 6)

    sql += f' ORDER BY b."{b_id}" DESC LIMIT 50'

    bookings_rows = fetch_all(sql, tuple(params))
    if not bookings_rows and not q:
        bookings_rows = fetch_all(
            f"""
            SELECT
                "{b_id}" AS booking_id,
                "{b_checkin}" AS check_in,
                "{b_checkout}" AS check_out,
                "{b_date}" AS booking_date,
                "{b_status}" AS booking_status,
                "{b_amount}" AS total_amount,
                CAST("{b_room_fk}" AS TEXT) AS room_number,
                '' AS room_type,
                CAST("{b_guest_fk}" AS TEXT) AS guest_name,
                '' AS guest_email,
                '' AS guest_phone
            FROM public."Booking"
            ORDER BY "{b_id}" DESC
            LIMIT 50
            """
        )

    available_rooms = max(total_rooms - occupied_rooms, 0)
    kpis = {
        "total_rooms": total_rooms,
        "available_rooms": available_rooms,
        "occupied_rooms": occupied_rooms,
        "active_bookings": active_bookings,
        "today_checkins": today_checkins,
        "total_revenue": total_revenue,
    }

    return render_template(
        "dashboard.html",
        hotel_name=hotel_name,
        total_rooms=total_rooms,
        available_rooms=available_rooms,
        occupied_rooms=occupied_rooms,
        active_bookings=active_bookings,
        today_checkins=today_checkins,
        total_revenue=total_revenue,
        bookings=bookings_rows,
        q=q,
        kpis=kpis,
    )


def _render_rooms_page():
    room_tbl = resolve_table_name(["Room", "room"])
    hotel_tbl = resolve_table_name(["Hotel", "hotel"])
    room_type_tbl = resolve_table_name(["RoomType", "Room Type", "room_type"])
    guest_tbl = resolve_table_name(["Guest", "guest"])

    room_cols = get_table_columns(room_tbl)
    hotel_cols = get_table_columns(hotel_tbl)
    room_type_cols = get_table_columns(room_type_tbl)
    guest_cols = get_table_columns(guest_tbl)

    room_pk = pick_col(room_cols, ["RoomID", "RoomNo.",
            "RoomNo", "room_id"], "RoomID")
    room_num_col = pick_col(room_cols, ["RoomNo.",
            "RoomNo", "RoomNumber", "Room No", "room_number"], room_pk)
    room_type_fk = pick_col(room_cols, ["TypeID", "RoomTypeID", "type_id"], None)
    room_hotel_fk = pick_col(room_cols, ["HotelID", "Hotel ID", "hotel_id"], None)
    room_floor_col = pick_col(room_cols, ["Floor", "floor"], None)
    room_status_col = pick_col(room_cols, ["Status", "RoomStatus", "status"], None)

    hotel_pk = pick_col(hotel_cols, ["HotelID", "Hotel ID", "hotel_id"], "HotelID")
    hotel_name_col = pick_col(hotel_cols, ["HotelName", "Hotel Name", "hotel_name"], hotel_pk)

    rt_pk = pick_col(room_type_cols, ["TypeID", "RoomTypeID", "type_id"], "TypeID")
    rt_name_col = pick_col(room_type_cols, ["TypeName", "Type Name", "type_name"], rt_pk)
    rt_price_col = pick_col(room_type_cols, ["BasePrice", "PricePerNight", "Rate", "price_per_night"], None)
    rt_cap_col = pick_col(room_type_cols, ["Capacity", "capacity"], None)

    hotels = fetch_all(
        f'SELECT "{hotel_pk}" AS id, "{hotel_name_col}" AS name FROM public."{hotel_tbl}" ORDER BY "{hotel_name_col}"'
    )
    price_select = f'"{rt_price_col}" AS base_price' if rt_price_col else "NULL::numeric AS base_price"
    room_types = fetch_all(
        f'SELECT "{rt_pk}" AS id, "{rt_name_col}" AS name, {price_select} FROM public."{room_type_tbl}" ORDER BY "{rt_name_col}"'
    )

    hotel_join = (
        f'LEFT JOIN public."{hotel_tbl}" h ON h."{hotel_pk}" = rm."{room_hotel_fk}"'
        if room_hotel_fk
        else ""
    )
    rt_join = (
        f'LEFT JOIN public."{room_type_tbl}" rt ON rt."{rt_pk}" = rm."{room_type_fk}"'
        if room_type_fk
        else ""
    )

    rows = fetch_all(
        f"""
        SELECT
            rm."{room_pk}" AS room_id,
            rm."{room_num_col}" AS room_number,
            {f'rm."{room_hotel_fk}"' if room_hotel_fk else 'NULL'} AS hotel_id,
            {f'rm."{room_floor_col}"' if room_floor_col else 'NULL'} AS floor,
            {f'rm."{room_status_col}"' if room_status_col else "'Available'"} AS status,
            {f'rt."{rt_name_col}"' if room_type_fk else 'NULL'} AS type_name,
            {f'rt."{rt_price_col}"' if (room_type_fk and rt_price_col) else 'NULL'} AS base_price,
            {f'rt."{rt_cap_col}"' if (room_type_fk and rt_cap_col) else 'NULL'} AS capacity,
            {f'h."{hotel_name_col}"' if room_hotel_fk else 'NULL'} AS hotel_name
        FROM public."{room_tbl}" rm
        {rt_join}
        {hotel_join}
        ORDER BY rm."{room_pk}" ASC
        """
    )

    g_pk = pick_col(guest_cols, ["GuestID", "Guest ID", "guest_id"], "GuestID")
    g_first = pick_col(guest_cols, ["FirstName", "First Name", "first_name"], "FirstName")
    g_last = pick_col(guest_cols, ["LastName", "Last Name", "last_name"], "LastName")
    g_phone = pick_col(guest_cols, ["Phone", "PhoneNumber", "phone"], None)
    g_email = pick_col(guest_cols, ["Email", "email"], None)

    guests = fetch_all(
        f"""
        SELECT
            "{g_pk}" AS guest_id,
            TRIM(CONCAT(COALESCE("{g_first}", ''), ' ', COALESCE("{g_last}", ''))) AS full_name,
            {f'"{g_phone}"' if g_phone else "''"} AS phone,
            {f'"{g_email}"' if g_email else "''"} AS email
        FROM public."{guest_tbl}"
        ORDER BY "{g_pk}" DESC
        """
    )

    return render_template(
        "rooms.html",
        rooms=rows,
        hotels=hotels,
        room_types=room_types,
        guests=guests,
    )


@app.route("/rooms", methods=["GET", "POST"])
@login_required
def rooms():
    if request.method == "POST":
        if "room_number" in request.form or "room_no" in request.form:
            return add_room()
        return add_guest()
    return _render_rooms_page()


@app.route("/rooms-guests", methods=["GET"])
@login_required
def rooms_guests():
    return _render_rooms_page()

def _needs_manual_pk(table_name, pk_col):
    row = fetch_one(
        """
        SELECT column_default, is_identity
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = %s
          AND column_name = %s
        """,
        (table_name, pk_col),
    )
    if not row:
        return False
    return (row.get("column_default") is None) and (row.get("is_identity") != "YES")


def _first_form_value(keys):
    for key in keys:
        val = (request.form.get(key) or "").strip()
        if val:
            return val
    lowered = {k.lower(): (v or "").strip() for k, v in request.form.items()}
    for key in keys:
        val = lowered.get(key.lower(), "")
        if val:
            return val
    return ""


@app.route("/rooms/add", methods=["POST"])


@login_required

def add_room():
    room_tbl = resolve_table_name(["Room", "room"])
    room_cols = get_table_columns(room_tbl)

    r_pk = pick_col(room_cols, ["RoomID", "Room ID", "room_id"], None)
    r_num = pick_col(
        room_cols,
        [
            "RoomNumber",
            "Room No",
            "RoomNo.",
            "RoomNo",
            "RoomNum",
            "Room_Number",
            "Room_No",
            "room_number",
            "room_no",
            "Number",
        ],
        None,
    )
    r_hotel_fk = pick_col(room_cols, ["HotelID", "Hotel ID", "hotel_id"], None)
    r_type_fk = pick_col(room_cols, ["TypeID", "RoomTypeID", "type_id"], None)
    r_floor = pick_col(room_cols, ["Floor", "floor"], None)
    r_status = pick_col(room_cols, ["Status", "RoomStatus", "status"], None)

    if not r_num or r_num == "None":
        flash(f'Cannot find room number column in "Room". Columns: {sorted(room_cols)}', "error")
        return redirect(url_for("rooms"))

    room_number = _first_form_value(["room_number", "room_no", "roomno", "room", "number"])
    if not room_number:
        flash(f"Room number input is missing. Form keys: {list(request.form.keys())}", "error")
        return redirect(url_for("rooms"))

    hotel_id = _first_form_value(["hotel_id", "hotel", "hotelid"])
    type_id = _first_form_value(["type_id", "room_type_id", "type", "typeid"])
    floor_val = _first_form_value(["floor"])

    cols = []
    vals = []

    if r_pk and _needs_manual_pk(room_tbl, r_pk):
        next_id = (
            fetch_one(f'SELECT COALESCE(MAX("{r_pk}"), 0) + 1 AS next_id FROM public."{room_tbl}"')
            or {}
        ).get("next_id", 1)
        cols.append(f'"{r_pk}"')
        vals.append(int(next_id))

    cols.append(f'"{r_num}"')
    vals.append(room_number)

    if r_hotel_fk and hotel_id:
        cols.append(f'"{r_hotel_fk}"')
        vals.append(int(hotel_id))
    elif r_hotel_fk and session.get("hotel_id"):
        cols.append(f'"{r_hotel_fk}"')
        vals.append(int(session["hotel_id"]))

    if r_type_fk and type_id:
        cols.append(f'"{r_type_fk}"')
        vals.append(int(type_id))

    if r_floor and floor_val:
        cols.append(f'"{r_floor}"')
        vals.append(int(floor_val))

    if r_status:
        cols.append(f'"{r_status}"')
        vals.append("Available")

    placeholders = ", ".join(["%s"] * len(vals))
    execute(
        f'INSERT INTO public."{room_tbl}" ({", ".join(cols)}) VALUES ({placeholders})',
        tuple(vals),
    )
    flash("Room added.", "success")
    return redirect(url_for("rooms"))


@app.route("/guests/add", methods=["POST"])
@login_required
def add_guest():
    guest_tbl = resolve_table_name(["Guest", "guest"])
    guest_cols = get_table_columns(guest_tbl)

    g_pk = pick_col(guest_cols, ["GuestID", "Guest ID", "guest_id"], "GuestID")
    g_first = pick_col(guest_cols, ["FirstName", "First Name", "first_name"], "FirstName")
    g_last = pick_col(guest_cols, ["LastName", "Last Name", "last_name"], "LastName")
    g_email = pick_col(guest_cols, ["Email", "email"], None)
    g_phone = pick_col(guest_cols, ["Phone", "PhoneNumber", "phone"], None)

    first_name = (request.form.get("first_name") or "").strip()
    last_name = (request.form.get("last_name") or "").strip()
    email = (request.form.get("email") or "").strip()
    phone = (request.form.get("phone") or "").strip()

    if not first_name:
        flash("Guest first name is required.", "error")
        return redirect(url_for("rooms"))

    cols = []
    vals = []

    if g_pk and _needs_manual_pk(guest_tbl, g_pk):
        next_id = (
            fetch_one(f'SELECT COALESCE(MAX("{g_pk}"), 0) + 1 AS next_id FROM public."{guest_tbl}"')
            or {}
        ).get("next_id", 1)
        cols.append(f'"{g_pk}"')
        vals.append(int(next_id))

    cols.extend([f'"{g_first}"', f'"{g_last}"'])
    vals.extend([first_name, last_name])

    if g_email:
        cols.append(f'"{g_email}"')
        vals.append(email or None)
    if g_phone:
        cols.append(f'"{g_phone}"')
        vals.append(phone or None)

    placeholders = ", ".join(["%s"] * len(vals))
    execute(
        f'INSERT INTO public."{guest_tbl}" ({", ".join(cols)}) VALUES ({placeholders})',
        tuple(vals),
    )
    flash("Guest added.", "success")
    return redirect(url_for("rooms"))

@app.route("/guests/<int:guest_id>/delete", methods=["POST"])
@login_required
def delete_guest(guest_id):
    guest_tbl = resolve_table_name(["Guest", "guest"])
    guest_cols = get_table_columns(guest_tbl)
    g_pk = pick_col(guest_cols, ["GuestID", "Guest ID", "guest_id"], "GuestID")

    booking_tbl = resolve_table_name(["Booking", "booking"])
    booking_cols = get_table_columns(booking_tbl)
    b_guest_fk = pick_col(booking_cols, ["GuestID", "Guest ID", "guest_id"], None)

    if b_guest_fk:
        existing = fetch_one(
            f'SELECT COUNT(*) AS cnt FROM public."{booking_tbl}" WHERE "{b_guest_fk}" = %s',
            (guest_id,),
        )
        if existing and int(existing.get("cnt", 0)) > 0:
            flash("Cannot delete guest while bookings reference them.", "error")
            return redirect(url_for("rooms"))

    execute(
        f'DELETE FROM public."{guest_tbl}" WHERE "{g_pk}" = %s',
        (guest_id,),
    )
    flash("Guest removed.", "success")
    return redirect(url_for("rooms"))


@app.route("/rooms/<int:room_id>/toggle-status", methods=["POST"])
@login_required
def toggle_room_status(room_id):
    room_tbl = resolve_table_name(["Room", "room"])
    room_cols = get_table_columns(room_tbl)
    r_pk = pick_col(room_cols, ["RoomID", "Room ID", "room_id"], "RoomID")
    r_status = pick_col(room_cols, ["Status", "RoomStatus", "status"], None)

    if not r_status:
        flash("Status column not found on Room table.", "error")
        return redirect(url_for("rooms"))

    row = fetch_one(
        f'SELECT "{r_status}" AS status FROM public."{room_tbl}" WHERE "{r_pk}" = %s',
        (room_id,),
    )
    if not row:
        flash("Room not found.", "error")
        return redirect(url_for("rooms"))

    current = (row.get("status") or "").strip().lower()
    next_status = "Available" if current == "occupied" else "Occupied"

    execute(
        f'UPDATE public."{room_tbl}" SET "{r_status}" = %s WHERE "{r_pk}" = %s',
        (next_status, room_id),
    )
    flash(f"Room status updated to {next_status}.", "success")
    return redirect(url_for("rooms"))

@app.route("/bookings", methods=["GET", "POST"])
@login_required
def bookings():
    booking_tbl = resolve_table_name(["Booking", "booking"])
    room_tbl = resolve_table_name(["Room", "room"])
    guest_tbl = resolve_table_name(["Guest", "guest"])
    room_type_tbl = resolve_table_name(["RoomType", "Room Type", "room_type"])

    b_cols = get_table_columns(booking_tbl)
    b_id = pick_col(b_cols, ["BookingID", "Booking ID", "booking_id"], "BookingID")
    b_guest_fk = pick_col(b_cols, ["GuestID", "Guest ID", "guest_id"], "GuestID")
    b_room_fk = pick_col(b_cols, ["RoomID", "Room ID", "room_id"], "RoomID")
    b_staff_fk = pick_col(b_cols, ["StaffID", "Staff ID", "staff_id"], None)
    b_in = pick_col(b_cols, ["CheckInDate", "Check In Date", "checkin_date"], "CheckInDate")
    b_out = pick_col(b_cols, ["CheckOutDate", "Check Out Date", "checkout_date"], "CheckOutDate")
    b_date = pick_col(b_cols, ["BookingDate", "Booking Date", "booking_date"], None)
    b_status = pick_col(b_cols, ["Status", "BookingStatus", "status"], "Status")
    b_amount = pick_col(b_cols, ["TotalAmount", "Total Amount", "total_amount"], None)

    r_cols = get_table_columns(room_tbl)
    r_pk = pick_col(r_cols, ["RoomID", "RoomNo.",
            "RoomNo", "room_id"], "RoomID")
    r_num = pick_col(r_cols, ["RoomNo.",
            "RoomNo", "RoomNumber", "Room No", "room_number"], r_pk)
    r_type_fk = pick_col(r_cols, ["TypeID", "RoomTypeID", "type_id"], None)
    r_status = pick_col(r_cols, ["Status", "RoomStatus", "status"], None)

    g_cols = get_table_columns(guest_tbl)
    g_pk = pick_col(g_cols, ["GuestID", "Guest ID", "guest_id"], "GuestID")
    g_first = pick_col(g_cols, ["FirstName", "First Name", "first_name"], "FirstName")
    g_last = pick_col(g_cols, ["LastName", "Last Name", "last_name"], "LastName")

    rt_cols = get_table_columns(room_type_tbl)
    rt_pk = pick_col(rt_cols, ["TypeID", "RoomTypeID", "type_id"], "TypeID")
    rt_price = pick_col(rt_cols, ["BasePrice", "PricePerNight", "Rate", "price_per_night"], None)

    if request.method == "POST":
        room_id_raw = (request.form.get("room_id") or "").strip()
        guest_id_raw = (request.form.get("guest_id") or "").strip()
        check_in = (request.form.get("check_in") or "").strip()
        check_out = (request.form.get("check_out") or "").strip()

        if not room_id_raw or not guest_id_raw or not check_in or not check_out:
            flash("Please select a room, guest, check-in date, and check-out date.", "error")
            return redirect(url_for("bookings"))

        room_id = int(room_id_raw)
        guest_id = int(guest_id_raw)

        cols = [f'"{b_guest_fk}"', f'"{b_room_fk}"', f'"{b_in}"', f'"{b_out}"', f'"{b_status}"']
        vals = [guest_id, room_id, check_in, check_out, "Confirmed"]

        if b_staff_fk and session.get("user_id"):
            cols.append(f'"{b_staff_fk}"')
            vals.append(int(session["user_id"]))
        if b_date:
            cols.append(f'"{b_date}"')
            vals.append(date.today().isoformat())
        if b_amount:
            price_val = 0
            if r_type_fk and rt_price:
                price_row = fetch_one(
                    f"""
                    SELECT rt."{rt_price}" AS price
                    FROM public."{room_tbl}" rm
                    LEFT JOIN public."{room_type_tbl}" rt ON rt."{rt_pk}" = rm."{r_type_fk}"
                    WHERE rm."{r_pk}" = %s
                    """,
                    (room_id,),
                )
                price_val = float((price_row or {}).get("price") or 0)
            cols.append(f'"{b_amount}"')
            vals.append(price_val)

        placeholders = ", ".join(["%s"] * len(vals))
        # Ensure manual BookingID when table has no SERIAL/IDENTITY default
        if "booking_id" not in locals() or booking_id is None:
            _b_row = fetch_one('SELECT COALESCE(MAX("BookingID"), 0) + 1 AS next_id FROM public."Booking"') or {}
            booking_id = int(_b_row.get("next_id", 1))
        execute(
            f'INSERT INTO public."{booking_tbl}" ({", ".join(cols)}) VALUES ({placeholders})',
            tuple(vals),
        )
        if r_status:
            execute(
                f'UPDATE public."{room_tbl}" SET "{r_status}" = %s WHERE "{r_pk}" = %s',
                ("Occupied", room_id),
            )
        flash("Booking created.", "success")
        return redirect(url_for("bookings"))

    rooms_list = fetch_all(
        f'SELECT "{r_pk}" AS id, "{r_num}" AS room_number FROM public."{room_tbl}" ORDER BY "{r_pk}"'
    )
    guests_list = fetch_all(
        f"""
        SELECT "{g_pk}" AS id,
               TRIM(CONCAT(COALESCE("{g_first}", ''), ' ', COALESCE("{g_last}", ''))) AS full_name
        FROM public."{guest_tbl}"
        ORDER BY "{g_pk}" DESC
        """
    )

    rows = fetch_all(
        f"""
        SELECT
            b."{b_id}" AS booking_id,
            b."{b_guest_fk}" AS guest_id,
            b."{b_room_fk}" AS room_id,
            {f'b."{b_staff_fk}"' if b_staff_fk else 'NULL'} AS staff_id,
            b."{b_in}" AS check_in,
            b."{b_out}" AS check_out,
            {f'b."{b_date}"' if b_date else 'NULL'} AS booking_date,
            b."{b_status}" AS status,
            {f'b."{b_amount}"' if b_amount else 'NULL'} AS total_amount,
            rm."{r_num}" AS room_number,
            {f'rm."{r_status}"' if r_status else "'Available'"} AS room_status,
            TRIM(CONCAT(COALESCE(g."{g_first}", ''), ' ', COALESCE(g."{g_last}", ''))) AS guest_name
        FROM public."{booking_tbl}" b
        LEFT JOIN public."{room_tbl}" rm ON rm."{r_pk}" = b."{b_room_fk}"
        LEFT JOIN public."{guest_tbl}" g ON g."{g_pk}" = b."{b_guest_fk}"
        ORDER BY b."{b_id}" DESC
        """
    )
    return render_template(
        "bookings.html",
        bookings=rows,
        rooms=rooms_list,
        guests=guests_list,
    )


@app.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@login_required
def cancel_booking(booking_id):
    booking_tbl = resolve_table_name(["Booking", "booking"])
    booking_cols = get_table_columns(booking_tbl)
    b_pk = pick_col(booking_cols, ["BookingID", "booking_id"], "BookingID")
    b_status = pick_col(booking_cols, ["Status", "BookingStatus", "status"], "Status")
    b_room_fk = pick_col(booking_cols, ["RoomID", "room_id"], None)

    row = fetch_one(
        f'SELECT "{b_status}" AS status'
        + (f', "{b_room_fk}" AS room_id' if b_room_fk else "")
        + f' FROM public."{booking_tbl}" WHERE "{b_pk}" = %s',
        (booking_id,),
    )
    if not row:
        flash("Booking not found.", "error")
        return redirect(url_for("bookings"))

    if (row.get("status") or "").strip().lower() == "checked-out":
        flash("Cannot cancel a booking that is already Checked-Out.", "error")
        return redirect(url_for("bookings"))

    execute(
        f'UPDATE public."{booking_tbl}" SET "{b_status}" = %s WHERE "{b_pk}" = %s',
        ("Cancelled", booking_id),
    )

    room_id = row.get("room_id")
    if room_id is not None:
        room_tbl = resolve_table_name(["Room", "room"])
        room_cols = get_table_columns(room_tbl)
        r_pk = pick_col(room_cols, ["RoomID", "room_id"], "RoomID")
        r_status = pick_col(room_cols, ["Status", "status"], None)
        other_active = fetch_one(
            f'''
            SELECT COUNT(*) AS cnt FROM public."{booking_tbl}"
            WHERE "{b_room_fk}" = %s
              AND "{b_pk}" <> %s
              AND LOWER(COALESCE(CAST("{b_status}" AS TEXT), '')) IN ('checked-in', 'confirmed')
            ''',
            (room_id, booking_id),
        )
        if r_status and int((other_active or {}).get("cnt", 0)) == 0:
            execute(
                f'UPDATE public."{room_tbl}" SET "{r_status}" = %s WHERE "{r_pk}" = %s',
                ("Available", room_id),
            )

    flash(f"Booking #{booking_id} cancelled.", "success")
    return redirect(url_for("bookings"))

@app.route("/staff")
@login_required
def staff():
    cols = get_table_columns("Staff")
    hotel_cols = get_table_columns("Hotel")

    pk = pick_col(cols, ["StaffID", "Staff ID", "staff_id"])
    hotel_fk = pick_col(cols, ["HotelID", "Hotel ID", "hotel_id"])
    first_col = pick_col(cols, ["FirstName", "First name", "first_name"])
    last_col = pick_col(cols, ["LastName", "Last name", "last_name"])
    role_col = pick_col(cols, ["Role", "role"])
    shift_col = pick_col(cols, ["Shift", "shift"])
    phone_col = pick_col(cols, ["Phone", "phone"])
    email_col = pick_col(cols, ["Email", "email"])

    hotel_pk = pick_col(hotel_cols, ["HotelID", "Hotel ID", "hotel_id"], "HotelID")
    hotel_name_col = pick_col(hotel_cols, ["HotelName", "Hotel Name", "Hotel name", "hotel_name"])

    select_parts = []
    if pk:
        select_parts.append(f's."{pk}" AS staff_id')
    if hotel_fk:
        select_parts.append(f's."{hotel_fk}" AS hotel_id')
    if first_col and last_col:
        select_parts.append(
            f'TRIM(CONCAT(COALESCE(s."{first_col}", \'\'), \' \', COALESCE(s."{last_col}", \'\'))) AS full_name'
        )
    elif first_col:
        select_parts.append(f's."{first_col}" AS full_name')
    if role_col:
        select_parts.append(f's."{role_col}" AS role')
    if shift_col:
        select_parts.append(f's."{shift_col}" AS shift')
    if phone_col:
        select_parts.append(f's."{phone_col}" AS phone')
    if email_col:
        select_parts.append(f's."{email_col}" AS email')

    join_sql = ""
    if hotel_fk and hotel_name_col:
        select_parts.append(f'h."{hotel_name_col}" AS hotel_name')
        join_sql = f'LEFT JOIN public."Hotel" h ON h."{hotel_pk}" = s."{hotel_fk}"'

    order_sql = f'ORDER BY s."{pk}" ASC' if pk else ""
    rows = fetch_all(
        f"""
        SELECT {", ".join(select_parts) if select_parts else "*"}
        FROM public."Staff" s
        {join_sql}
        {order_sql}
        """
    )
    return render_template("staff.html", staff_members=rows)

@app.route("/staff/add", methods=["POST"])
@login_required
def add_staff():
    staff_tbl = resolve_table_name(["Staff", "staff"])
    staff_cols = get_table_columns(staff_tbl)

    pk_col = pick_col(staff_cols, ["StaffID", "staff_id", "id"], "StaffID")
    first_col = pick_col(staff_cols, ["FirstName", "first_name"], None)
    last_col = pick_col(staff_cols, ["LastName", "last_name"], None)
    full_name_col = pick_col(staff_cols, ["FullName", "Name", "full_name", "name"], None)
    hotel_col = pick_col(staff_cols, ["HotelID", "hotel_id"], None)
    role_col = pick_col(staff_cols, ["Role", "role"], None)
    shift_col = pick_col(staff_cols, ["Shift", "shift"], None)
    phone_col = pick_col(staff_cols, ["Phone", "phone"], None)
    email_col = pick_col(staff_cols, ["Email", "email"], None)

    first_name = (request.form.get("first_name") or "").strip()
    last_name = (request.form.get("last_name") or "").strip()
    role = (request.form.get("role") or "").strip()
    shift = (request.form.get("shift") or "").strip()
    phone = (request.form.get("phone") or "").strip()
    email = (request.form.get("email") or "").strip()
    hotel_id = request.form.get("hotel_id", type=int)

    if not first_name and not last_name:
        flash("Enter at least a first or last name for the staff member.", "error")
        return redirect(url_for("staff"))

    if hotel_id is None and hotel_col:
        hotel_tbl = resolve_table_name(["Hotel", "hotel"])
        hotel_cols = get_table_columns(hotel_tbl)
        h_pk = pick_col(hotel_cols, ["HotelID", "hotel_id", "id"], "HotelID")
        first_hotel = fetch_one(f'SELECT "{h_pk}" AS hid FROM public."{hotel_tbl}" ORDER BY "{h_pk}" LIMIT 1')
        if first_hotel:
            hotel_id = first_hotel.get("hid")

    next_row = fetch_one(f'SELECT COALESCE(MAX("{pk_col}"), 0) + 1 AS next_id FROM public."{staff_tbl}"')
    next_id = int((next_row or {}).get("next_id", 1))

    cols = [pk_col]
    vals = [next_id]

    if first_col:
        cols.append(first_col); vals.append(first_name)
    if last_col:
        cols.append(last_col); vals.append(last_name)
    if full_name_col and not first_col and not last_col:
        cols.append(full_name_col); vals.append(f"{first_name} {last_name}".strip())
    if hotel_col and hotel_id is not None:
        cols.append(hotel_col); vals.append(hotel_id)
    if role_col:
        cols.append(role_col); vals.append(role or "Receptionist")
    if shift_col:
        cols.append(shift_col); vals.append(shift or "Morning")
    if phone_col:
        cols.append(phone_col); vals.append(phone or None)
    if email_col:
        cols.append(email_col); vals.append(email or None)

    placeholders = ", ".join(["%s"] * len(vals))
    col_sql = ", ".join([f'"{c}"' for c in cols])
    execute(f'INSERT INTO public."{staff_tbl}" ({col_sql}) VALUES ({placeholders})', tuple(vals))

    flash("Staff member added.", "success")
    return redirect(url_for("staff"))

@app.route("/staff/<int:staff_id>/fire", methods=["POST"])
@login_required
def fire_staff(staff_id):
    staff_tbl = resolve_table_name(["Staff", "staff"])
    staff_cols = get_table_columns(staff_tbl)
    pk_col = pick_col(staff_cols, ["StaffID", "staff_id", "id"], "StaffID")
    status_col = pick_col(staff_cols, ["Status", "EmploymentStatus", "status"], None)

    if status_col:
        execute(
            f'UPDATE public."{staff_tbl}" SET "{status_col}" = %s WHERE "{pk_col}" = %s',
            ("Fired", staff_id),
        )
        flash(f"Staff #{staff_id} marked as Fired.", "success")
    else:
        # Fallback if your Staff table has no Status/EmploymentStatus column
        execute(
            f'DELETE FROM public."{staff_tbl}" WHERE "{pk_col}" = %s',
            (staff_id,),
        )
        flash(f"Staff #{staff_id} removed.", "success")

    return redirect(url_for("staff"))

@app.route("/payments")
@login_required
def payments():
    cols = get_table_columns("Payment")
    booking_cols = get_table_columns("Booking")

    pk = pick_col(cols, ["PaymentID", "Payment ID", "payment_id"])
    booking_fk = pick_col(cols, ["BookingID", "Booking ID", "booking_id"])
    amount_col = pick_col(cols, ["Amount", "amount"])
    date_col = pick_col(cols, ["PaymentDate", "Payment date", "payment_date"])
    method_col = pick_col(cols, ["PaymentMethod", "Payment method", "payment_method"])
    status_col = pick_col(cols, ["Status", "status"])

    booking_pk = pick_col(booking_cols, ["BookingID", "Booking ID", "booking_id"], "BookingID")

    select_parts = []
    if pk:
        select_parts.append(f'p."{pk}" AS payment_id')
    if booking_fk:
        select_parts.append(f'p."{booking_fk}" AS booking_id')
    if amount_col:
        select_parts.append(f'p."{amount_col}" AS amount')
    if date_col:
        select_parts.append(f'p."{date_col}" AS payment_date')
    if method_col:
        select_parts.append(f'p."{method_col}" AS payment_method')
    if status_col:
        select_parts.append(f'p."{status_col}" AS status')

    join_sql = ""
    if booking_fk and booking_cols:
        join_sql = f'LEFT JOIN public."Booking" b ON b."{booking_pk}" = p."{booking_fk}"'

    order_sql = f'ORDER BY p."{pk}" DESC' if pk else ""
    rows = fetch_all(
        f"""
        SELECT {", ".join(select_parts) if select_parts else "*"}
        FROM public."Payment" p
        {join_sql}
        {order_sql}
        """
    )
    return render_template("payments.html", payments=rows)

@app.route("/payments/add", methods=["POST"])
@login_required
def add_payment():
    pay_tbl = resolve_table_name(["Payment", "payment", "Payments", "payments"])
    pay_cols = get_table_columns(pay_tbl)

    pk_col = pick_col(pay_cols, ["PaymentID", "payment_id", "id"], "PaymentID")
    booking_col = pick_col(pay_cols, ["BookingID", "booking_id"], "BookingID")
    amount_col = pick_col(pay_cols, ["Amount", "amount"], "Amount")
    method_col = pick_col(pay_cols, ["Method", "PaymentMethod", "method"], None)
    status_col = pick_col(pay_cols, ["Status", "PaymentStatus", "status"], None)
    date_col = pick_col(pay_cols, ["PaymentDate", "Date", "date"], None)

    booking_id = request.form.get("booking_id", type=int)
    amount = request.form.get("amount", type=float)
    method = (request.form.get("method") or "Cash").strip()
    status = (request.form.get("status") or "Paid").strip()

    if not booking_id or amount is None or amount <= 0:
        flash("Select a valid booking and positive amount.", "error")
        return redirect(url_for("payments"))

    next_row = fetch_one(f'SELECT COALESCE(MAX("{pk_col}"), 0) + 1 AS next_id FROM public."{pay_tbl}"')
    next_id = int((next_row or {}).get("next_id", 1))

    cols = [pk_col, booking_col, amount_col]
    vals = [next_id, booking_id, amount]
    if method_col:
        cols.append(method_col); vals.append(method)
    if status_col:
        cols.append(status_col); vals.append(status)
    if date_col:
        cols.append(date_col); vals.append(date.today().isoformat())

    placeholders = ", ".join(["%s"] * len(vals))
    col_sql = ", ".join([f'"{c}"' for c in cols])
    execute(f'INSERT INTO public."{pay_tbl}" ({col_sql}) VALUES ({placeholders})', tuple(vals))

    flash(f"Recorded {amount:.2f} ({method}, {status}) for Booking #{booking_id}.", "success")
    return redirect(url_for("payments"))

@app.route("/amenities")
@login_required
def amenities():
    cols = get_table_columns("Amenity")
    junction_name = "BookingAmenity" if get_table_columns("BookingAmenity") else "Booking_Amenity"
    j_cols = get_table_columns(junction_name)

    pk = pick_col(cols, ["AmenityID", "Amenity ID", "amenity_id"])
    name_col = pick_col(cols, ["AmenityName", "Amenity name", "amenity_name"])
    desc_col = pick_col(cols, ["Description", "description"])
    price_col = pick_col(cols, ["Price", "price"])

    j_amenity_fk = pick_col(j_cols, ["AmenityID", "Amenity ID", "amenity_id"])
    j_booking_fk = pick_col(j_cols, ["BookingID", "Booking ID", "booking_id"])

    select_parts = []
    if pk:
        select_parts.append(f'a."{pk}" AS amenity_id')
    if name_col:
        select_parts.append(f'a."{name_col}" AS amenity_name')
    if desc_col:
        select_parts.append(f'a."{desc_col}" AS description')
    if price_col:
        select_parts.append(f'a."{price_col}" AS price')

    join_sql = ""
    group_sql = ""
    if pk and j_amenity_fk and j_booking_fk:
        select_parts.append(f'COUNT(ba."{j_booking_fk}") AS booking_count')
        join_sql = f'LEFT JOIN public."{junction_name}" ba ON ba."{j_amenity_fk}" = a."{pk}"'
        group_cols = [f'a."{c}"' for c in [pk, name_col, desc_col, price_col] if c]
        if group_cols:
            group_sql = "GROUP BY " + ", ".join(group_cols)

    order_sql = f'ORDER BY a."{pk}" ASC' if pk else ""
    rows = fetch_all(
        f"""
        SELECT {", ".join(select_parts) if select_parts else "*"}
        FROM public."Amenity" a
        {join_sql}
        {group_sql}
        {order_sql}
        """
    )
    return render_template("amenities.html", amenities=rows)

@app.route("/amenities/assign", methods=["POST"])
@login_required
def assign_amenity():
    link_tbl = resolve_table_name(["BookingAmenity", "Booking_Amenity", "booking_amenity"])
    link_cols = get_table_columns(link_tbl)
    b_col = pick_col(link_cols, ["BookingID", "booking_id"], "BookingID")
    a_col = pick_col(link_cols, ["AmenityID", "amenity_id"], "AmenityID")

    booking_id = request.form.get("booking_id", type=int)
    amenity_id = request.form.get("amenity_id", type=int)
    if not booking_id or not amenity_id:
        flash("Choose both a booking and an amenity.", "error")
        return redirect(url_for("amenities"))

    execute(
        f'INSERT INTO public."{link_tbl}" ("{b_col}", "{a_col}") VALUES (%s, %s) ON CONFLICT DO NOTHING',
        (booking_id, amenity_id),
    )
    flash("Amenity attached to booking.", "success")
    return redirect(url_for("amenities"))

@app.route("/health/schema")
@login_required
def health_schema():
    tables = [
        "Hotel",
        "Room",
        "RoomType",
        "Guest",
        "Staff",
        "Booking",
        "Payment",
        "Amenity",
        "BookingAmenity",
    ]
    return jsonify({t: sorted(get_table_columns(t)) for t in tables})


if __name__ == "__main__":
    app.run(debug=True)