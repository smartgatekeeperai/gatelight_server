from machine import Pin, SPI
import sys
import uselect
import time
from sx1278 import SX1278

# =========================
# Existing Pico wiring
# =========================
LORA_SCK  = 18
LORA_MOSI = 19
LORA_MISO = 16
LORA_CS   = 17
LORA_RST  = 20
LORA_DIO0 = 21
LORA_FREQ = 433E6

# =========================
# Compact protocol
# Packet format:
#   <TARGET>|<KEY>|<CMD>
#
# Examples:
#   1|1|g
#   1|1|r
#   1|1|o
#
# target:
#   1 = LIGHT1
#   2 = LIGHT2
#   0 = ALL
#
# cmd:
#   g = green
#   r = red
#   o = off
# =========================
VALID_COMMANDS = ("g", "r", "o")

# =========================
# Send behavior
# =========================
SEND_REPEAT = 3
SEND_GAP_MS = 80

# Per target cooldown for g/r only
COLOR_BLOCK_MS = 800
last_color_send_ms_by_target = {}


def build_packet(target_id, secret_key, cmd):
    return "{}|{}|{}".format(target_id, secret_key, cmd)


def setup_lora():
    spi = SPI(
        0,
        baudrate=500000,
        polarity=0,
        phase=0,
        bits=8,
        firstbit=SPI.MSB,
        sck=Pin(LORA_SCK),
        mosi=Pin(LORA_MOSI),
        miso=Pin(LORA_MISO)
    )

    cs = Pin(LORA_CS, Pin.OUT)
    rst = Pin(LORA_RST, Pin.OUT)
    dio0 = Pin(LORA_DIO0, Pin.IN)

    lora = SX1278(
        spi=spi,
        cs=cs,
        rst=rst,
        dio0=dio0,
        frequency=LORA_FREQ
    )

    # Keep stable radio settings, only simplify packet
    lora.set_sync_word(0x34)
    lora.set_preamble_length(8)
    lora.set_spreading_factor(9)
    lora.set_bandwidth(125000)
    lora.set_coding_rate(5)
    lora.enable_crc()
    lora.set_tx_power(17)
    lora.receive()

    return lora


def color_send_allowed(target_id, cmd):
    if cmd == "o":
        return True, 0

    now = time.ticks_ms()
    last_ms = last_color_send_ms_by_target.get(target_id, None)

    if last_ms is None:
        return True, 0

    elapsed = time.ticks_diff(now, last_ms)

    if elapsed < COLOR_BLOCK_MS:
        remaining = COLOR_BLOCK_MS - elapsed
        return False, remaining

    return True, 0


def mark_color_sent(target_id, cmd):
    if cmd == "g" or cmd == "r":
        last_color_send_ms_by_target[target_id] = time.ticks_ms()


def normalize_cmd(cmd):
    cmd = cmd.strip().lower()

    if cmd in ("g", "green"):
        return "g"
    if cmd in ("r", "red"):
        return "r"
    if cmd in ("o", "off"):
        return "o"

    return cmd


def parse_serial_command(line):
    """
    Format:
      <TARGET> <KEY> <COMMAND>

    Examples:
      1 1 g
      1 1 green
      2 2 r
      0 1 o
    """
    line = line.strip()

    if not line:
        return "EMPTY", None, None

    parts = line.split()
    if len(parts) != 3:
        return None, None, None

    target = parts[0].strip()
    secret = parts[1].strip()
    cmd = normalize_cmd(parts[2].strip())

    return target, secret, cmd


def send_command(lora, target_id, secret_key, cmd):
    cmd = normalize_cmd(cmd)
    target_id = target_id.strip()
    secret_key = secret_key.strip()

    if not target_id:
        print("ERROR Invalid target")
        return

    if not secret_key:
        print("ERROR Invalid key")
        return

    if cmd not in VALID_COMMANDS:
        print("ERROR Invalid command:", cmd)
        print("ERROR Use: g/r/o or green/red/off")
        return

    allowed, remaining = color_send_allowed(target_id, cmd)
    if not allowed:
        print("IGNORED_COOLDOWN {} {} {} wait={}ms".format(target_id, secret_key, cmd, remaining))
        return

    packet = build_packet(target_id, secret_key, cmd)

    print("ACK {} {} {}".format(target_id, secret_key, cmd))
    print("TX packet:", packet)

    success_count = 0

    for i in range(SEND_REPEAT):
        ok = lora.send(packet, timeout_ms=3000)
        if ok:
            success_count += 1
            print("Send {} OK".format(i + 1))
        else:
            print("Send {} FAILED".format(i + 1))

        if i < SEND_REPEAT - 1:
            time.sleep_ms(SEND_GAP_MS)

    print("Done. Success:", success_count, "/", SEND_REPEAT)

    if success_count > 0:
        mark_color_sent(target_id, cmd)
        print("RESULT OK {} {} {}".format(target_id, secret_key, cmd))
    else:
        print("RESULT FAIL {} {} {}".format(target_id, secret_key, cmd))


def main():
    print("Starting Pico compact LoRa sender...")
    print("Compact packet mode")
    print("Format:")
    print(" <TARGET> <KEY> <COMMAND>")
    print("Examples:")
    print(" 1 1 g")
    print(" 1 1 green")
    print(" 2 2 r")
    print(" 0 1 o")
    print("g/r cooldown per target:", COLOR_BLOCK_MS, "ms")
    print("o is always allowed")

    try:
        lora = setup_lora()
        print("LoRa init OK at 433 MHz")
    except Exception as e:
        print("LoRa init failed!")
        print("Reason:", e)
        return

    poll = uselect.poll()
    poll.register(sys.stdin, uselect.POLLIN)

    while True:
        events = poll.poll(50)
        if events:
            try:
                line = sys.stdin.readline()
            except Exception as e:
                print("ERROR Serial read failed:", e)
                time.sleep_ms(50)
                continue

            if line:
                target, secret, cmd = parse_serial_command(line)

                if target == "EMPTY":
                    continue

                if target is None or secret is None or cmd is None:
                    print("ERROR Invalid format")
                    print("ERROR Use:")
                    print("ERROR 1 1 g")
                    print("ERROR 1 1 green")
                    print("ERROR 2 2 r")
                    print("ERROR 0 1 o")
                    continue

                send_command(lora, target, secret, cmd)

        time.sleep_ms(10)


if __name__ == "__main__":
    main()