import re
import sys
import threading
import queue as pyqueue

from PyQt6.QtCore import Qt, QTimer, QObject, pyqtSignal, QRegularExpression, QEvent
from PyQt6.QtGui import QRegularExpressionValidator
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QLineEdit, QPushButton, QComboBox,
    QVBoxLayout, QHBoxLayout, QButtonGroup, QListWidget, QFrame, QStackedWidget, QScrollArea,
)

import db
import printer
from validate import COURSES, check_form, clean_name

try:
    import hardware as hw
except Exception as e:
    print("GPIO not available:", e)
    hw = None

TICKET_RE = re.compile(r"^TXN-[0-9A-F]{6}$")
SCAN_TAIL = re.compile(r"TXN-[0-9A-F]{6}$")
TYPES = db.TYPES
BLUE = "#0b2e6f"

STYLE = f"""
QWidget {{ font-family: 'DejaVu Sans'; font-size: 14px; color: #1a1a1a; background: #f4f6fa; }}
QLabel#title {{ font-size: 17px; font-weight: bold; color: white; background: {BLUE}; padding: 6px; }}
QLabel#section {{ font-size: 15px; font-weight: bold; color: {BLUE}; }}
QLineEdit, QComboBox {{ padding: 6px; border: 2px solid #c5cbd8; border-radius: 6px; background: white; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {BLUE}; }}
QLineEdit#scan {{ border: 2px dashed {BLUE}; }}
QPushButton {{ padding: 7px; border-radius: 6px; border: 2px solid {BLUE}; background: white; color: {BLUE}; font-weight: bold; }}
QPushButton:checked {{ background: {BLUE}; color: white; }}
QPushButton#go {{ background: #1e8e3e; border-color: #1e8e3e; color: white; font-size: 16px; }}
QPushButton#back {{ color: #444; border-color: #999; font-size: 16px; }}
QPushButton#next {{ background: {BLUE}; color: white; font-size: 15px; }}
QFrame#card {{ background: white; border: 1px solid #dde2ec; border-radius: 10px; }}
QLabel#serving {{ font-size: 64px; font-weight: bold; color: {BLUE}; background: white; }}
QLabel#info {{ font-size: 14px; background: white; }}
QLabel#review {{ font-size: 15px; background: white; }}
QLabel#amount {{ font-size: 16px; font-weight: bold; color: #1e8e3e; background: white; }}
QListWidget {{ font-size: 15px; background: white; border: none; }}
QFrame#overlay {{ background: rgba(0,0,0,150); }}
QFrame#receiptCard {{ background: #fffdf3; border: 3px solid #c9a400; border-radius: 12px; }}
QLabel#receiptText {{ background: transparent; font-size: 16px; }}
"""


class Bridge(QObject):
    next_pressed = pyqtSignal()
    print_done = pyqtSignal(bool, str, str)


class PrintWorker(threading.Thread):

    def __init__(self, bridge):
        super().__init__(daemon=True)
        self.jobs = pyqueue.Queue()
        self.bridge = bridge

    def add(self, t):
        label = t["txn_type"] if t["txn_type"] != "Others" else f"Others: {t.get('purpose') or ''}"[:28]
        self.jobs.put((t["queue_no"], label, t["name"], t["ticket_id"], t["amount"]))

    def run(self):
        while True:
            queue_no, txn_type, name, ticket_id, amount = self.jobs.get()
            try:
                ok = printer.print_slip(queue_no, txn_type, name, ticket_id, amount)
            except Exception as e:
                print("Printer exception:", e)
                ok = False
            self.bridge.print_done.emit(ok, queue_no, ticket_id)


class Kiosk(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Adamson Queue Kiosk")
        self.setStyleSheet(STYLE)
        self.pending_form = None
        self.busy = False

        self.bridge = Bridge()
        self.bridge.next_pressed.connect(self.call_next)
        self.bridge.print_done.connect(self.on_print_done)
        self.printer = PrintWorker(self.bridge)
        self.printer.start()

        if hw:
            hw.next_btn.when_pressed = lambda: self.bridge.next_pressed.emit()

        try:
            db.recover_printing()
        except Exception as e:
            print("DB not ready:", e)
        self.receipt_timer = QTimer(self)
        self.receipt_timer.setSingleShot(True)
        self.build_ui()
        self.build_receipt_overlay()

        self._scanbuf = ""
        QApplication.instance().installEventFilter(self)

        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)

    def build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        title = QLabel("ADAMSON UNIVERSITY · Cashier / Registrar Queue")
        title.setObjectName("title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(title)

        body = QHBoxLayout()
        body.setContentsMargins(8, 8, 8, 8)
        body.setSpacing(8)
        root.addLayout(body, 1)

        self.left = QStackedWidget()
        self.left.addWidget(self.build_form_page())
        self.left.addWidget(self.build_review_page())
        body.addWidget(self.left, 11)
        body.addWidget(self.build_right(), 9)

    def card(self):
        c = QFrame()
        c.setObjectName("card")
        v = QVBoxLayout(c)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(5)
        return c, v

    def build_form_page(self):
        c, v = self.card()
        s1 = QLabel("Have a QR from the website? Scan it:")
        s1.setObjectName("section")
        v.addWidget(s1)
        self.scan_input = QLineEdit()
        self.scan_input.setObjectName("scan")
        self.scan_input.setPlaceholderText("Point your QR at the scanner...")
        self.scan_input.returnPressed.connect(lambda: self.handle_scan(self.scan_input.text()))
        v.addWidget(self.scan_input)

        s2 = QLabel("Or fill in the form:")
        s2.setObjectName("section")
        v.addWidget(s2)
        self.student_no = QLineEdit()
        self.student_no.setPlaceholderText("Student number (e.g. 202214388)")
        self.student_no.setMaxLength(10)
        self.student_no.setValidator(QRegularExpressionValidator(QRegularExpression(r"^[0-9]{0,10}$|^TXN-.*$")))
        self.name = QLineEdit()
        self.name.setPlaceholderText("Full name")
        self.name.setMaxLength(80)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("Amount you are paying (PHP)")
        self.amount.setValidator(QRegularExpressionValidator(QRegularExpression(r"^[0-9]{0,7}(\.[0-9]{0,2})?$")))
        for w in (self.student_no, self.name):
            w.returnPressed.connect(lambda w=w: self.maybe_scan_in_field(w))
        v.addWidget(self.student_no)
        v.addWidget(self.name)

        row = QHBoxLayout()
        self.type_group = QButtonGroup(self)
        for i, t in enumerate(TYPES):
            b = QPushButton(t)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.type_group.addButton(b, i)
            row.addWidget(b)
        self.type_group.idClicked.connect(lambda i: self.on_type(i))
        v.addLayout(row)
        self.purpose = QLineEdit()
        self.purpose.setPlaceholderText("Others: what is this transaction for?")
        self.purpose.setMaxLength(100)
        self.purpose.setVisible(False)
        v.addWidget(self.purpose)
        self.course = QComboBox()
        self.course.addItem("Course...")
        self.course.addItems(COURSES)
        row2 = QHBoxLayout()
        row2.addWidget(self.course, 1)
        row2.addWidget(self.amount, 1)
        v.addLayout(row2)

        review = QPushButton("OK  >")
        review.setObjectName("go")
        review.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        review.clicked.connect(lambda: self.go_review())
        v.addWidget(review)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.status, 1)
        return c

    def build_review_page(self):
        c, v = self.card()
        s = QLabel("Please check your details")
        s.setObjectName("section")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(s)
        self.review_text = QLabel("")
        self.review_text.setObjectName("review")
        self.review_text.setWordWrap(True)
        v.addWidget(self.review_text, 1)
        self.review_amount = QLabel("")
        self.review_amount.setObjectName("amount")
        self.review_amount.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.review_amount)
        row = QHBoxLayout()
        back = QPushButton("<  EDIT")
        back.setObjectName("back")
        back.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        back.clicked.connect(lambda: self.back_to_form())
        self.confirm_btn = QPushButton("CONFIRM")
        self.confirm_btn.setObjectName("go")
        self.confirm_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.confirm_btn.clicked.connect(lambda: self.confirm())
        row.addWidget(back)
        row.addWidget(self.confirm_btn)
        v.addLayout(row)
        return c

    def build_right(self):
        c, v = self.card()
        s = QLabel("NOW SERVING")
        s.setObjectName("section")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(s)
        self.serving = QLabel("---")
        self.serving.setObjectName("serving")
        self.serving.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.serving)
        self.serving_info = QLabel("")
        self.serving_info.setObjectName("info")
        self.serving_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.serving_info.setWordWrap(True)
        v.addWidget(self.serving_info)

        w = QLabel("Waiting")
        w.setObjectName("section")
        v.addWidget(w)
        self.waiting = QListWidget()
        self.waiting.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        v.addWidget(self.waiting, 1)


        nxt = QPushButton("Call Next (cashier)")
        nxt.setObjectName("next")
        nxt.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        nxt.clicked.connect(lambda: self.call_next())
        v.addWidget(nxt)
        return c

    def say(self, text, kind="info"):
        color = {"ok": "#1e8e3e", "error": "#c5221f", "info": BLUE}[kind]
        self.status.setStyleSheet(f"color: {color}; font-size: 15px; font-weight: bold;")
        self.status.setText(text)

    def signal(self, name):
        if hw:
            try:
                getattr(hw, name)()
            except Exception as e:
                print("GPIO error:", e)

    def focus_scan(self):
        self.scan_input.clear()
        self.scan_input.setFocus()

    def fail(self, msg):
        self.signal("error")
        self.say(msg, "error")

    def handle_scan(self, text):
        code = text.strip().upper()
        self.focus_scan()
        if not code:
            return
        if self.left.currentIndex() != 0:
            self.back_to_form()
        if not TICKET_RE.match(code):
            return self.fail(f"Invalid QR ({code[:20]}). Register on the website first.")
        try:
            t = db.get_ticket(code)
            if not t:
                return self.fail("Ticket not found. Please register again on the website.")
            queue_no, msg = db.reserve(code)
        except Exception as e:
            return self.fail(f"Database error: {e}")
        if not queue_no:
            extra = f" (number {t['queue_no']})" if t.get("queue_no") else ""
            return self.fail(f"{msg}{extra}.")
        t = db.get_ticket(code)
        self.signal("ok")
        self.say(f"Welcome, {t['name']}!\nYour number: {queue_no}\n"
                 f"Printing your slip, please wait...", "ok")
        self.printer.add(t)
        self.refresh()

    def maybe_scan_in_field(self, field):
        text = field.text().strip().upper()
        if TICKET_RE.match(text):
            field.clear()
            self.handle_scan(text)

    def on_type(self, i):
        is_others = TYPES[i] == "Others"
        self.purpose.setVisible(is_others)
        if is_others:
            self.purpose.setFocus()

    def go_review(self):
        sno = self.student_no.text().strip()
        name = clean_name(self.name.text())
        course = self.course.currentText()
        t_id = self.type_group.checkedId()
        txn_type = TYPES[t_id] if t_id >= 0 else ""
        purpose = " ".join(self.purpose.text().split()) if txn_type == "Others" else ""
        try:
            errors, amount, info = check_form(sno, name, course, txn_type, self.amount.text(), purpose)
        except Exception as e:
            return self.fail(f"Database error: {e}")
        if errors:
            return self.fail("\n".join(errors))

        st = info["student"]
        name, course = st["name"], st["course"]
        self.pending_form = (sno, name, course, txn_type, amount, purpose or None)
        lines = [f"Student no.:  {sno}", f"Name:  {name}", f"Course:  {course}", f"Transaction:  {txn_type}"]
        if purpose:
            lines.append(f"Purpose:  {purpose}")
        if txn_type == "Tuition":
            bal = st["tuition_balance"]
            lines.append(f"Current tuition balance:  {db.peso(bal)}")
            lines.append(f"Balance after payment:  {db.peso(bal - amount)}")
            if bal - amount < 0:
                lines.append("(Overpayment will be deducted from your next tuition payment.)")
        self.review_text.setText("\n".join(lines))
        self.review_amount.setText(f"Paying: {db.peso(amount)}\n{db.peso_words(amount)}")
        self.review_amount.setWordWrap(True)
        self.confirm_btn.setEnabled(True)
        self.left.setCurrentIndex(1)

    def back_to_form(self):
        self.pending_form = None
        self.left.setCurrentIndex(0)
        self.say("")
        self.focus_scan()

    def confirm(self):
        if not self.pending_form or self.busy:
            return
        self.busy = True
        self.confirm_btn.setEnabled(False)
        sno, name, course, txn_type, amount, purpose = self.pending_form
        try:
            tid = db.create_ticket(sno, name, txn_type, amount, "kiosk", purpose, course)
            queue_no, msg = db.enqueue(tid)
            t = db.get_ticket(tid)
        except Exception as e:
            self.busy = False
            self.left.setCurrentIndex(0)
            return self.fail(f"Database error: {e}")
        self.busy = False
        self.clear_form()
        self.left.setCurrentIndex(0)
        self.signal("ok")
        self.say(f"Thank you, {name}!\nYour number: {queue_no}\n"
                 f"You are now in the queue.", "ok")
        self.refresh()

    def clear_form(self):
        self.pending_form = None
        self.student_no.clear()
        self.name.clear()
        self.amount.clear()
        self.course.setCurrentIndex(0)
        self.purpose.clear()
        self.purpose.setVisible(False)
        self.type_group.setExclusive(False)
        for b in self.type_group.buttons():
            b.setChecked(False)
        self.type_group.setExclusive(True)
        self.focus_scan()

    def call_next(self):
        try:
            finished, nxt = db.call_next()
        except Exception as e:
            return self.fail(f"Database error: {e}")
        if finished:
            self.show_receipt(finished)
        self.signal("call" if nxt else "empty")
        self.refresh()

    def build_receipt_overlay(self):
        self.overlay = QFrame(self)
        self.overlay.setObjectName("overlay")
        self.overlay.setVisible(False)
        ov = QVBoxLayout(self.overlay)
        ov.setContentsMargins(40, 18, 40, 18)
        card = QFrame()
        card.setObjectName("receiptCard")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(18, 12, 18, 12)
        self.receipt_text = QLabel("")
        self.receipt_text.setObjectName("receiptText")
        self.receipt_text.setWordWrap(True)
        self.receipt_text.setTextFormat(Qt.TextFormat.RichText)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.receipt_text)
        cv.addWidget(scroll, 1)
        close = QPushButton("CLOSE")
        close.setObjectName("next")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(lambda: self.hide_receipt())
        cv.addWidget(close)
        ov.addWidget(card)
        self.receipt_timer.timeout.connect(lambda: self.hide_receipt())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "overlay"):
            self.overlay.setGeometry(self.rect())

    def hide_receipt(self):
        self.overlay.setVisible(False)
        self.focus_scan()

    def show_receipt(self, t):
        amt = t["amount"]
        rows = [
            ("Queue no.", f"{t['queue_no']}  ({t['ticket_id']})"),
            ("Student no.", t["student_no"]),
            ("Name", t["name"]),
            ("Course", t.get("course") or "-"),
            ("Payment for", t["txn_type"] + (f" - {t['purpose']}" if t.get("purpose") else "")),
            ("Amount paid", f"<b>{db.peso(amt)}</b>"),
            ("In words", f"<i>{db.peso_words(amt)}</i>"),
        ]
        bal = t.get("balance_after")
        if t["txn_type"] == "Tuition" and bal is not None:
            rows.append(("Previous balance", db.peso(bal + amt)))
            color = "#c5221f" if bal < 0 else "#1e8e3e"
            rows.append(("Remaining balance", f"<b style='color:{color}'>{db.peso(bal)}</b>"))
        html = ("<div style='text-align:center'><b style='font-size:20px;color:#0b2e6f'>"
                "ADAMSON UNIVERSITY</b><br>OFFICIAL RECEIPT (MOCK) - PAID</div><br>"
                "<table cellspacing='4' style='font-size:16px'>")
        for k, v in rows:
            html += f"<tr><td style='color:#555;padding-right:14px'>{k}</td><td>{v}</td></tr>"
        html += "</table>"
        if t["txn_type"] == "Tuition" and bal is not None and bal < 0:
            html += (f"<p style='color:#c5221f'><b>Overpaid by {db.peso(-bal)}.</b> This extra will be "
                     f"deducted from your next tuition payment.</p>")
        self.receipt_text.setText(html)
        self.overlay.setGeometry(self.rect())
        self.overlay.raise_()
        self.overlay.setVisible(True)
        self.receipt_timer.start(12000)

    def on_print_done(self, ok, queue_no, ticket_id):
        try:
            db.mark_printed(ticket_id, ok)
        except Exception as e:
            return self.fail(f"Database error: {e}")
        if ok:
            self.say(f"Slip printed. {queue_no} is now in the queue.\nPlease wait for your number.", "ok")
        else:
            self.fail(f"Printer problem - {queue_no} is still in the queue.\nPlease remember your number.")
        self.refresh()

    def refresh(self):
        try:
            serving, waiting = db.get_queue()
        except Exception as e:
            self.serving_info.setText(f"Database error: {e}")
            return
        if serving:
            self.serving.setText(serving["queue_no"])
            self.serving_info.setText(f"{serving['txn_type']} · {serving['name']}")
        else:
            self.serving.setText("---")
            self.serving_info.setText("Press NEXT to call" if waiting else "No one in queue")
        self.waiting.clear()
        for t in waiting:
            self.waiting.addItem(f"{t['queue_no']}   {t['txn_type']}")

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.KeyPress and obj is QApplication.focusWidget():
            if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                m = SCAN_TAIL.search(self._scanbuf.upper())
                self._scanbuf = ""
                if m:
                    code = m.group(0)
                    for w in (self.student_no, self.name, self.amount, self.purpose, self.scan_input):
                        if code in w.text().upper():
                            w.setText(w.text().upper().replace(code, "") if w is not self.name
                                      else w.text()[: w.text().upper().rfind(code)])
                    self.handle_scan(code)
                    return True
            elif ev.text():
                self._scanbuf = (self._scanbuf + ev.text())[-30:]
        return False

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_F11:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()
        elif e.key() == Qt.Key.Key_Escape:
            self.showNormal()
        else:
            super().keyPressEvent(e)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = Kiosk()
    w.showFullScreen()
    w.focus_scan()
    sys.exit(app.exec())
