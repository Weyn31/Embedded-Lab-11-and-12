import uuid
from decimal import Decimal
import pymysql

TYPES = ["Tuition", "Miscellaneous", "Others"]
PREFIX = {"Tuition": "T", "Miscellaneous": "M", "Others": "O"}


def peso(x):
    return f"PHP {Decimal(x or 0):,.2f}"


def conn():
    return pymysql.connect(host="localhost", user="queue", password="queue123",
                           database="queue_db", autocommit=True,
                           cursorclass=pymysql.cursors.DictCursor)


def log(c, ticket_id, action):
    c.execute("INSERT INTO logs (ticket_id, action) VALUES (%s,%s)", (ticket_id, action[:100]))


def get_student(student_no):
    with conn() as db, db.cursor() as c:
        c.execute("SELECT * FROM students WHERE student_no=%s", (student_no,))
        return c.fetchone()


def list_students():
    with conn() as db, db.cursor() as c:
        c.execute("SELECT * FROM students ORDER BY name")
        return c.fetchall()


def get_ticket(ticket_id):
    with conn() as db, db.cursor() as c:
        c.execute("SELECT * FROM transactions WHERE ticket_id=%s", (ticket_id,))
        return c.fetchone()


def active_ticket(student_no, txn_type):
    with conn() as db, db.cursor() as c:
        c.execute("""SELECT * FROM transactions WHERE student_no=%s AND txn_type=%s
                     AND status IN ('pending','printing','waiting','serving') ORDER BY id DESC LIMIT 1""",
                  (student_no, txn_type))
        return c.fetchone()


def create_ticket(student_no, name, txn_type, amount, source, purpose=None, course=None):
    tid = "TXN-" + uuid.uuid4().hex[:6].upper()
    with conn() as db, db.cursor() as c:
        c.execute("""INSERT INTO transactions
            (ticket_id, student_no, name, course, txn_type, amount, purpose, source)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (tid, student_no, name, course, txn_type, amount, purpose, source))
        log(c, tid, f"created via {source}: {txn_type} {peso(amount)}")
    return tid


def enqueue(ticket_id):
    return _assign(ticket_id, "waiting")


def reserve(ticket_id):
    return _assign(ticket_id, "printing")


def _assign(ticket_id, new_status):
    with conn() as db, db.cursor() as c:
        c.execute("SELECT * FROM transactions WHERE ticket_id=%s", (ticket_id,))
        t = c.fetchone()
        if not t:
            return None, "Ticket not found"
        if t["status"] != "pending":
            return None, f"Ticket already {t['status']}"
        p = PREFIX[t["txn_type"]]
        c.execute("""SELECT COUNT(*) AS n FROM transactions
                     WHERE queue_no LIKE %s AND DATE(queued_at)=CURDATE()""", (p + "-%",))
        qn = f"{p}-{c.fetchone()['n'] + 1:03d}"
        c.execute("""UPDATE transactions SET queue_no=%s, status=%s, queued_at=NOW()
                     WHERE ticket_id=%s""", (qn, new_status, ticket_id))
        log(c, ticket_id, f"queued {qn}" if new_status == "waiting" else f"number {qn} reserved, printing slip")
    return qn, "OK"


def mark_printed(ticket_id, printed=True):
    with conn() as db, db.cursor() as c:
        c.execute("""UPDATE transactions SET status='waiting', queued_at=NOW()
                     WHERE ticket_id=%s AND status='printing'""", (ticket_id,))
        log(c, ticket_id, "slip printed, added to queue" if printed else "PRINT FAILED, added to queue")


def recover_printing():
    with conn() as db, db.cursor() as c:
        c.execute("UPDATE transactions SET status='waiting' WHERE status='printing'")


def call_next():
    with conn() as db, db.cursor() as c:
        c.execute("SELECT * FROM transactions WHERE status='serving' LIMIT 1")
        cur = c.fetchone()
        if cur:
            balance_after = None
            if cur["txn_type"] == "Tuition":
                c.execute("UPDATE students SET tuition_balance = tuition_balance - %s WHERE student_no=%s",
                          (cur["amount"], cur["student_no"]))
                c.execute("SELECT tuition_balance FROM students WHERE student_no=%s", (cur["student_no"],))
                row = c.fetchone()
                balance_after = row["tuition_balance"] if row else None
            c.execute("""UPDATE transactions SET status='done', paid=1, done_at=NOW(), balance_after=%s
                         WHERE id=%s""", (balance_after, cur["id"]))
            msg = f"paid (mock) {peso(cur['amount'])}"
            if balance_after is not None:
                msg += f", tuition balance now {peso(balance_after)}"
            log(c, cur["ticket_id"], msg)
            cur["balance_after"] = balance_after
        c.execute("SELECT * FROM transactions WHERE status='waiting' ORDER BY queued_at, id LIMIT 1")
        nxt = c.fetchone()
        if nxt:
            c.execute("UPDATE transactions SET status='serving', called_at=NOW() WHERE id=%s", (nxt["id"],))
            log(c, nxt["ticket_id"], f"called {nxt['queue_no']}")
    return cur, nxt


def get_queue():
    with conn() as db, db.cursor() as c:
        c.execute("SELECT * FROM transactions WHERE status='serving' LIMIT 1")
        serving = c.fetchone()
        c.execute("SELECT * FROM transactions WHERE status='waiting' ORDER BY queued_at, id")
        waiting = c.fetchall()
    return serving, waiting


def get_logs(limit=50):
    with conn() as db, db.cursor() as c:
        c.execute("SELECT * FROM logs ORDER BY ts DESC, id DESC LIMIT %s", (limit,))
        return c.fetchall()


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
         "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen",
         "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _words(n):
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return _ONES[n // 100] + " Hundred" + (" " + _words(n % 100) if n % 100 else "")
    for size, name in ((1_000_000_000, "Billion"), (1_000_000, "Million"), (1000, "Thousand")):
        if n >= size:
            return _words(n // size) + " " + name + (" " + _words(n % size) if n % size else "")


def peso_words(x):
    x = Decimal(x or 0).quantize(Decimal("0.01"))
    whole, cents = int(abs(x)), int((abs(x) - int(abs(x))) * 100)
    text = (_words(whole) if whole else "Zero") + (" Peso" if whole == 1 else " Pesos")
    if cents:
        text += f" and {cents:02d}/100"
    return ("Negative " if x < 0 else "") + text


def balance_note(balance):
    if balance is None:
        return ""
    b = Decimal(balance)
    if b < 0:
        return (f"Remaining tuition balance: {peso(b)}\n"
                f"NOTE: Overpaid by {peso(-b)}. This extra will be deducted from "
                f"your next tuition payment.")
    return f"Remaining tuition balance: {peso(b)}"
