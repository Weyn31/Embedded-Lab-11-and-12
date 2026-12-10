from decimal import Decimal, InvalidOperation
import db

COURSES = ["BSCpE", "BSCS", "BSIT", "BSECE", "BSEE", "BSCE", "BSME", "BSIE",
           "BSChE", "BSArch", "BSA", "BSBA", "BSN", "BSPsych", "Others"]


def norm(name):
    return " ".join(name.split()).lower()


def clean_name(name):
    return " ".join(name.split())


def _valid_name(n):
    return (2 <= len(n) <= 80 and n[0].isalpha()
            and all(ch.isalpha() or ch in " .'-" for ch in n))


def check_form(student_no, name, course, txn_type, amount_text, purpose=""):
    errors, amount, info = [], None, {"student": None}
    sno = student_no.strip()
    n = clean_name(name)
    purpose = " ".join((purpose or "").split())

    if not sno:
        errors.append("Student number is required.")
    elif not sno.isdigit() or not (9 <= len(sno) <= 10):
        errors.append("Student number must be 9-10 digits (e.g. 202214388).")
    if not n:
        errors.append("Name is required.")
    elif not _valid_name(n):
        errors.append("Name must be letters only.")
    if course not in COURSES:
        errors.append("Choose your course.")
    if txn_type not in db.TYPES:
        errors.append("Choose a transaction type.")

    try:
        amount = Decimal((amount_text or "").replace(",", "").strip())
        if amount <= 0:
            errors.append("Amount must be more than 0.")
        elif amount > Decimal("1000000"):
            errors.append("Amount is too large.")
        elif amount != amount.quantize(Decimal("0.01")):
            errors.append("Amount can have at most 2 decimal places.")
        else:
            amount = amount.quantize(Decimal("0.01"))
    except InvalidOperation:
        errors.append("Enter the amount you are paying (numbers only).")
        amount = None

    if txn_type == "Others":
        if len(purpose) < 3:
            errors.append("For Others, type what the transaction is for.")
        elif len(purpose) > 100:
            errors.append("Purpose is too long (max 100 characters).")

    if not errors:
        s = db.get_student(sno)
        if not s:
            errors.append("Student number not found in the student records.")
        else:
            if norm(s["name"]) != norm(n):
                errors.append("Full name does not match the student records. "
                              "Enter your FULL name exactly as in the school records.")
            if norm(s.get("course") or "") != norm(course):
                errors.append("Course does not match the student records.")
            if not errors:
                info["student"] = s

    if not errors:
        dup = db.active_ticket(sno, txn_type)
        if dup:
            where = f"number {dup['queue_no']}" if dup["queue_no"] else "a pending website ticket"
            errors.append(f"You already have an active {txn_type} ticket ({where}).")
    return errors, amount, info
