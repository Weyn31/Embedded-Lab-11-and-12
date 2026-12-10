import os, subprocess, sys, time
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
CATPRINTER = os.path.join(HERE, "catprinter", "print.py")
SLIP_PATH = os.path.join(HERE, "slip.png")
WIDTH = 384
FEED = 120
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

def font(size, bold=False):
    try:
        return ImageFont.truetype(FONT_B if bold else FONT, size)
    except OSError:
        return ImageFont.load_default()

def make_slip(queue_no, txn_type, name, ticket_id, amount=None):
    img = Image.new("L", (WIDTH, 450 + FEED), 255)
    d = ImageDraw.Draw(img)

    def center(y, text, f):
        w = d.textlength(text, font=f)
        d.text(((WIDTH - w) / 2, y), text, font=f, fill=0)

    center(10, "ADAMSON UNIVERSITY", font(24, True))
    center(42, "Cashier / Registrar Queue", font(18))
    d.line((20, 75, WIDTH - 20, 75), fill=0, width=2)
    center(90, "YOUR NUMBER", font(20))
    center(125, queue_no, font(72))
    center(225, txn_type, font(26, True))
    d.line((20, 265, WIDTH - 20, 265), fill=0, width=2)
    d.text((20, 280), f"Name: {name}", font=font(18), fill=0)
    d.text((20, 308), f"Ticket: {ticket_id}", font=font(18), fill=0)
    amt = f"Amount: PHP {amount:,.2f}" if amount is not None else ""
    d.text((20, 336), amt, font=font(18, True), fill=0)
    d.text((20, 364), datetime.now().strftime("%b %d, %Y  %I:%M %p"), font=font(18), fill=0)
    center(405, "Please wait for your number.", font(16))
    img.save(SLIP_PATH)
    return SLIP_PATH

def print_image(path, retries=3):
    for attempt in range(1, retries + 1):
        try:
            r = subprocess.run([sys.executable, CATPRINTER, "-b", "mean-threshold", path],
                               cwd=os.path.dirname(CATPRINTER),
                               capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                return True
            err = (r.stderr or r.stdout).strip().splitlines()
            print(f"Print attempt {attempt} failed:", err[-1] if err else "unknown error")
        except subprocess.TimeoutExpired:
            print(f"Print attempt {attempt} timed out")
        subprocess.run(["bluetoothctl", "disconnect"], capture_output=True)
        time.sleep(3)
    return False

def print_slip(queue_no, txn_type, name, ticket_id, amount=None):
    return print_image(make_slip(queue_no, txn_type, name, ticket_id, amount))

if __name__ == "__main__":
    ok = print_slip("T-001", "Tuition", "Juan Cruz", "TXN-TEST01", 5000)
    print("Printed!" if ok else "Print failed - check slip.png and the error above")
