import base64
import io
import re

import qrcode
from flask import Flask, Response, abort, redirect, render_template_string, request, url_for

import db
from validate import COURSES, check_form, clean_name

app = Flask(__name__)

TYPES = db.TYPES
TICKET_RE = re.compile(r"^TXN-[0-9A-F]{6}$")
ADMIN_USER, ADMIN_PASS = "admin", "group11"

BASE = """<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{% if refresh %}<meta http-equiv="refresh" content="{{ refresh }}">{% endif %}
<title>Adamson Queue</title>
<style>
 body{margin:0;font-family:system-ui,Arial,sans-serif;background:#f4f6fa;color:#1a1a1a}
 header{background:#0b2e6f;color:#fff;padding:16px;text-align:center}
 header h1{margin:0;font-size:20px} header p{margin:4px 0 0;font-size:13px;opacity:.85}
 nav{text-align:center;padding:8px;font-size:14px} nav a{color:#0b2e6f;margin:0 8px}
 main{max-width:480px;margin:0 auto;padding:16px}
 .card{background:#fff;border:1px solid #dde2ec;border-radius:12px;padding:18px;margin-bottom:16px}
 label{display:block;font-weight:600;margin:12px 0 4px}
 input,select{width:100%;box-sizing:border-box;padding:12px;font-size:16px;border:2px solid #c5cbd8;border-radius:8px}
 .types{display:flex;gap:8px} .types label{flex:1;margin:0;border:2px solid #0b2e6f;border-radius:8px;
   padding:10px 4px;text-align:center;font-size:14px;color:#0b2e6f;cursor:pointer}
 .types input{display:none} .types input:checked+span{font-weight:700}
 .types label:has(input:checked){background:#0b2e6f;color:#fff}
 button{width:100%;padding:14px;margin-top:18px;font-size:18px;font-weight:700;color:#fff;
   background:#1e8e3e;border:0;border-radius:8px}
 .err{background:#fdecea;color:#c5221f;padding:10px;border-radius:8px;margin-bottom:8px}
 .center{text-align:center} .big{font-size:56px;font-weight:800;color:#0b2e6f;margin:6px 0}
 .muted{color:#666;font-size:14px} .qr{width:240px;height:240px}
 .badge{display:inline-block;padding:6px 12px;border-radius:999px;font-weight:700;color:#fff}
 .pending{background:#f29900}.waiting{background:#1a73e8}.serving{background:#1e8e3e}
 .done{background:#5f6368}.printing{background:#9334e6}.skipped{background:#c5221f}
 table{width:100%;border-collapse:collapse;font-size:13px} td,th{border-bottom:1px solid #eee;padding:6px;text-align:left}
</style></head><body>
<header><h1>ADAMSON UNIVERSITY</h1><p>Cashier / Registrar Queue</p></header>
<nav><a href="/">Register</a>|<a href="/queue">Queue Board</a></nav>
<main>{{ body|safe }}</main></body></html>"""


def page(body_tpl, refresh=None, **ctx):
    body = render_template_string(body_tpl, **ctx)
    return render_template_string(BASE, body=body, refresh=refresh)


get_ticket = db.get_ticket


def people_ahead(t):
    if t["status"] != "waiting":
        return None
    with db.conn() as c, c.cursor() as cur:
        cur.execute("""SELECT COUNT(*) AS n FROM transactions
                       WHERE status IN ('waiting','serving')
                       AND (queued_at < %s OR (queued_at = %s AND id < %s))""",
                    (t["queued_at"], t["queued_at"], t["id"]))
        return cur.fetchone()["n"]


def qr_data_uri(text):
    buf = io.BytesIO()
    qrcode.make(text, box_size=10, border=2).save(buf)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


FORM = """
<div class="card">
 <h2 style="margin-top:0">Get a queue ticket</h2>
 <p class="muted">Fill this in, check it, then scan the QR code at the kiosk in the cashier's office.</p>
 {% for e in errors %}<div class="err">{{ e }}</div>{% endfor %}
 <form method="post">
  <label>Student number</label>
  <input name="student_no" inputmode="numeric" maxlength="10" value="{{ f.student_no }}" placeholder="e.g. 202214388" required>
  <label>Name</label>
  <input name="name" maxlength="80" value="{{ f.name }}" placeholder="e.g. Jan Wayne Rey Godin" required>
  <label>Course</label>
  <select name="course"><option value="">Choose your course</option>{% for c in courses %}
   <option {% if c == f.course %}selected{% endif %}>{{ c }}</option>{% endfor %}</select>
  <label>Transaction type</label>
  <div class="types">{% for t in types %}
   <label><input type="radio" name="txn_type" value="{{ t }}" onchange="tog()" {% if t == f.txn_type %}checked{% endif %}><span>{{ t }}</span></label>
  {% endfor %}</div>
  <div id="pbox" style="display:{{ 'block' if f.txn_type == 'Others' else 'none' }}">
   <label>Others: what is this transaction for?</label>
   <input name="purpose" maxlength="100" value="{{ f.purpose }}" placeholder="e.g. ID replacement">
  </div>
  <label>Amount you are paying (PHP)</label>
  <input name="amount" inputmode="decimal" value="{{ f.amount }}" placeholder="e.g. 2000" required>
  <input type="hidden" name="action" value="review">
  <button type="submit">OK</button>
 </form>
</div>
<script>
function tog(){var o=document.querySelector('input[name=txn_type][value=Others]');
 document.getElementById('pbox').style.display=(o&&o.checked)?'block':'none';}
</script>"""

REVIEW = """
<div class="card">
 <h2 style="margin-top:0">Please check your details</h2>
 <table>
  <tr><td class="muted">Student no.</td><td><b>{{ f.student_no }}</b></td></tr>
  <tr><td class="muted">Name</td><td><b>{{ f.name }}</b></td></tr>
  <tr><td class="muted">Course</td><td><b>{{ f.course }}</b></td></tr>
  <tr><td class="muted">Transaction</td><td><b>{{ f.txn_type }}</b></td></tr>
  {% if f.purpose %}<tr><td class="muted">Purpose</td><td><b>{{ f.purpose }}</b></td></tr>{% endif %}
  {% if f.txn_type == 'Tuition' %}
  <tr><td class="muted">Current tuition balance</td><td><b>{{ peso(st.tuition_balance) }}</b></td></tr>
  <tr><td class="muted">Balance after payment</td><td><b>{{ peso(st.tuition_balance - amount) }}</b></td></tr>
  {% endif %}
 </table>
 <p class="center" style="font-size:24px;font-weight:800;color:#1e8e3e;margin-bottom:0">Paying: {{ peso(amount) }}</p>
 <p class="center muted" style="margin-top:4px"><i>{{ words(amount) }}</i></p>
 {% if f.txn_type == 'Tuition' and st.tuition_balance - amount < 0 %}<p class="err">Overpayment: the extra will be deducted from your next tuition payment.</p>{% endif %}
 <p class="muted center">Payment is made at the cashier when your number is called.</p>
 <form method="post">
  {% for k, v in f.items() %}<input type="hidden" name="{{ k }}" value="{{ v }}">{% endfor %}
  <div style="display:flex;gap:8px">
   <button name="action" value="edit" style="background:#fff;color:#444;border:2px solid #999">Edit</button>
   <button name="action" value="confirm">Confirm</button>
  </div>
 </form>
</div>"""


def read_form():
    f = {k: request.form.get(k, "").strip() for k in ("student_no", "name", "course", "txn_type", "purpose", "amount")}
    f["name"] = clean_name(f["name"])
    f["purpose"] = " ".join(f["purpose"].split()) if f["txn_type"] == "Others" else ""
    return f


@app.route("/", methods=["GET", "POST"])
def register():
    ctx = dict(types=TYPES, courses=COURSES, peso=db.peso, words=db.peso_words)
    if request.method == "GET":
        f = {"student_no": "", "name": "", "course": "", "txn_type": "", "purpose": "", "amount": ""}
        return page(FORM, f=f, errors=[], **ctx)

    f = read_form()
    action = request.form.get("action", "review")
    if action == "edit":
        return page(FORM, f=f, errors=[], **ctx)
    errors, amount, info = check_form(f["student_no"], f["name"], f["course"], f["txn_type"], f["amount"], f["purpose"])
    if errors:
        return page(FORM, f=f, errors=errors, **ctx)
    st = info["student"]
    f["name"], f["course"] = st["name"], st["course"]
    f["amount"] = str(amount)
    if action == "confirm":
        tid = db.create_ticket(f["student_no"], f["name"], f["txn_type"], amount, "web", f["purpose"] or None, f["course"])
        return redirect(url_for("ticket", tid=tid))
    return page(REVIEW, f=f, st=st, amount=amount, **ctx)


TICKET = """
<div class="card center">
 <span class="badge {{ t.status }}">{{ t.status|upper }}</span>
 {% if t.status == 'pending' %}
  <h2>Scan this at the kiosk</h2>
  <img class="qr" src="{{ qr }}" alt="QR code">
  <p><b>{{ t.ticket_id }}</b></p>
  <p class="muted">Screenshot this page. Show the QR to the scanner in the cashier's office
   to get your queue number.</p>
 {% elif t.status == 'printing' %}
  <p class="muted">Your queue number</p><div class="big">{{ t.queue_no }}</div>
  <p>Printing your slip... you will join the queue in a few seconds.</p>
 {% elif t.status == 'waiting' %}
  <p class="muted">Your queue number</p><div class="big">{{ t.queue_no }}</div>
  <p>{{ ahead }} {{ 'person' if ahead == 1 else 'people' }} ahead of you</p>
 {% elif t.status == 'serving' %}
  <div class="big">{{ t.queue_no }}</div><h2>It's your turn! Please proceed to the cashier.</h2>
 {% else %}
  <div class="big">{{ t.queue_no or '-' }}</div>
  <h2>{{ 'Transaction complete (PAID - mock)' if t.status == 'done' else 'Skipped' }}</h2>
 {% endif %}
 <hr>
 <p class="muted">{{ t.name }} · {{ t.student_no }} · {{ t.course }}<br>{{ t.txn_type }}{% if t.purpose %} ({{ t.purpose }}){% endif %} · <b>{{ peso(t.amount) }}</b><br><i>{{ words(t.amount) }}</i></p>
 {% if t.status == 'done' and t.balance_after is not none %}
  <p><b>Remaining tuition balance: {{ peso(t.balance_after) }}</b></p>
  {% if t.balance_after < 0 %}<p class="muted">Overpaid by {{ peso(-t.balance_after) }} - this extra will be deducted from your next tuition payment.</p>{% endif %}
 {% endif %}
 <p class="muted">This page updates automatically.</p>
</div>"""


@app.route("/ticket/<tid>")
def ticket(tid):
    tid = tid.upper()
    if not TICKET_RE.match(tid):
        abort(404)
    t = get_ticket(tid)
    if not t:
        abort(404)
    return page(TICKET, refresh=10, t=t, qr=qr_data_uri(tid), ahead=people_ahead(t), peso=db.peso, words=db.peso_words)


BOARD = """
<div class="card center">
 <p class="muted">NOW SERVING</p>
 <div class="big">{{ serving.queue_no if serving else '---' }}</div>
 {% if serving %}<p>{{ serving.txn_type }}</p>{% endif %}
</div>
<div class="card"><b>Waiting ({{ waiting|length }})</b>
 <table>{% for w in waiting %}<tr><td><b>{{ w.queue_no }}</b></td><td>{{ w.txn_type }}</td></tr>
 {% else %}<tr><td class="muted">No one waiting</td></tr>{% endfor %}</table>
</div>"""


@app.route("/queue")
def board():
    serving, waiting = db.get_queue()
    return page(BOARD, refresh=5, serving=serving, waiting=waiting)


ADMIN = """
<div class="card"><b>Student records (tuition balance)</b>
 <table><tr><th>Student no.</th><th>Name</th><th>Course</th><th>Tuition balance</th></tr>
 {% for s in students %}<tr><td>{{ s.student_no }}</td><td>{{ s.name }}</td><td>{{ s.course }}</td><td>{{ peso(s.tuition_balance) }}</td></tr>{% endfor %}</table>
</div>
<div class="card"><b>Transactions (latest 50)</b>
 <table><tr><th>Queue</th><th>Ticket</th><th>Name</th><th>Course</th><th>Type</th><th>Paid amt</th><th>Bal. after</th><th>Src</th><th>Status</th><th>Created</th></tr>
 {% for t in txns %}<tr><td>{{ t.queue_no or '-' }}</td><td>{{ t.ticket_id }}</td><td>{{ t.name }}</td><td>{{ t.course or '-' }}</td>
  <td>{{ t.txn_type }}{% if t.purpose %}: {{ t.purpose }}{% endif %}</td><td>{{ peso(t.amount) }}</td>
  <td>{{ peso(t.balance_after) if t.balance_after is not none else '-' }}</td><td>{{ t.source }}</td>
  <td>{{ t.status }}{% if t.paid %} (paid){% endif %}</td><td>{{ t.created_at.strftime('%m/%d %H:%M') }}</td></tr>{% endfor %}</table>
</div>
<div class="card"><b>Activity log</b>
 <table>{% for l in logs %}<tr><td>{{ l.ts.strftime('%m/%d %H:%M:%S') }}</td><td>{{ l.ticket_id }}</td><td>{{ l.action }}</td></tr>{% endfor %}</table>
</div>"""


def authorized():
    a = request.authorization
    return a and a.username == ADMIN_USER and a.password == ADMIN_PASS


@app.route("/admin")
def admin():
    if not authorized():
        return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="Queue Admin"'})
    with db.conn() as c, c.cursor() as cur:
        cur.execute("SELECT * FROM transactions ORDER BY id DESC LIMIT 50")
        txns = cur.fetchall()
    return page(ADMIN, refresh=10, txns=txns, logs=db.get_logs(50), students=db.list_students(), peso=db.peso)


@app.errorhandler(404)
def not_found(_):
    return page('<div class="card center"><h2>Ticket not found</h2><a href="/">Register again</a></div>'), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
