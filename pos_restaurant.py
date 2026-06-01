#!/usr/bin/env python3
"""
โตเกียวป่ะ POS - Restaurant Point of Sale System
Run: python3 pos_restaurant.py
Open: http://localhost:5000
"""

from flask import Flask, request, jsonify, session, send_file
from datetime import datetime
import json, os, io

app = Flask(__name__)
app.secret_key = "bistro_pos_secret_2024"

# ─── In-memory database ───────────────────────────────────────────────────────
USERS = {
    "admin":   {"password": "1234",  "role": "Admin"},
    "cashier": {"password": "0000",  "role": "Cashier"},
    "manager": {"password": "9999",  "role": "Manager"},
}

ITEMS = [
    {"id": 1,  "name": "Tom Yum Goong",    "category": "Appetizer", "price": 180, "stock": 20, "emoji": "🍲", "has_vat": True,  "choices": []},
    {"id": 2,  "name": "Som Tum Thai",     "category": "Appetizer", "price":  90, "stock": 15, "emoji": "🥗", "has_vat": True,  "choices": []},
    {"id": 3,  "name": "Pad Thai",         "category": "Noodles",   "price": 120, "stock": 18, "emoji": "🍜", "has_vat": True,  "choices": []},
    {"id": 4,  "name": "Khao Pad",         "category": "Main",      "price": 100, "stock": 12, "emoji": "🍛", "has_vat": True,  "choices": []},
    {"id": 5,  "name": "Massaman Curry",   "category": "Main",      "price": 160, "stock":  8, "emoji": "🫕", "has_vat": True,  "choices": []},
    {"id": 6,  "name": "Green Curry",      "category": "Main",      "price": 150, "stock": 10, "emoji": "🥘", "has_vat": True,  "choices": []},
    {"id": 7,  "name": "Grilled Sea Bass", "category": "Seafood",   "price": 280, "stock":  6, "emoji": "🐟", "has_vat": True,  "choices": []},
    {"id": 8,  "name": "Pad See Ew",       "category": "Noodles",   "price": 110, "stock": 14, "emoji": "🍝", "has_vat": True,  "choices": []},
    {"id": 9,  "name": "Mango Sticky Rice","category": "Dessert",   "price":  80, "stock": 20, "emoji": "🥭", "has_vat": False, "choices": []},
    {"id": 10, "name": "Coconut Ice Cream","category": "Dessert",   "price":  60, "stock": 25, "emoji": "🍨", "has_vat": False, "choices": []},
    {"id": 11, "name": "Thai Iced Tea",    "category": "Drink",     "price":  50, "stock": 30, "emoji": "🧋", "has_vat": False, "choices": []},
    {"id": 12, "name": "Fresh Coconut",    "category": "Drink",     "price":  70, "stock": 15, "emoji": "🥥", "has_vat": False, "choices": []},
]

CHOICES = []  # [{id, name, type: 'single'|'multiple', min_select, max_select, options:[{label,price_add}]}]
RECEIPTS = []
HELD_ORDERS = []
SHIFT = {"open": False, "start_time": None, "cashier": None, "open_cash": 0, "end_time": None, "close_cash": 0}
_next_id = 13
_next_choice_id = 1

# ─── Auth routes ──────────────────────────────────────────────────────────────
@app.route("/api/login", methods=["POST"])
def login():
    data = request.json
    u = data.get("username","").lower().strip()
    p = data.get("password","")
    if u in USERS and USERS[u]["password"] == p:
        session["user"] = u
        session["role"] = USERS[u]["role"]
        return jsonify({"ok": True, "user": u, "role": USERS[u]["role"]})
    return jsonify({"ok": False, "msg": "Invalid username or password"}), 401

@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"ok": True})

def require_login(f):
    from functools import wraps
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            return jsonify({"ok": False, "msg": "Not logged in"}), 401
        return f(*args, **kwargs)
    return wrapper

# ─── Shift API ────────────────────────────────────────────────────────────────
@app.route("/api/shift", methods=["GET"])
@require_login
def get_shift():
    return jsonify(SHIFT)

@app.route("/api/shift/open", methods=["POST"])
@require_login
def open_shift():
    global SHIFT
    if SHIFT["open"]:
        return jsonify({"ok": False, "msg": "กะยังเปิดอยู่"})
    d = request.json
    SHIFT = {
        "open": True,
        "start_time": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "cashier": session["user"],
        "open_cash": float(d.get("open_cash", 0)),
        "end_time": None,
        "close_cash": 0,
    }
    return jsonify({"ok": True, "shift": SHIFT})

@app.route("/api/shift/close", methods=["POST"])
@require_login
def close_shift():
    global SHIFT
    if not SHIFT["open"]:
        return jsonify({"ok": False, "msg": "ไม่มีกะที่เปิดอยู่"})
    d = request.json
    SHIFT["open"] = False
    SHIFT["end_time"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    SHIFT["close_cash"] = float(d.get("close_cash", 0))

    # Compute summary for receipts in this shift
    total_sales = sum(r["total"] for r in RECEIPTS)
    total_vat   = sum(r["vat"]   for r in RECEIPTS)
    total_txns  = len(RECEIPTS)
    method_totals = {}
    for r in RECEIPTS:
        method_totals[r["method"]] = method_totals.get(r["method"], 0) + r["total"]

    summary = {
        "shift": SHIFT.copy(),
        "total_sales": total_sales,
        "total_vat": total_vat,
        "total_txns": total_txns,
        "method_totals": method_totals,
        "expected_cash": SHIFT["open_cash"] + method_totals.get("cash", 0),
        "close_cash": SHIFT["close_cash"],
        "diff": SHIFT["close_cash"] - (SHIFT["open_cash"] + method_totals.get("cash", 0)),
    }
    return jsonify({"ok": True, "summary": summary})

# ─── Shift PDF ────────────────────────────────────────────────────────────────
@app.route("/api/shift/pdf", methods=["POST"])
@require_login
def shift_pdf():
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.lib.units import mm

    d = request.json
    summary = d.get("summary", {})
    shift   = summary.get("shift", {})
    method_totals = summary.get("method_totals", {})

    W = 80 * mm
    H = 3276 * mm  # tall receipt canvas
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(W, H))

    y = H - 6*mm
    def line(text, size=8, bold=False, center=False, color=(0,0,0)):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.setFillColorRGB(*color)
        x = W/2 if center else 4*mm
        if center:
            c.drawCentredString(x, y, text)
        else:
            c.drawString(x, y, text)

    def nl(h=4.5):
        nonlocal y
        y -= h * mm

    def hr():
        nonlocal y
        nl(1)
        c.setStrokeColorRGB(0.7,0.7,0.7)
        c.setLineWidth(0.3)
        c.line(2*mm, y, W-2*mm, y)
        nl(2)

    def dhr():
        nonlocal y
        nl(1)
        c.setStrokeColorRGB(0,0,0)
        c.setLineWidth(0.6)
        c.line(2*mm, y, W-2*mm, y)
        nl(0.5)
        c.line(2*mm, y, W-2*mm, y)
        nl(2)

    # Header
    line("โตเกียวป่ะ", 14, bold=True, center=True)
    nl()
    line("POINT OF SALE SYSTEM", 7, center=True)
    nl(1)
    line("รายงานปิดกะ / SHIFT REPORT", 8, bold=True, center=True)
    dhr()

    line("กะ", 7, bold=True)
    nl()
    line(f"  เปิดกะ  : {shift.get('start_time','—')}", 7)
    nl()
    line(f"  ปิดกะ   : {shift.get('end_time','—')}", 7)
    nl()
    line(f"  แคชเชียร์: {shift.get('cashier','—').upper()}", 7)
    hr()

    # Cash float
    line("เงินสด", 7, bold=True)
    nl()
    line(f"  เงินเปิดกะ   : {summary.get('open_cash',0):>8.0f} บาท", 7)
    nl()
    line(f"  ยอดขายสด     : {method_totals.get('cash',0):>8.0f} บาท", 7)
    nl()
    expected = summary.get("expected_cash", 0)
    line(f"  ยอดที่ควรมี  : {expected:>8.0f} บาท", 7)
    nl()
    close_cash = summary.get("close_cash", 0)
    line(f"  เงินนับจริง  : {close_cash:>8.0f} บาท", 7)
    nl()
    diff = summary.get("diff", 0)
    diff_label = f"  ผลต่าง       : {abs(diff):>8.0f} บาท {'(เกิน)' if diff>0 else '(ขาด)' if diff<0 else '(ตรง)'}"
    color = (0,0.5,0) if diff >= 0 else (0.7,0,0)
    line(diff_label, 7, color=color)
    hr()

    # Sales breakdown
    line("ยอดขายแยกช่องทาง", 7, bold=True)
    nl()
    icons = {"cash":"💵", "card":"💳", "qr":"📱"}
    for m, amt in method_totals.items():
        line(f"  {m.upper():<10}: {amt:>8.0f} บาท", 7)
        nl()
    hr()

    # Totals
    line("สรุปยอดรวม", 8, bold=True)
    nl()
    line(f"  จำนวนบิล    : {summary.get('total_txns',0):>8} บิล", 7)
    nl()
    line(f"  ยอดขายรวม   : {summary.get('total_sales',0):>8.0f} บาท", 7)
    nl()
    line(f"  VAT รวม     : {summary.get('total_vat',0):>8.0f} บาท", 7)
    nl(2)
    line(f"  NET TOTAL   : {summary.get('total_sales',0):>8.0f} บาท", 9, bold=True)
    dhr()

    # Receipt list
    if RECEIPTS:
        line("รายการบิล", 7, bold=True)
        nl()
        for r in RECEIPTS:
            line(f"  {r['id']}  {r.get('table','—'):<8}  ฿{r['total']:,.0f}  {r['time']}", 6.5)
            nl()
        hr()

    # Footer
    line("ขอบคุณที่ใช้บริการ", 8, bold=True, center=True)
    nl()
    line("Thank you!", 7, center=True)
    nl(2)
    ts = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    line(f"พิมพ์: {ts}", 6, center=True)
    nl(6)

    c.save()
    buf.seek(0)
    return send_file(buf, mimetype="application/pdf",
                     download_name="shift_report.pdf", as_attachment=False)

# ─── Choice Module API ────────────────────────────────────────────────────────
@app.route("/api/choices", methods=["GET"])
@require_login
def get_choices():
    return jsonify(CHOICES)

@app.route("/api/choices", methods=["POST"])
@require_login
def add_choice():
    global _next_choice_id
    d = request.json
    choice = {
        "id": _next_choice_id,
        "name": d["name"],
        "type": d.get("type", "single"),  # 'single' | 'multiple'
        "min_select": int(d.get("min_select", 1)),
        "max_select": int(d.get("max_select", 1)),
        "options": d.get("options", []),  # [{label, price_add}]
    }
    CHOICES.append(choice)
    _next_choice_id += 1
    return jsonify({"ok": True, "choice": choice})

@app.route("/api/choices/<int:cid>", methods=["PUT"])
@require_login
def update_choice(cid):
    d = request.json
    for ch in CHOICES:
        if ch["id"] == cid:
            ch["name"] = d.get("name", ch["name"])
            ch["type"] = d.get("type", ch["type"])
            ch["min_select"] = int(d.get("min_select", ch["min_select"]))
            ch["max_select"] = int(d.get("max_select", ch["max_select"]))
            ch["options"] = d.get("options", ch["options"])
            return jsonify({"ok": True, "choice": ch})
    return jsonify({"ok": False, "msg": "Not found"}), 404

@app.route("/api/choices/<int:cid>", methods=["DELETE"])
@require_login
def delete_choice(cid):
    for i, ch in enumerate(CHOICES):
        if ch["id"] == cid:
            CHOICES.pop(i)
            # Remove from items
            for item in ITEMS:
                if cid in item.get("choices", []):
                    item["choices"].remove(cid)
            return jsonify({"ok": True})
    return jsonify({"ok": False}), 404

# ─── Menu Items API ───────────────────────────────────────────────────────────
@app.route("/api/items", methods=["GET"])
@require_login
def get_items():
    return jsonify(ITEMS)

@app.route("/api/items", methods=["POST"])
@require_login
def add_item():
    global _next_id
    d = request.json
    item = {
        "id": _next_id,
        "name": d["name"],
        "category": d["category"],
        "price": float(d["price"]),
        "stock": int(d["stock"]),
        "emoji": d.get("emoji", "🍽️"),
        "has_vat": bool(d.get("has_vat", True)),
        "choices": [int(x) for x in d.get("choices", [])],
    }
    ITEMS.append(item)
    _next_id += 1
    return jsonify({"ok": True, "item": item})

@app.route("/api/items/<int:item_id>", methods=["PUT"])
@require_login
def update_item(item_id):
    d = request.json
    for item in ITEMS:
        if item["id"] == item_id:
            for k in ("name","category","emoji"):
                if k in d: item[k] = d[k]
            if "price" in d: item["price"] = float(d["price"])
            if "stock" in d: item["stock"] = int(d["stock"])
            if "has_vat" in d: item["has_vat"] = bool(d["has_vat"])
            if "choices" in d: item["choices"] = [int(x) for x in d["choices"]]
            return jsonify({"ok": True, "item": item})
    return jsonify({"ok": False, "msg": "Item not found"}), 404

@app.route("/api/items/<int:item_id>", methods=["DELETE"])
@require_login
def delete_item(item_id):
    for i, item in enumerate(ITEMS):
        if item["id"] == item_id:
            ITEMS.pop(i)
            return jsonify({"ok": True})
    return jsonify({"ok": False, "msg": "Item not found"}), 404

# ─── Stock API ────────────────────────────────────────────────────────────────
@app.route("/api/stock/<int:item_id>/restock", methods=["POST"])
@require_login
def restock(item_id):
    qty = int(request.json.get("qty", 0))
    for item in ITEMS:
        if item["id"] == item_id:
            item["stock"] += qty
            return jsonify({"ok": True, "stock": item["stock"]})
    return jsonify({"ok": False}), 404

# ─── Orders / Payment API ─────────────────────────────────────────────────────
@app.route("/api/pay", methods=["POST"])
@require_login
def pay():
    if not SHIFT["open"]:
        return jsonify({"ok": False, "msg": "กรุณาเปิดกะก่อน"}), 400
    d = request.json
    order = d.get("order", [])
    table = d.get("table", "Walk-in")
    method = d.get("method", "cash")
    discount = float(d.get("discount", 0))

    for oi in order:
        for item in ITEMS:
            if item["id"] == oi["id"]:
                if item["stock"] < oi["qty"]:
                    return jsonify({"ok": False, "msg": f"Not enough stock for {item['name']}"}), 400
                item["stock"] -= oi["qty"]

    sub = sum(oi["price"] * oi["qty"] for oi in order)
    disc_amt = round(sub * discount / 100)
    after = sub - disc_amt

    # Per-item VAT: only items with has_vat=True
    vat_base = sum(
        oi["price"] * oi["qty"]
        for oi in order
        if oi.get("has_vat", True)
    )
    vat_base_after = round(vat_base * (1 - discount/100))
    vat = round(vat_base_after * 0.07)
    total = after + vat

    receipt = {
        "id": f"R{len(RECEIPTS)+1:04d}",
        "table": table, "items": order,
        "subtotal": sub, "discount": disc_amt,
        "vat": vat, "total": total,
        "method": method,
        "cashier": session["user"],
        "time": datetime.now().strftime("%H:%M"),
        "date": datetime.now().strftime("%d/%m/%Y"),
    }
    RECEIPTS.insert(0, receipt)
    return jsonify({"ok": True, "receipt": receipt})

@app.route("/api/hold", methods=["POST"])
@require_login
def hold_order():
    d = request.json
    HELD_ORDERS.append({"table": d.get("table","Hold"), "items": d.get("order",[]), "time": datetime.now().strftime("%H:%M")})
    return jsonify({"ok": True, "count": len(HELD_ORDERS)})

@app.route("/api/held", methods=["GET"])
@require_login
def get_held():
    return jsonify(HELD_ORDERS)

@app.route("/api/held/<int:idx>/recall", methods=["POST"])
@require_login
def recall_held(idx):
    if 0 <= idx < len(HELD_ORDERS):
        order = HELD_ORDERS.pop(idx)
        return jsonify({"ok": True, "order": order})
    return jsonify({"ok": False}), 404

@app.route("/api/receipts", methods=["GET"])
@require_login
def get_receipts():
    return jsonify(RECEIPTS)

# ─── HTML Frontend ────────────────────────────────────────────────────────────
HTML = r"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>โตเกียวป่ะ POS</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
:root{--bg:#0f0f0f;--surface:#1a1a1a;--card:#222;--border:#2e2e2e;--accent:#e8a830;--green:#2d9e5f;--red:#c4461e;--orange:#e87f30;--blue:#4a9edd;--text:#f0ede6;--muted:#8a8680;--font:'Segoe UI',sans-serif}
body{background:var(--bg);color:var(--text);font-family:var(--font);height:100vh;display:flex;flex-direction:column;overflow:hidden}
input,select,button,textarea{font-family:var(--font)}

/* LOGIN */
#loginScreen{position:fixed;inset:0;background:#0a0a0a;display:flex;align-items:center;justify-content:center;z-index:999;flex-direction:column;gap:28px}
.login-brand{text-align:center}.login-brand h1{font-size:38px;font-weight:800;color:var(--accent);letter-spacing:4px}
.login-brand p{color:var(--muted);letter-spacing:3px;font-size:12px;margin-top:4px}
.login-box{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:36px 44px;width:340px}
.login-box h2{font-size:20px;margin-bottom:4px}.login-box p{color:var(--muted);font-size:13px;margin-bottom:28px}
.field{margin-bottom:16px}.field label{display:block;font-size:11px;color:var(--muted);letter-spacing:1px;text-transform:uppercase;margin-bottom:5px}
.field input,.field select,.field textarea{width:100%;background:var(--card);border:1px solid var(--border);color:var(--text);padding:10px 12px;border-radius:5px;font-size:14px;outline:none;transition:border .15s}
.field input:focus,.field select:focus,.field textarea:focus{border-color:var(--accent)}
.btn-primary{width:100%;background:var(--accent);color:#0a0a0a;border:none;padding:11px;border-radius:5px;font-size:15px;font-weight:700;cursor:pointer;letter-spacing:1px}
.btn-primary:hover{background:#d49420}.err{color:var(--red);font-size:12px;margin-top:8px;min-height:18px}
.hint{color:var(--muted);font-size:11px;text-align:center;margin-top:12px}

/* TOPBAR */
#appBody{display:none;flex-direction:column;flex:1;overflow:hidden}
.topbar{background:var(--surface);border-bottom:1px solid var(--border);padding:9px 20px;display:flex;align-items:center;justify-content:space-between;flex-shrink:0}
.logo{font-size:18px;font-weight:800;color:var(--accent);letter-spacing:2px}.logo span{color:var(--text);font-weight:400}
.topbar-mid{display:flex;gap:18px;font-size:13px;color:var(--muted)}.topbar-mid b{color:var(--text)}
.topbar-right{display:flex;align-items:center;gap:10px}
.shift-btn{padding:5px 14px;border-radius:4px;cursor:pointer;font-size:12px;font-weight:700;border:1.5px solid}
.shift-open-btn{background:rgba(45,158,95,.12);border-color:var(--green);color:var(--green)}
.shift-open-btn:hover{background:rgba(45,158,95,.25)}
.shift-close-btn{background:rgba(196,70,30,.12);border-color:var(--red);color:var(--red)}
.shift-close-btn:hover{background:rgba(196,70,30,.25)}
.user-btn{background:var(--card);border:1px solid var(--border);color:var(--text);padding:5px 14px;border-radius:4px;cursor:pointer;font-size:13px;display:flex;align-items:center;gap:6px}
.user-btn:hover{border-color:var(--red);color:var(--red)}.dot{width:7px;height:7px;border-radius:50%;background:var(--green);display:inline-block}

/* LAYOUT */
.main{display:flex;flex:1;overflow:hidden}
.sidebar{width:195px;background:var(--surface);border-right:1px solid var(--border);display:flex;flex-direction:column;flex-shrink:0}
.nav-section{padding:10px 16px 4px;font-size:10px;color:var(--muted);letter-spacing:1px;text-transform:uppercase}
.nav-item{padding:11px 18px;font-size:13px;cursor:pointer;color:var(--muted);display:flex;align-items:center;gap:10px;border-left:3px solid transparent;transition:all .13s}
.nav-item:hover{color:var(--text);background:rgba(255,255,255,.03)}
.nav-item.active{color:var(--accent);border-left-color:var(--accent);background:rgba(232,168,48,.06)}
.nav-icon{font-size:15px;width:18px;text-align:center}
.held-badge{background:var(--orange);color:#000;border-radius:10px;font-size:10px;font-weight:700;padding:1px 7px;margin-left:auto}
.sidebar-footer{margin-top:auto;padding:14px 16px;border-top:1px solid var(--border);font-size:12px;color:var(--muted)}
.shift-status-bar{padding:6px 16px;font-size:11px;font-weight:700;text-align:center;letter-spacing:.5px}
.shift-status-bar.on{background:rgba(45,158,95,.15);color:var(--green)}
.shift-status-bar.off{background:rgba(196,70,30,.1);color:var(--red)}
.content{flex:1;overflow-y:auto;padding:22px;background:var(--bg)}
.page{display:none}.page.active{display:block}
.page-header{display:flex;align-items:center;justify-content:space-between;margin-bottom:20px}
.page-title{font-size:20px;font-weight:700}.page-sub{font-size:12px;color:var(--muted);font-weight:400;margin-left:8px}

/* BUTTONS */
.btn{border-radius:5px;cursor:pointer;font-size:13px;font-weight:600;padding:7px 16px;border:1px solid;transition:all .12s}
.btn-accent{background:var(--accent);border-color:var(--accent);color:#0a0a0a}.btn-accent:hover{background:#d49420}
.btn-ghost{background:transparent;border-color:var(--border);color:var(--muted)}.btn-ghost:hover{border-color:var(--accent);color:var(--accent)}
.btn-danger{background:transparent;border-color:var(--border);color:var(--muted)}.btn-danger:hover{border-color:var(--red);color:var(--red)}
.btn-green{background:var(--green);border-color:var(--green);color:#fff}.btn-green:hover{background:#25864f}
.btn-blue{background:var(--blue);border-color:var(--blue);color:#fff}.btn-blue:hover{background:#3a8ecd}
.btn-sm{padding:4px 11px;font-size:12px}

/* POS */
.pos-layout{display:grid;grid-template-columns:1fr 340px;gap:16px;height:calc(100vh - 104px)}
.cat-tabs{display:flex;gap:7px;flex-wrap:wrap;margin-bottom:12px}
.cat-tab{background:var(--card);border:1px solid var(--border);color:var(--muted);padding:5px 14px;border-radius:4px;cursor:pointer;font-size:12px;transition:all .12s}
.cat-tab:hover{border-color:var(--accent);color:var(--text)}
.cat-tab.active{background:var(--accent);border-color:var(--accent);color:#0a0a0a;font-weight:700}
.menu-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px;overflow-y:auto;align-content:start}
.menu-card{background:var(--card);border:1px solid var(--border);border-radius:7px;padding:13px;cursor:pointer;transition:all .13s;user-select:none;position:relative}
.menu-card:hover:not(.out){border-color:var(--accent);transform:translateY(-1px)}
.menu-card.out{opacity:.35;pointer-events:none;cursor:default}
.mc-vat{position:absolute;top:5px;right:6px;font-size:9px;background:rgba(74,158,221,.18);color:var(--blue);padding:1px 5px;border-radius:3px;font-weight:700}
.mc-emoji{font-size:26px;margin-bottom:7px}
.mc-name{font-size:12px;font-weight:600;margin-bottom:2px;line-height:1.3}
.mc-price{font-size:14px;color:var(--accent);font-weight:700}
.mc-stock{font-size:10px;color:var(--muted);margin-top:2px}
.mc-stock.low{color:var(--orange)}.mc-stock.out{color:var(--red)}

/* ORDER PANEL */
.order-panel{background:var(--surface);border:1px solid var(--border);border-radius:8px;display:flex;flex-direction:column;overflow:hidden}
.op-head{padding:12px 14px;border-bottom:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-shrink:0}
.op-head b{font-size:13px}
.table-sel{background:var(--card);border:1px solid var(--border);color:var(--text);padding:5px 9px;border-radius:4px;font-size:12px}
.op-body{flex:1;overflow-y:auto;padding:8px}
.empty-msg{text-align:center;color:var(--muted);padding:36px 16px;font-size:13px}
.oi{display:flex;align-items:flex-start;gap:7px;padding:7px 0;border-bottom:1px solid var(--border)}
.oi:last-child{border-bottom:none}
.oi-info{flex:1}
.oi-name{font-size:12px;line-height:1.3;font-weight:600}
.oi-choices{font-size:10px;color:var(--muted);margin-top:2px}
.oi-controls{display:flex;align-items:center;gap:5px;margin-top:2px}
.oi-btn{background:var(--card);border:1px solid var(--border);color:var(--text);width:20px;height:20px;border-radius:3px;cursor:pointer;font-size:13px;line-height:1;display:flex;align-items:center;justify-content:center}
.oi-btn:hover{border-color:var(--accent);color:var(--accent)}
.oi-qty{font-size:12px;min-width:16px;text-align:center}
.oi-price{font-size:12px;color:var(--accent);min-width:52px;text-align:right;padding-top:2px}
.oi-del{color:var(--muted);cursor:pointer;font-size:15px;padding:2px 4px;line-height:1;flex-shrink:0}.oi-del:hover{color:var(--red)}
.op-foot{padding:12px 14px;border-top:1px solid var(--border);flex-shrink:0}
.tot-row{display:flex;justify-content:space-between;font-size:12px;color:var(--muted);margin-bottom:4px}
.tot-row.grand{font-size:16px;font-weight:700;color:var(--text);padding-top:8px;margin-top:4px;border-top:1px solid var(--border)}
.tot-row.grand span:last-child{color:var(--accent)}
.disc-wrap{margin:8px 0;display:flex;gap:6px;align-items:center}
.disc-wrap label{font-size:11px;color:var(--muted);white-space:nowrap}
.disc-wrap input{flex:1;background:var(--card);border:1px solid var(--border);color:var(--text);padding:5px 8px;border-radius:4px;font-size:12px;outline:none}
.disc-wrap input:focus{border-color:var(--accent)}
.op-btns{display:flex;flex-direction:column;gap:6px;margin-top:10px}

/* STOCK */
.stock-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px}
.stock-card{background:var(--card);border:1px solid var(--border);border-radius:7px;padding:14px}
.sc-top{display:flex;align-items:center;gap:8px;margin-bottom:6px}
.sc-emoji{font-size:18px}.sc-name{font-size:13px;font-weight:600;flex:1}.sc-cat{font-size:11px;color:var(--muted)}
.bar-wrap{background:var(--surface);border-radius:3px;height:5px;margin:8px 0}
.bar-fill{height:5px;border-radius:3px;background:var(--green);transition:width .4s}
.bar-fill.low{background:var(--orange)}.bar-fill.critical{background:var(--red)}
.sc-meta{display:flex;justify-content:space-between;font-size:11px;color:var(--muted)}
.sc-meta b{color:var(--text)}

/* REPORTS */
.stats-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:24px}
.stat{background:var(--card);border:1px solid var(--border);border-radius:7px;padding:14px}
.stat-label{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;margin-bottom:6px}
.stat-val{font-size:22px;font-weight:700;color:var(--accent)}
.stat-val.green{color:var(--green)}.stat-val.blue{color:var(--blue)}
.receipt-list{display:flex;flex-direction:column;gap:7px}
.receipt-row{background:var(--card);border:1px solid var(--border);border-radius:5px;padding:10px 14px;display:flex;align-items:center;gap:12px;font-size:13px}
.rr-id{color:var(--muted);min-width:55px}.rr-table{min-width:70px;font-weight:600}
.rr-info{flex:1;color:var(--muted);font-size:12px}
.rr-method{font-size:11px;background:var(--surface);border:1px solid var(--border);padding:2px 8px;border-radius:3px;color:var(--muted)}
.rr-amt{font-weight:700;color:var(--accent);min-width:65px;text-align:right}
.rr-time{color:var(--muted);font-size:11px;min-width:45px;text-align:right}

/* ITEMS MGMT */
.item-list{display:flex;flex-direction:column;gap:8px}
.item-row{background:var(--card);border:1px solid var(--border);border-radius:6px;padding:11px 14px;display:flex;align-items:center;gap:12px}
.ir-emoji{font-size:20px}.ir-name{font-size:14px;font-weight:600}
.ir-sub{font-size:12px;color:var(--muted)}.ir-info{flex:1}
.ir-price{background:var(--surface);border:1px solid var(--border);padding:4px 10px;border-radius:4px;font-size:13px;color:var(--accent);margin-right:6px}
.ir-vat{font-size:10px;padding:3px 6px;border-radius:3px;font-weight:700}
.ir-vat.on{background:rgba(74,158,221,.15);color:var(--blue)}
.ir-vat.off{background:var(--surface);color:var(--muted)}

/* CHOICES MGMT */
.choice-list{display:flex;flex-direction:column;gap:10px}
.choice-card{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:14px}
.choice-card-head{display:flex;align-items:center;gap:10px;margin-bottom:8px}
.choice-card-name{font-size:14px;font-weight:700;flex:1}
.choice-type-badge{font-size:10px;padding:3px 8px;border-radius:3px;font-weight:700}
.type-single{background:rgba(45,158,95,.15);color:var(--green)}
.type-multiple{background:rgba(232,168,48,.15);color:var(--accent)}
.choice-options{display:flex;flex-wrap:wrap;gap:6px;margin-top:4px}
.choice-opt{background:var(--surface);border:1px solid var(--border);padding:3px 9px;border-radius:4px;font-size:11px;color:var(--muted)}
.choice-opt-price{color:var(--accent)}

/* HELD ORDERS */
.held-list{display:flex;flex-direction:column;gap:8px}
.held-row{background:var(--card);border:1px solid var(--border);border-radius:6px;padding:12px 16px;display:flex;align-items:center;gap:12px}
.hr-info{flex:1}.hr-table{font-weight:600;font-size:14px}.hr-meta{font-size:12px;color:var(--muted);margin-top:2px}

/* MODALS */
.modal-bg{position:fixed;inset:0;background:rgba(0,0,0,.75);z-index:500;display:none;align-items:center;justify-content:center}
.modal-bg.open{display:flex}
.modal{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:28px;width:420px;max-height:90vh;overflow-y:auto}
.modal.wide{width:560px}
.modal h3{font-size:17px;font-weight:700;color:var(--accent);margin-bottom:20px}
.modal-btns{display:flex;gap:10px;margin-top:20px}
.modal-btns button{flex:1;padding:10px;border-radius:5px;cursor:pointer;font-size:14px;font-weight:600;border:1px solid}
.m-cancel{background:var(--card);border-color:var(--border);color:var(--muted)}.m-cancel:hover{border-color:var(--muted)}
.m-ok{background:var(--accent);border-color:var(--accent);color:#0a0a0a}.m-ok:hover{background:#d49420}
.m-red{background:var(--red);border-color:var(--red);color:#fff}.m-red:hover{background:#a33818}
.pay-methods{display:grid;grid-template-columns:repeat(3,1fr);gap:9px;margin:14px 0}
.pm{background:var(--card);border:2px solid var(--border);border-radius:6px;padding:12px 6px;text-align:center;cursor:pointer;transition:all .13s}
.pm:hover,.pm.sel{border-color:var(--accent);color:var(--accent)}
.pm-icon{font-size:20px;margin-bottom:3px}.pm-label{font-size:12px}

/* Toggle switch */
.toggle-wrap{display:flex;align-items:center;gap:10px;padding:8px 0}
.toggle-wrap label{font-size:13px;color:var(--text);flex:1}
.toggle{position:relative;width:38px;height:20px;flex-shrink:0}
.toggle input{opacity:0;width:0;height:0}
.toggle-slider{position:absolute;cursor:pointer;inset:0;background:var(--border);border-radius:20px;transition:.2s}
.toggle-slider:before{content:'';position:absolute;height:14px;width:14px;left:3px;bottom:3px;background:var(--muted);border-radius:50%;transition:.2s}
.toggle input:checked+.toggle-slider{background:var(--green)}
.toggle input:checked+.toggle-slider:before{transform:translateX(18px);background:#fff}

/* Choice options editor */
.choice-opt-editor{display:flex;gap:8px;align-items:center;margin-bottom:6px}
.choice-opt-editor input{background:var(--card);border:1px solid var(--border);color:var(--text);padding:6px 9px;border-radius:4px;font-size:13px;outline:none}
.choice-opt-editor input:focus{border-color:var(--accent)}
.opt-del-btn{background:none;border:none;color:var(--muted);cursor:pointer;font-size:16px;padding:2px 5px;line-height:1}
.opt-del-btn:hover{color:var(--red)}

/* Shift summary box */
.shift-summary{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:16px;margin:16px 0}
.ss-row{display:flex;justify-content:space-between;padding:4px 0;font-size:13px;border-bottom:1px solid var(--border)}
.ss-row:last-child{border-bottom:none}
.ss-row.total{font-size:15px;font-weight:700;padding-top:10px;margin-top:4px}
.ss-row.total span:last-child{color:var(--accent)}
.ss-row.positive span:last-child{color:var(--green)}
.ss-row.negative span:last-child{color:var(--red)}

/* Choice selector in order */
.choice-modal-section{margin-bottom:16px}
.choice-modal-title{font-size:13px;font-weight:700;margin-bottom:6px;color:var(--accent)}
.choice-modal-sub{font-size:11px;color:var(--muted);margin-bottom:8px}
.choice-opt-btn{display:inline-flex;align-items:center;gap:5px;background:var(--card);border:1.5px solid var(--border);color:var(--text);padding:6px 12px;border-radius:5px;cursor:pointer;font-size:12px;margin:3px;transition:all .12s}
.choice-opt-btn:hover{border-color:var(--accent)}
.choice-opt-btn.sel{border-color:var(--accent);background:rgba(232,168,48,.12);color:var(--accent);font-weight:600}
.choice-opt-price{font-size:10px;color:var(--muted)}
.choice-opt-btn.sel .choice-opt-price{color:var(--accent)}

/* TOAST */
.toast{position:fixed;bottom:20px;right:20px;padding:10px 18px;border-radius:6px;font-size:13px;font-weight:600;z-index:9999;transform:translateY(60px);transition:transform .25s;pointer-events:none;max-width:300px}
.toast.show{transform:translateY(0)}

/* SCROLLBAR */
::-webkit-scrollbar{width:5px;height:5px}::-webkit-scrollbar-track{background:transparent}
::-webkit-scrollbar-thumb{background:var(--border);border-radius:3px}::-webkit-scrollbar-thumb:hover{background:var(--muted)}
</style>
</head>
<body>

<!-- LOGIN -->
<div id="loginScreen">
  <div class="login-brand"><h1>โตเกียวป่ะ</h1><p>POINT OF SALE SYSTEM</p></div>
  <div class="login-box">
    <h2>Staff Login</h2><p>Enter your credentials to continue</p>
    <div class="field"><label>Username</label><input id="lUser" value="admin" autocomplete="off"></div>
    <div class="field"><label>Password</label><input id="lPass" type="password" value="1234"></div>
    <div class="err" id="lErr"></div>
    <button class="btn-primary" onclick="doLogin()">SIGN IN</button>
    <div class="hint">admin/1234 · cashier/0000 · manager/9999</div>
  </div>
</div>

<!-- APP -->
<div id="appBody">
  <div class="topbar">
    <div class="logo">โตเกียวป่ะ <span>POS</span></div>
    <div class="topbar-mid">
      <span id="clock">00:00</span>
      <span>Table: <b id="tableLabel">—</b></span>
      <span>Shift: <b id="shiftLabel">—</b></span>
    </div>
    <div class="topbar-right">
      <button id="shiftToggleBtn" class="shift-btn shift-open-btn" onclick="handleShiftBtn()">🔓 เปิดกะ</button>
      <button class="user-btn" onclick="doLogout()"><span class="dot"></span><span id="roleLabel">—</span>&nbsp;Logout</button>
    </div>
  </div>
  <div class="main">
    <div class="sidebar">
      <div class="shift-status-bar off" id="shiftBar">⛔ ยังไม่เปิดกะ</div>
      <div class="nav-section">Orders</div>
      <div class="nav-item active" onclick="showPage('pos',this)"><span class="nav-icon">🧾</span> New Order</div>
      <div class="nav-item" onclick="showPage('held',this)"><span class="nav-icon">⏸️</span> Held <span class="held-badge" id="heldBadge" style="display:none">0</span></div>
      <div class="nav-section">Management</div>
      <div class="nav-item" onclick="showPage('items',this)"><span class="nav-icon">🍽️</span> Menu Items</div>
      <div class="nav-item" onclick="showPage('choices',this)"><span class="nav-icon">🎛️</span> Choices</div>
      <div class="nav-item" onclick="showPage('stock',this)"><span class="nav-icon">📦</span> Stock</div>
      <div class="nav-item" onclick="showPage('reports',this)"><span class="nav-icon">📊</span> Reports</div>
      <div class="sidebar-footer" id="sidebarUser">—</div>
    </div>
    <div class="content">
      <!-- POS -->
      <div id="page-pos" class="page active">
        <div class="pos-layout">
          <div style="display:flex;flex-direction:column;gap:0">
            <div class="cat-tabs" id="catTabs"></div>
            <div class="menu-grid" id="menuGrid" style="flex:1"></div>
          </div>
          <div class="order-panel">
            <div class="op-head">
              <b>Current Order</b>
              <select class="table-sel" id="tableSelect" onchange="setTable()">
                <option value="">— Table —</option>
                <option>T1</option><option>T2</option><option>T3</option><option>T4</option><option>T5</option>
                <option>Bar</option><option>Take Out</option><option>Delivery</option>
              </select>
            </div>
            <div class="op-body" id="orderBody"><div class="empty-msg">Tap items to add to order</div></div>
            <div class="op-foot">
              <div class="tot-row"><span>Subtotal</span><span id="tSub">฿0</span></div>
              <div class="disc-wrap"><label>Discount %</label><input type="number" id="discPct" min="0" max="100" placeholder="0" oninput="renderTotals()"></div>
              <div class="tot-row"><span>Discount</span><span id="tDisc">−฿0</span></div>
              <div class="tot-row"><span>VAT 7% (เฉพาะรายการที่มี VAT)</span><span id="tVat">฿0</span></div>
              <div class="tot-row grand"><span>TOTAL</span><span id="tTotal">฿0</span></div>
              <div class="op-btns">
                <button class="btn btn-green" onclick="openPay()">💳 Pay Now</button>
                <button class="btn btn-ghost" onclick="holdOrder()">⏸ Hold Order</button>
                <button class="btn btn-danger" onclick="clearOrder()">🗑 Clear</button>
              </div>
            </div>
          </div>
        </div>
      </div>
      <!-- HELD -->
      <div id="page-held" class="page">
        <div class="page-header"><div class="page-title">Held Orders</div></div>
        <div class="held-list" id="heldList"></div>
      </div>
      <!-- ITEMS -->
      <div id="page-items" class="page">
        <div class="page-header">
          <div class="page-title">Menu Items</div>
          <button class="btn btn-accent" onclick="openAddItem()">+ Add Item</button>
        </div>
        <div class="item-list" id="itemList"></div>
      </div>
      <!-- CHOICES -->
      <div id="page-choices" class="page">
        <div class="page-header">
          <div class="page-title">Choice Groups <span class="page-sub">จัดการตัวเลือกเมนู</span></div>
          <button class="btn btn-accent" onclick="openAddChoice()">+ Add Choice</button>
        </div>
        <div class="choice-list" id="choiceList"></div>
      </div>
      <!-- STOCK -->
      <div id="page-stock" class="page">
        <div class="page-header">
          <div class="page-title">Stock Management <span class="page-sub">Orange = low · Red = critical</span></div>
        </div>
        <div class="stock-grid" id="stockGrid"></div>
      </div>
      <!-- REPORTS -->
      <div id="page-reports" class="page">
        <div class="page-header"><div class="page-title">Sales Reports</div></div>
        <div class="stats-grid" id="statsGrid"></div>
        <div style="font-size:13px;color:var(--muted);margin-bottom:10px;font-weight:600">Recent Transactions</div>
        <div class="receipt-list" id="receiptList"></div>
      </div>
    </div>
  </div>
</div>

<!-- MODALS -->

<!-- Open Shift Modal -->
<div class="modal-bg" id="openShiftModal">
  <div class="modal">
    <h3>🔓 เปิดกะ</h3>
    <div class="field">
      <label>เงินทอนเปิดร้าน (฿)</label>
      <input type="number" id="openCashInput" value="1000" min="0" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:10px 12px;border-radius:5px;font-size:20px;width:100%;outline:none;font-weight:700">
    </div>
    <div style="font-size:12px;color:var(--muted);margin-top:-8px;margin-bottom:8px">กรอกจำนวนเงินสดที่เตรียมไว้ในลิ้นชักก่อนเปิดร้าน</div>
    <div class="modal-btns">
      <button class="m-cancel" onclick="closeModal('openShiftModal')">ยกเลิก</button>
      <button class="m-ok" onclick="doOpenShift()">✅ เปิดกะ</button>
    </div>
  </div>
</div>

<!-- Close Shift Modal -->
<div class="modal-bg" id="closeShiftModal">
  <div class="modal wide">
    <h3>🔒 ปิดกะ</h3>
    <div id="closeShiftSummary"></div>
    <div class="field" style="margin-top:12px">
      <label>เงินที่นับได้จริง (฿)</label>
      <input type="number" id="closeCashInput" value="0" min="0" oninput="calcCloseDiff()"
        style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:10px 12px;border-radius:5px;font-size:20px;width:100%;outline:none;font-weight:700">
    </div>
    <div id="closeDiffBox" style="font-size:14px;font-weight:700;padding:8px 12px;border-radius:5px;margin-bottom:8px;background:var(--card)">ผลต่าง: ฿0</div>
    <div class="modal-btns">
      <button class="m-cancel" onclick="closeModal('closeShiftModal')">ยกเลิก</button>
      <button class="m-red" onclick="doCloseShift()">🔒 ปิดกะ & พิมพ์รายงาน</button>
    </div>
  </div>
</div>

<!-- Payment Modal -->
<div class="modal-bg" id="payModal">
  <div class="modal">
    <h3>💳 Payment</h3>
    <div class="tot-row grand" style="margin-bottom:12px"><span>Amount Due</span><span id="payDue">฿0</span></div>
    <div class="pay-methods">
      <div class="pm sel" onclick="selPay(this,'cash')"><div class="pm-icon">💵</div><div class="pm-label">Cash</div></div>
      <div class="pm" onclick="selPay(this,'card')"><div class="pm-icon">💳</div><div class="pm-label">Card</div></div>
      <div class="pm" onclick="selPay(this,'qr')"><div class="pm-icon">📱</div><div class="pm-label">QR Pay</div></div>
    </div>
    <div id="cashSection">
      <div class="field"><label>Cash Received (฿)</label>
        <input type="number" id="cashIn" oninput="calcChange()" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:15px;width:100%;outline:none">
      </div>
      <div id="changeRow" style="display:none;padding:8px 0;font-size:14px;font-weight:700">Change: <span id="changeAmt" style="color:var(--green)">฿0</span></div>
    </div>
    <div class="modal-btns">
      <button class="m-cancel" onclick="closeModal('payModal')">Cancel</button>
      <button class="m-ok" onclick="confirmPay()">Confirm Payment</button>
    </div>
  </div>
</div>

<!-- Item Modal -->
<div class="modal-bg" id="itemModal">
  <div class="modal wide">
    <h3 id="iModalTitle">Add Menu Item</h3>
    <div class="field"><label>Name</label><input id="iName" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:14px;width:100%;outline:none"></div>
    <div class="field"><label>Category</label>
      <select id="iCat" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:14px;width:100%;outline:none">
        <option>Appetizer</option><option>Main</option><option>Seafood</option><option>Noodles</option><option>Drink</option><option>Dessert</option>
      </select>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
      <div class="field"><label>Price (฿)</label><input type="number" id="iPrice" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:14px;width:100%;outline:none"></div>
      <div class="field"><label>Stock</label><input type="number" id="iStock" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:14px;width:100%;outline:none"></div>
    </div>
    <div class="field"><label>Emoji</label><input id="iEmoji" maxlength="2" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:22px;width:70px;outline:none"></div>

    <!-- VAT Toggle -->
    <div class="toggle-wrap" style="background:var(--card);border:1px solid var(--border);padding:10px 14px;border-radius:6px;margin-bottom:14px">
      <label>🧾 คิด VAT 7% สำหรับสินค้านี้</label>
      <label class="toggle"><input type="checkbox" id="iVat" checked><span class="toggle-slider"></span></label>
    </div>

    <!-- Choices binding -->
    <div style="margin-bottom:14px">
      <div style="font-size:11px;color:var(--muted);letter-spacing:1px;text-transform:uppercase;margin-bottom:8px">ผูก Choice Groups</div>
      <div id="iChoicesList" style="display:flex;flex-wrap:wrap;gap:6px;min-height:30px"></div>
      <div style="font-size:11px;color:var(--muted);margin-top:4px">คลิกเพื่อเลือก/ยกเลิก choice ที่ต้องการผูกกับสินค้านี้</div>
    </div>

    <input type="hidden" id="iEditId" value="">
    <div class="modal-btns">
      <button class="m-cancel" onclick="closeModal('itemModal')">Cancel</button>
      <button class="m-ok" onclick="saveItem()">Save</button>
    </div>
  </div>
</div>

<!-- Choice Modal -->
<div class="modal-bg" id="choiceModal">
  <div class="modal wide">
    <h3 id="cModalTitle">Add Choice Group</h3>
    <div class="field"><label>ชื่อกลุ่ม Choice</label><input id="cName" placeholder="เช่น ระดับความเผ็ด, ท็อปปิ้ง" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:14px;width:100%;outline:none"></div>

    <!-- Type selector -->
    <div style="margin-bottom:14px">
      <div style="font-size:11px;color:var(--muted);letter-spacing:1px;text-transform:uppercase;margin-bottom:8px">ประเภทการเลือก</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
        <div id="cTypeSingle" class="pm sel" onclick="setCType('single')" style="border-radius:6px;padding:12px;text-align:center;cursor:pointer;border:2px solid var(--accent)">
          <div style="font-size:18px;margin-bottom:4px">☑️</div>
          <div style="font-size:12px;font-weight:700">Single Choice</div>
          <div style="font-size:10px;color:var(--muted)">เลือกได้อย่างเดียว</div>
        </div>
        <div id="cTypeMultiple" class="pm" onclick="setCType('multiple')" style="border-radius:6px;padding:12px;text-align:center;cursor:pointer;border:2px solid var(--border)">
          <div style="font-size:18px;margin-bottom:4px">☑️☑️</div>
          <div style="font-size:12px;font-weight:700">Multiple Choice</div>
          <div style="font-size:10px;color:var(--muted)">เลือกได้หลายอย่าง</div>
        </div>
      </div>
    </div>

    <!-- Min / Max (shown only for multiple) -->
    <div id="cMinMaxSection" style="display:none;display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:14px">
      <div class="field"><label>เลือกขั้นต่ำ</label><input type="number" id="cMin" value="1" min="0" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:14px;width:100%;outline:none"></div>
      <div class="field"><label>เลือกสูงสุด</label><input type="number" id="cMax" value="3" min="1" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:14px;width:100%;outline:none"></div>
    </div>

    <!-- Options editor -->
    <div style="font-size:11px;color:var(--muted);letter-spacing:1px;text-transform:uppercase;margin-bottom:8px">ตัวเลือก (Options)</div>
    <div id="cOptionsEditor"></div>
    <button class="btn btn-ghost btn-sm" onclick="addChoiceOption()" style="margin-top:4px;width:100%">+ เพิ่มตัวเลือก</button>

    <input type="hidden" id="cEditId" value="">
    <div class="modal-btns">
      <button class="m-cancel" onclick="closeModal('choiceModal')">Cancel</button>
      <button class="m-ok" onclick="saveChoice()">Save</button>
    </div>
  </div>
</div>

<!-- Choice Selector (when adding item to order) -->
<div class="modal-bg" id="choiceSelectorModal">
  <div class="modal wide">
    <h3 id="choiceSelectorTitle">เลือกตัวเลือก</h3>
    <div id="choiceSelectorBody"></div>
    <div class="modal-btns">
      <button class="m-cancel" onclick="closeModal('choiceSelectorModal')">ยกเลิก</button>
      <button class="m-ok" onclick="confirmChoiceSelection()">เพิ่มลงออเดอร์</button>
    </div>
  </div>
</div>

<!-- Restock Modal -->
<div class="modal-bg" id="restockModal">
  <div class="modal">
    <h3>📦 Restock</h3>
    <div id="restockItemName" style="font-size:15px;margin-bottom:16px"></div>
    <div class="field"><label>Quantity to Add</label>
      <input type="number" id="restockQty" value="10" min="1" style="background:var(--card);border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:5px;font-size:15px;width:100%;outline:none">
    </div>
    <input type="hidden" id="restockId">
    <div class="modal-btns">
      <button class="m-cancel" onclick="closeModal('restockModal')">Cancel</button>
      <button class="m-ok" onclick="doRestock()">Restock</button>
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
let items=[], order=[], held=[], receipts=[], choices=[], currentTable='', payMethod='cash';
let shiftData={open:false};
let pendingItemId=null, pendingChoiceSelections={};

async function api(method,url,body){
  const r=await fetch(url,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
  return r.json();
}

// ─── AUTH ─────────────────────────────────────────────────────────────────────
async function doLogin(){
  const u=document.getElementById('lUser').value.trim();
  const p=document.getElementById('lPass').value;
  const res=await api('POST','/api/login',{username:u,password:p});
  if(res.ok){
    document.getElementById('loginScreen').style.display='none';
    document.getElementById('appBody').style.display='flex';
    document.getElementById('roleLabel').textContent=res.role;
    document.getElementById('sidebarUser').textContent=res.role+' · '+res.user;
    await loadAll(); startClock();
  } else {
    document.getElementById('lErr').textContent=res.msg;
    setTimeout(()=>document.getElementById('lErr').textContent='',2500);
  }
}
document.getElementById('lPass').addEventListener('keydown',e=>{if(e.key==='Enter')doLogin()});
document.getElementById('lUser').addEventListener('keydown',e=>{if(e.key==='Enter')doLogin()});

async function doLogout(){
  await api('POST','/api/logout');
  document.getElementById('loginScreen').style.display='flex';
  document.getElementById('appBody').style.display='none';
  order=[];currentTable='';
}

// ─── INIT ─────────────────────────────────────────────────────────────────────
async function loadAll(){
  [items, receipts, held, choices, shiftData] = await Promise.all([
    api('GET','/api/items'), api('GET','/api/receipts'),
    api('GET','/api/held'), api('GET','/api/choices'),
    api('GET','/api/shift'),
  ]);
  renderCats(); renderMenu(); renderItems(); renderStock(); renderReports(); renderHeld(); renderChoices();
  updateShiftUI();
}
function startClock(){
  setInterval(()=>{
    const n=new Date();
    document.getElementById('clock').textContent=n.toLocaleTimeString('th-TH',{hour:'2-digit',minute:'2-digit'});
    const h=n.getHours();
    document.getElementById('shiftLabel').textContent=h<5?'กะดึก':h<12?'กะเช้า':h<18?'กะบ่าย':'กะเย็น';
  },1000);
}

// ─── NAVIGATION ───────────────────────────────────────────────────────────────
function showPage(p,el){
  document.querySelectorAll('.page').forEach(x=>x.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(x=>x.classList.remove('active'));
  document.getElementById('page-'+p).classList.add('active');
  if(el) el.classList.add('active');
  if(p==='stock')renderStock();
  if(p==='reports'){api('GET','/api/receipts').then(r=>{receipts=r;renderReports();});}
  if(p==='held'){api('GET','/api/held').then(h=>{held=h;renderHeld();});}
  if(p==='choices') renderChoices();
}

// ─── SHIFT ────────────────────────────────────────────────────────────────────
function updateShiftUI(){
  const btn=document.getElementById('shiftToggleBtn');
  const bar=document.getElementById('shiftBar');
  if(shiftData.open){
    btn.textContent='🔒 ปิดกะ';
    btn.className='shift-btn shift-close-btn';
    bar.textContent='✅ กะเปิดอยู่ · '+shiftData.cashier;
    bar.className='shift-status-bar on';
  } else {
    btn.textContent='🔓 เปิดกะ';
    btn.className='shift-btn shift-open-btn';
    bar.textContent='⛔ ยังไม่เปิดกะ';
    bar.className='shift-status-bar off';
  }
}

function handleShiftBtn(){
  if(shiftData.open) openCloseShiftModal();
  else document.getElementById('openShiftModal').classList.add('open');
}

async function doOpenShift(){
  const cash=parseFloat(document.getElementById('openCashInput').value)||0;
  const res=await api('POST','/api/shift/open',{open_cash:cash});
  if(res.ok){
    shiftData=res.shift;
    updateShiftUI();
    closeModal('openShiftModal');
    toast('เปิดกะแล้ว · เงินเปิดร้าน ฿'+cash.toLocaleString(),'var(--green)');
  } else toast(res.msg,'var(--red)');
}

function openCloseShiftModal(){
  const cashSales=receipts.filter(r=>r.method==='cash').reduce((s,r)=>s+r.total,0);
  const totalSales=receipts.reduce((s,r)=>s+r.total,0);
  const expected=(shiftData.open_cash||0)+cashSales;
  document.getElementById('closeCashInput').value=expected;

  const methodTotals={};
  receipts.forEach(r=>{methodTotals[r.method]=(methodTotals[r.method]||0)+r.total});
  const methodRows=Object.entries(methodTotals).map(([m,a])=>`
    <div class="ss-row"><span>${{cash:'💵 Cash',card:'💳 Card',qr:'📱 QR'}[m]||m}</span><span>฿${a.toLocaleString()}</span></div>`).join('');

  document.getElementById('closeShiftSummary').innerHTML=`
    <div class="shift-summary">
      <div class="ss-row"><span>เปิดกะ</span><span>${shiftData.start_time||'—'}</span></div>
      <div class="ss-row"><span>เงินเปิดร้าน</span><span>฿${(shiftData.open_cash||0).toLocaleString()}</span></div>
      <div class="ss-row"><span>จำนวนบิล</span><span>${receipts.length} บิล</span></div>
      ${methodRows}
      <div class="ss-row total"><span>ยอดขายรวม</span><span>฿${totalSales.toLocaleString()}</span></div>
      <div class="ss-row"><span>ยอดที่ควรมีในลิ้นชัก</span><span style="color:var(--accent);font-weight:700">฿${expected.toLocaleString()}</span></div>
    </div>`;
  calcCloseDiff();
  document.getElementById('closeShiftModal').classList.add('open');
}

function calcCloseDiff(){
  const cashSales=receipts.filter(r=>r.method==='cash').reduce((s,r)=>s+r.total,0);
  const expected=(shiftData.open_cash||0)+cashSales;
  const actual=parseFloat(document.getElementById('closeCashInput').value)||0;
  const diff=actual-expected;
  const box=document.getElementById('closeDiffBox');
  if(diff>0){ box.style.background='rgba(45,158,95,.15)'; box.style.color='var(--green)'; box.textContent='ผลต่าง: +฿'+diff.toLocaleString()+' (เงินเกิน)';}
  else if(diff<0){ box.style.background='rgba(196,70,30,.15)'; box.style.color='var(--red)'; box.textContent='ผลต่าง: −฿'+Math.abs(diff).toLocaleString()+' (เงินขาด)';}
  else { box.style.background='rgba(45,158,95,.1)'; box.style.color='var(--green)'; box.textContent='ผลต่าง: ฿0 (เงินตรง ✓)';}
}

async function doCloseShift(){
  const closeCash=parseFloat(document.getElementById('closeCashInput').value)||0;
  const res=await api('POST','/api/shift/close',{close_cash:closeCash});
  if(res.ok){
    shiftData=res.summary.shift;
    updateShiftUI();
    closeModal('closeShiftModal');
    toast('ปิดกะแล้ว กำลังพิมพ์รายงาน...','var(--orange)');
    // Open PDF in new tab
    const pdfRes=await fetch('/api/shift/pdf',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({summary:res.summary})});
    const blob=await pdfRes.blob();
    const url=URL.createObjectURL(blob);
    window.open(url,'_blank');
  } else toast(res.msg,'var(--red)');
}

// ─── MENU ─────────────────────────────────────────────────────────────────────
let selCat='All';
function getCats(){return['All',...new Set(items.map(i=>i.category))]}
function renderCats(){
  document.getElementById('catTabs').innerHTML=getCats().map(c=>
    `<div class="cat-tab${c===selCat?' active':''}" onclick="setCat('${c}')">${c}</div>`).join('');
}
function setCat(c){selCat=c;renderCats();renderMenu();}
function renderMenu(){
  const list=selCat==='All'?items:items.filter(i=>i.category===selCat);
  document.getElementById('menuGrid').innerHTML=list.map(item=>{
    const out=item.stock<=0, low=item.stock>0&&item.stock<=5;
    return `<div class="menu-card${out?' out':''}" onclick="addItem(${item.id})">
      ${item.has_vat?'<div class="mc-vat">VAT</div>':''}
      <div class="mc-emoji">${item.emoji}</div>
      <div class="mc-name">${item.name}</div>
      <div class="mc-price">฿${item.price}</div>
      <div class="mc-stock${out?' out':low?' low':''}">${out?'หมด':low?'เหลือ '+item.stock:item.stock+' pcs'}</div>
    </div>`;
  }).join('');
}

function addItem(id){
  const item=items.find(i=>i.id===id);
  if(!item||item.stock<=0){toast('สินค้าหมด','var(--red)');return;}

  // Check if item has choices
  const itemChoices=(item.choices||[]).map(cid=>choices.find(c=>c.id===cid)).filter(Boolean);
  if(itemChoices.length>0){
    openChoiceSelector(item, itemChoices);
  } else {
    pushOrderItem(item, []);
  }
}

function pushOrderItem(item, selectedChoices){
  // Calculate extra price from choices
  const extraPrice=selectedChoices.reduce((s,sc)=>s+(sc.price_add||0),0);
  const totalPrice=item.price+extraPrice;
  const choiceLabel=selectedChoices.map(sc=>sc.label+(sc.price_add?'+฿'+sc.price_add:'')).join(', ');

  const ex=order.find(o=>o.id===item.id && o.choiceKey===choiceLabel);
  if(ex){
    const orig=items.find(x=>x.id===item.id);
    if(ex.qty>=(orig?orig.stock:99)){toast('เกิน stock','var(--orange)');return;}
    ex.qty++;
  } else {
    order.push({
      id:item.id, name:item.name, price:totalPrice,
      qty:1, emoji:item.emoji, has_vat:item.has_vat,
      choiceLabel, choiceKey:choiceLabel,
      selectedChoices,
    });
  }
  renderOrder(); renderMenu();
}

// ─── CHOICE SELECTOR ──────────────────────────────────────────────────────────
let pendingItem=null;

function openChoiceSelector(item, itemChoices){
  pendingItem=item;
  pendingChoiceSelections={};
  document.getElementById('choiceSelectorTitle').textContent=item.emoji+' '+item.name+' — เลือกตัวเลือก';

  const body=document.getElementById('choiceSelectorBody');
  body.innerHTML=itemChoices.map(ch=>{
    const isMultiple=ch.type==='multiple';
    const subtitle=isMultiple
      ?`เลือกได้ ${ch.min_select}–${ch.max_select} อย่าง`
      :'เลือกได้ 1 อย่าง';
    const badge=isMultiple
      ?`<span class="choice-type-badge type-multiple">Multiple</span>`
      :`<span class="choice-type-badge type-single">Single</span>`;
    const opts=ch.options.map(opt=>`
      <button class="choice-opt-btn" data-group="${ch.id}" data-label="${opt.label}" data-price="${opt.price_add||0}"
        onclick="toggleChoiceOpt(this,${ch.id},'${escHtml(opt.label)}',${opt.price_add||0},${isMultiple},${ch.min_select},${ch.max_select})">
        ${opt.label}${opt.price_add?`<span class="choice-opt-price">+฿${opt.price_add}</span>`:''}
      </button>`).join('');
    return `<div class="choice-modal-section">
      <div class="choice-modal-title">${ch.name} ${badge}</div>
      <div class="choice-modal-sub">${subtitle}</div>
      <div>${opts}</div>
    </div>`;
  }).join('');

  document.getElementById('choiceSelectorModal').classList.add('open');
}

function escHtml(s){return s.replace(/'/g,"\\'");}

function toggleChoiceOpt(btn, groupId, label, priceAdd, isMultiple, minSel, maxSel){
  if(!pendingChoiceSelections[groupId]) pendingChoiceSelections[groupId]=[];
  const sel=pendingChoiceSelections[groupId];
  const idx=sel.findIndex(x=>x.label===label);

  if(!isMultiple){
    // Single: deselect all others in group
    document.querySelectorAll(`.choice-opt-btn[data-group="${groupId}"]`).forEach(b=>b.classList.remove('sel'));
    if(idx>=0){
      sel.splice(0);
    } else {
      sel.splice(0);
      sel.push({label,price_add:priceAdd});
      btn.classList.add('sel');
    }
  } else {
    if(idx>=0){
      sel.splice(idx,1);
      btn.classList.remove('sel');
    } else {
      if(sel.length>=maxSel){toast(`เลือกได้สูงสุด ${maxSel} อย่าง`,'var(--orange)');return;}
      sel.push({label,price_add:priceAdd});
      btn.classList.add('sel');
    }
  }
}

function confirmChoiceSelection(){
  if(!pendingItem) return;
  const item=pendingItem;
  const itemChoices=(item.choices||[]).map(cid=>choices.find(c=>c.id===cid)).filter(Boolean);

  // Validate
  for(const ch of itemChoices){
    const sel=pendingChoiceSelections[ch.id]||[];
    if(ch.type==='single' && ch.options.length>0 && sel.length===0){
      toast(`กรุณาเลือก "${ch.name}"`, 'var(--red)'); return;
    }
    if(ch.type==='multiple'){
      if(sel.length < ch.min_select){
        toast(`"${ch.name}" ต้องเลือกอย่างน้อย ${ch.min_select} อย่าง`,'var(--red)'); return;
      }
    }
  }

  const allSelected=Object.values(pendingChoiceSelections).flat();
  pushOrderItem(item, allSelected);
  closeModal('choiceSelectorModal');
  pendingItem=null; pendingChoiceSelections={};
}

function setTable(){
  currentTable=document.getElementById('tableSelect').value;
  document.getElementById('tableLabel').textContent=currentTable||'—';
}

// ─── ORDER ────────────────────────────────────────────────────────────────────
function renderOrder(){
  const el=document.getElementById('orderBody');
  if(!order.length){el.innerHTML='<div class="empty-msg">Tap items to add to order</div>';renderTotals();return;}
  el.innerHTML=order.map((o,i)=>`<div class="oi">
    <div class="oi-info">
      <div class="oi-name">${o.emoji} ${o.name}${o.has_vat?'<span style="font-size:9px;color:var(--blue);margin-left:4px">VAT</span>':''}</div>
      ${o.choiceLabel?`<div class="oi-choices">• ${o.choiceLabel}</div>`:''}
      <div class="oi-controls">
        <button class="oi-btn" onclick="chgQty(${i},-1)">−</button>
        <span class="oi-qty">${o.qty}</span>
        <button class="oi-btn" onclick="chgQty(${i},1)">+</button>
      </div>
    </div>
    <div class="oi-price">฿${o.price*o.qty}</div>
    <div class="oi-del" onclick="rmItem(${i})">×</div>
  </div>`).join('');
  renderTotals();
}

function chgQty(i,d){
  const item=items.find(x=>x.id===order[i].id);
  order[i].qty+=d;
  if(order[i].qty<=0) order.splice(i,1);
  else if(item&&order[i].qty>item.stock){order[i].qty=item.stock;toast('เกิน stock','var(--orange)');}
  renderOrder(); renderMenu();
}
function rmItem(i){order.splice(i,1);renderOrder();renderMenu();}
function clearOrder(){order=[];renderOrder();renderMenu();}

function renderTotals(){
  const sub=order.reduce((s,o)=>s+o.price*o.qty,0);
  const disc=Math.min(100,Math.max(0,parseFloat(document.getElementById('discPct').value)||0));
  const discAmt=Math.round(sub*disc/100);
  const after=sub-discAmt;
  // VAT only on has_vat items
  const vatBase=order.filter(o=>o.has_vat).reduce((s,o)=>s+o.price*o.qty,0);
  const vatBaseAfter=Math.round(vatBase*(1-disc/100));
  const vat=Math.round(vatBaseAfter*0.07);
  const total=after+vat;
  document.getElementById('tSub').textContent='฿'+sub;
  document.getElementById('tDisc').textContent='−฿'+discAmt;
  document.getElementById('tVat').textContent='฿'+vat;
  document.getElementById('tTotal').textContent='฿'+total;
}

// ─── PAYMENT ──────────────────────────────────────────────────────────────────
function openPay(){
  if(!order.length){toast('ไม่มีรายการ','var(--red)');return;}
  if(!shiftData.open){toast('กรุณาเปิดกะก่อนชำระเงิน','var(--orange)');return;}
  document.getElementById('payDue').textContent=document.getElementById('tTotal').textContent;
  document.getElementById('cashIn').value='';
  document.getElementById('changeRow').style.display='none';
  document.getElementById('cashSection').style.display='block';
  payMethod='cash';
  document.querySelectorAll('.pm').forEach((x,i)=>x.classList.toggle('sel',i===0));
  document.getElementById('payModal').classList.add('open');
}
function selPay(el,m){
  payMethod=m; document.querySelectorAll('.pm').forEach(x=>x.classList.remove('sel')); el.classList.add('sel');
  document.getElementById('cashSection').style.display=m==='cash'?'block':'none';
  document.getElementById('changeRow').style.display='none';
}
function calcChange(){
  const due=parseInt(document.getElementById('payDue').textContent.replace('฿',''))||0;
  const cash=parseFloat(document.getElementById('cashIn').value)||0;
  const change=cash-due;
  document.getElementById('changeRow').style.display='block';
  document.getElementById('changeAmt').textContent='฿'+Math.max(0,change).toFixed(0);
  document.getElementById('changeAmt').style.color=change>=0?'var(--green)':'var(--red)';
}
async function confirmPay(){
  const due=parseInt(document.getElementById('payDue').textContent.replace('฿',''));
  if(payMethod==='cash'){
    const cash=parseFloat(document.getElementById('cashIn').value)||0;
    if(cash<due){toast('เงินไม่พอ','var(--red)');return;}
  }
  const disc=parseFloat(document.getElementById('discPct').value)||0;
  const res=await api('POST','/api/pay',{order,table:currentTable||'Walk-in',method:payMethod,discount:disc});
  if(res.ok){
    order=[]; clearOrder(); closeModal('payModal');
    receipts=await api('GET','/api/receipts');
    items=await api('GET','/api/items');
    renderMenu(); renderItems(); renderStock();
    toast('ชำระแล้ว '+res.receipt.id,'var(--green)');
  } else { toast(res.msg,'var(--red)'); }
}

// ─── HOLD ─────────────────────────────────────────────────────────────────────
async function holdOrder(){
  if(!order.length){toast('ไม่มีรายการ','var(--red)');return;}
  await api('POST','/api/hold',{order:[...order],table:currentTable||'Hold'});
  order=[]; renderOrder(); renderMenu();
  held=await api('GET','/api/held');
  updateHeldBadge(); toast('Hold แล้ว','var(--orange)');
}
function updateHeldBadge(){
  const b=document.getElementById('heldBadge');
  b.textContent=held.length; b.style.display=held.length?'inline':'none';
}
function renderHeld(){
  updateHeldBadge();
  const el=document.getElementById('heldList');
  if(!held.length){el.innerHTML='<div style="color:var(--muted);font-size:13px;padding:20px 0">No held orders</div>';return;}
  el.innerHTML=held.map((h,i)=>`<div class="held-row">
    <div class="hr-info"><div class="hr-table">${h.table}</div><div class="hr-meta">${h.items.length} items · ${h.time}</div></div>
    <button class="btn btn-accent btn-sm" onclick="recallHeld(${i})">Recall</button>
  </div>`).join('');
}
async function recallHeld(i){
  const res=await api('POST','/api/held/'+i+'/recall');
  if(res.ok){
    order=res.order.items||res.order; held=await api('GET','/api/held');
    renderOrder(); renderHeld(); showPage('pos',document.querySelector('.nav-item'));
    toast('Recalled order','var(--accent)');
  }
}

// ─── ITEMS ────────────────────────────────────────────────────────────────────
function renderItems(){
  document.getElementById('itemList').innerHTML=items.map(item=>{
    const cNames=(item.choices||[]).map(cid=>{const c=choices.find(x=>x.id===cid);return c?c.name:'?';}).join(', ');
    return `<div class="item-row">
      <div class="ir-emoji">${item.emoji}</div>
      <div class="ir-info">
        <div class="ir-name">${item.name}</div>
        <div class="ir-sub">${item.category} · Stock: ${item.stock}${cNames?' · Choices: '+cNames:''}</div>
      </div>
      <span class="ir-vat ${item.has_vat?'on':'off'}">${item.has_vat?'VAT':'no VAT'}</span>
      <div class="ir-price">฿${item.price}</div>
      <button class="btn btn-ghost btn-sm" onclick="editItem(${item.id})">Edit</button>
      <button class="btn btn-danger btn-sm" onclick="delItem(${item.id})">Delete</button>
    </div>`;
  }).join('');
}

function renderItemChoiceBindings(selectedChoiceIds){
  const el=document.getElementById('iChoicesList');
  el.innerHTML=choices.map(ch=>{
    const on=(selectedChoiceIds||[]).includes(ch.id);
    return `<div class="choice-opt-btn${on?' sel':''}" onclick="toggleItemChoice(this,${ch.id})"
      data-cid="${ch.id}">
      ${ch.name}
      <span style="font-size:10px;opacity:.6">${ch.type==='multiple'?'Multi':'Single'}</span>
    </div>`;
  }).join('');
}
function toggleItemChoice(btn, cid){
  btn.classList.toggle('sel');
}
function getSelectedItemChoices(){
  return [...document.querySelectorAll('#iChoicesList .choice-opt-btn.sel')].map(b=>parseInt(b.dataset.cid));
}

function openAddItem(){
  document.getElementById('iModalTitle').textContent='Add Menu Item';
  ['iName','iPrice','iStock'].forEach(id=>document.getElementById(id).value='');
  document.getElementById('iEmoji').value='🍽️';
  document.getElementById('iCat').value='Main';
  document.getElementById('iVat').checked=true;
  document.getElementById('iEditId').value='';
  renderItemChoiceBindings([]);
  document.getElementById('itemModal').classList.add('open');
}
function editItem(id){
  const item=items.find(i=>i.id===id);
  document.getElementById('iModalTitle').textContent='Edit Item';
  document.getElementById('iName').value=item.name;
  document.getElementById('iCat').value=item.category;
  document.getElementById('iPrice').value=item.price;
  document.getElementById('iStock').value=item.stock;
  document.getElementById('iEmoji').value=item.emoji;
  document.getElementById('iVat').checked=item.has_vat!==false;
  document.getElementById('iEditId').value=id;
  renderItemChoiceBindings(item.choices||[]);
  document.getElementById('itemModal').classList.add('open');
}
async function saveItem(){
  const n=document.getElementById('iName').value.trim();
  const p=document.getElementById('iPrice').value, s=document.getElementById('iStock').value;
  if(!n||!p||!s){toast('กรุณากรอกข้อมูลให้ครบ','var(--red)');return;}
  const body={
    name:n, category:document.getElementById('iCat').value,
    price:p, stock:s, emoji:document.getElementById('iEmoji').value||'🍽️',
    has_vat:document.getElementById('iVat').checked,
    choices:getSelectedItemChoices(),
  };
  const editId=document.getElementById('iEditId').value;
  const res=editId?await api('PUT','/api/items/'+editId,body):await api('POST','/api/items',body);
  if(res.ok){items=await api('GET','/api/items');renderItems();renderMenu();renderCats();closeModal('itemModal');toast('บันทึกแล้ว','var(--green)');}
  else toast(res.msg,'var(--red)');
}
async function delItem(id){
  if(!confirm('ลบเมนูนี้?'))return;
  await api('DELETE','/api/items/'+id);
  items=await api('GET','/api/items'); renderItems(); renderMenu(); renderCats();
  toast('ลบแล้ว','var(--red)');
}

// ─── CHOICES ──────────────────────────────────────────────────────────────────
let cType='single';

function renderChoices(){
  const el=document.getElementById('choiceList');
  if(!choices.length){el.innerHTML='<div style="color:var(--muted);font-size:13px;padding:20px 0">ยังไม่มี Choice Groups</div>';return;}
  el.innerHTML=choices.map(ch=>{
    const badge=ch.type==='multiple'
      ?`<span class="choice-type-badge type-multiple">Multiple · ${ch.min_select}–${ch.max_select}</span>`
      :`<span class="choice-type-badge type-single">Single</span>`;
    const opts=ch.options.map(o=>`<span class="choice-opt">${o.label}${o.price_add?`<span class="choice-opt-price"> +฿${o.price_add}</span>`:''}</span>`).join('');
    return `<div class="choice-card">
      <div class="choice-card-head">
        <div class="choice-card-name">${ch.name}</div>
        ${badge}
        <button class="btn btn-ghost btn-sm" onclick="editChoice(${ch.id})">Edit</button>
        <button class="btn btn-danger btn-sm" onclick="delChoice(${ch.id})">Delete</button>
      </div>
      <div class="choice-options">${opts||'<span style="color:var(--muted);font-size:11px">ยังไม่มีตัวเลือก</span>'}</div>
    </div>`;
  }).join('');
}

function setCType(t){
  cType=t;
  document.getElementById('cTypeSingle').style.borderColor=t==='single'?'var(--accent)':'var(--border)';
  document.getElementById('cTypeMultiple').style.borderColor=t==='multiple'?'var(--accent)':'var(--border)';
  document.getElementById('cMinMaxSection').style.display=t==='multiple'?'grid':'none';
}

function addChoiceOption(){
  const editor=document.getElementById('cOptionsEditor');
  const row=document.createElement('div');
  row.className='choice-opt-editor';
  row.innerHTML=`<input placeholder="ชื่อตัวเลือก" style="flex:2">
    <input type="number" placeholder="+ราคา (0=ฟรี)" style="flex:1;min-width:90px" value="0">
    <button class="opt-del-btn" onclick="this.parentNode.remove()">×</button>`;
  editor.appendChild(row);
}

function getChoiceOptions(){
  const rows=document.querySelectorAll('#cOptionsEditor .choice-opt-editor');
  return [...rows].map(r=>{
    const inputs=r.querySelectorAll('input');
    const label=(inputs[0].value||'').trim();
    const price_add=parseFloat(inputs[1].value)||0;
    return label?{label,price_add}:null;
  }).filter(Boolean);
}

function openAddChoice(){
  document.getElementById('cModalTitle').textContent='Add Choice Group';
  document.getElementById('cName').value='';
  document.getElementById('cMin').value=1;
  document.getElementById('cMax').value=3;
  document.getElementById('cEditId').value='';
  document.getElementById('cOptionsEditor').innerHTML='';
  cType='single'; setCType('single');
  // Add 3 empty options
  addChoiceOption(); addChoiceOption(); addChoiceOption();
  document.getElementById('choiceModal').classList.add('open');
}

function editChoice(id){
  const ch=choices.find(c=>c.id===id);
  document.getElementById('cModalTitle').textContent='Edit Choice Group';
  document.getElementById('cName').value=ch.name;
  document.getElementById('cMin').value=ch.min_select;
  document.getElementById('cMax').value=ch.max_select;
  document.getElementById('cEditId').value=id;
  document.getElementById('cOptionsEditor').innerHTML='';
  cType=ch.type; setCType(ch.type);
  ch.options.forEach(o=>{
    addChoiceOption();
    const rows=document.querySelectorAll('#cOptionsEditor .choice-opt-editor');
    const last=rows[rows.length-1];
    last.querySelectorAll('input')[0].value=o.label;
    last.querySelectorAll('input')[1].value=o.price_add||0;
  });
  document.getElementById('choiceModal').classList.add('open');
}

async function saveChoice(){
  const name=document.getElementById('cName').value.trim();
  if(!name){toast('กรุณาใส่ชื่อ Choice Group','var(--red)');return;}
  const opts=getChoiceOptions();
  const body={
    name, type:cType,
    min_select:parseInt(document.getElementById('cMin').value)||1,
    max_select:parseInt(document.getElementById('cMax').value)||1,
    options:opts,
  };
  if(cType==='single'){body.min_select=1;body.max_select=1;}
  const editId=document.getElementById('cEditId').value;
  const res=editId?await api('PUT','/api/choices/'+editId,body):await api('POST','/api/choices',body);
  if(res.ok){
    choices=await api('GET','/api/choices');
    renderChoices(); renderItems(); closeModal('choiceModal');
    toast('บันทึก Choice แล้ว','var(--green)');
  } else toast(res.msg,'var(--red)');
}

async function delChoice(id){
  if(!confirm('ลบ Choice Group นี้?'))return;
  await api('DELETE','/api/choices/'+id);
  choices=await api('GET','/api/choices'); items=await api('GET','/api/items');
  renderChoices(); renderItems();
  toast('ลบแล้ว','var(--red)');
}

// ─── STOCK ────────────────────────────────────────────────────────────────────
function renderStock(){
  document.getElementById('stockGrid').innerHTML=items.map(item=>{
    const pct=Math.min(100,Math.round(item.stock/30*100));
    const cls=pct<=10?'critical':pct<=25?'low':'';
    return `<div class="stock-card">
      <div class="sc-top"><span class="sc-emoji">${item.emoji}</span><div><div class="sc-name">${item.name}</div><div class="sc-cat">${item.category}</div></div></div>
      <div class="bar-wrap"><div class="bar-fill ${cls}" style="width:${pct}%"></div></div>
      <div class="sc-meta"><span>Stock: <b>${item.stock}</b></span><span>${pct}%</span></div>
      <button class="btn btn-ghost" style="width:100%;margin-top:8px;font-size:12px" onclick="openRestock(${item.id},'${item.name}',${item.stock})">+ Restock</button>
    </div>`;
  }).join('');
}
function openRestock(id,name,cur){
  document.getElementById('restockItemName').innerHTML=`<b>${name}</b><br><span style="color:var(--muted);font-size:12px">Current stock: ${cur}</span>`;
  document.getElementById('restockId').value=id; document.getElementById('restockQty').value=10;
  document.getElementById('restockModal').classList.add('open');
}
async function doRestock(){
  const id=document.getElementById('restockId').value;
  const qty=parseInt(document.getElementById('restockQty').value)||0;
  const res=await api('POST','/api/stock/'+id+'/restock',{qty});
  if(res.ok){items=await api('GET','/api/items');renderStock();renderMenu();closeModal('restockModal');toast('Restock +'+qty,'var(--green)');}
}

// ─── REPORTS ──────────────────────────────────────────────────────────────────
function renderReports(){
  const total=receipts.reduce((s,r)=>s+r.total,0);
  const avg=receipts.length?Math.round(total/receipts.length):0;
  const topItem=()=>{const freq={};receipts.forEach(r=>r.items.forEach(o=>{freq[o.name]=(freq[o.name]||0)+o.qty}));const k=Object.keys(freq);return k.length?k.sort((a,b)=>freq[b]-freq[a])[0]:'—'};
  document.getElementById('statsGrid').innerHTML=`
    <div class="stat"><div class="stat-label">Total Revenue</div><div class="stat-val">฿${total.toLocaleString()}</div></div>
    <div class="stat"><div class="stat-label">Transactions</div><div class="stat-val green">${receipts.length}</div></div>
    <div class="stat"><div class="stat-label">Avg Order</div><div class="stat-val blue">฿${avg}</div></div>
    <div class="stat"><div class="stat-label">Top Item</div><div class="stat-val" style="font-size:14px;color:var(--text)">${topItem()}</div></div>`;
  const methodIcon={cash:'💵',card:'💳',qr:'📱'};
  document.getElementById('receiptList').innerHTML=receipts.length
    ?receipts.map(r=>`<div class="receipt-row">
        <div class="rr-id">${r.id}</div>
        <div class="rr-table">${r.table}</div>
        <div class="rr-info">${r.items.length} items · ${r.cashier} · ${r.date}</div>
        <div class="rr-method">${methodIcon[r.method]||''} ${r.method}</div>
        <div class="rr-amt">฿${r.total.toLocaleString()}</div>
        <div class="rr-time">${r.time}</div>
      </div>`).join('')
    :'<div style="color:var(--muted);font-size:13px;text-align:center;padding:32px">ยังไม่มีรายการ</div>';
}

// ─── UTILS ────────────────────────────────────────────────────────────────────
function closeModal(id){document.getElementById(id).classList.remove('open');}
function toast(msg,bg){
  const t=document.getElementById('toast');t.textContent=msg;t.style.background=bg||'var(--green)';t.style.color='#fff';
  t.classList.add('show');setTimeout(()=>t.classList.remove('show'),2400);
}
document.querySelectorAll('.modal-bg').forEach(m=>m.addEventListener('click',e=>{if(e.target===m)m.classList.remove('open')}));
</script>
</body></html>"""

@app.route("/")
def index():
    return HTML

if __name__ == "__main__":
    print("=" * 50)
    print("  🍽️  โตเกียวป่ะ POS - Restaurant System")
    print("=" * 50)
    print("  Open your browser: http://localhost:5000")
    print()
    print("  Accounts:")
    print("    admin   / 1234   (Admin)")
    print("    cashier / 0000   (Cashier)")
    print("    manager / 9999   (Manager)")
    print()
    print("  Press Ctrl+C to stop")
    print("=" * 50)
    app.run(debug=False, host="0.0.0.0", port=5000)
