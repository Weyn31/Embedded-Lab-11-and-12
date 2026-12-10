from gpiozero import Button, LED, Buzzer

next_btn = Button(17, bounce_time=0.2)
green = LED(27)
red = LED(22)
buzzer = Buzzer(18)

def ok():
    red.off()
    green.blink(on_time=2, off_time=0, n=1)
    buzzer.beep(0.15, 0.1, 1)

def error():
    green.off()
    red.blink(on_time=2, off_time=0, n=1)
    buzzer.beep(0.8, 0.1, 1)

def call():
    red.off()
    green.blink(on_time=0.5, off_time=0.3, n=3)
    buzzer.beep(0.2, 0.15, 2)

def empty():
    green.off()
    red.on()

if __name__ == "__main__":
    from signal import pause
    from time import sleep
    print("Testing ok()...");    ok();    sleep(3)
    print("Testing error()..."); error(); sleep(3)
    print("Testing empty() - red stays on"); empty(); sleep(2)
    print("Now press NEXT button to test call(). Ctrl+C to stop.")
    next_btn.when_pressed = lambda: (print("NEXT pressed"), call())
    pause()
