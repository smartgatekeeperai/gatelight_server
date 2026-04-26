#pico sx1278.py

from machine import Pin, SPI
import time

REG_FIFO = 0x00
REG_OP_MODE = 0x01
REG_FRF_MSB = 0x06
REG_FRF_MID = 0x07
REG_FRF_LSB = 0x08
REG_PA_CONFIG = 0x09
REG_LNA = 0x0C
REG_FIFO_ADDR_PTR = 0x0D
REG_FIFO_TX_BASE_ADDR = 0x0E
REG_FIFO_RX_BASE_ADDR = 0x0F
REG_FIFO_RX_CURRENT_ADDR = 0x10
REG_IRQ_FLAGS = 0x12
REG_RX_NB_BYTES = 0x13
REG_MODEM_CONFIG_1 = 0x1D
REG_MODEM_CONFIG_2 = 0x1E
REG_SYMB_TIMEOUT_LSB = 0x1F
REG_PREAMBLE_MSB = 0x20
REG_PREAMBLE_LSB = 0x21
REG_PAYLOAD_LENGTH = 0x22
REG_MODEM_CONFIG_3 = 0x26
REG_DETECTION_OPTIMIZE = 0x31
REG_DETECTION_THRESHOLD = 0x37
REG_SYNC_WORD = 0x39
REG_DIO_MAPPING_1 = 0x40
REG_VERSION = 0x42

MODE_LONG_RANGE_MODE = 0x80
MODE_LOW_FREQUENCY_MODE = 0x08
MODE_SLEEP = 0x00
MODE_STDBY = 0x01
MODE_TX = 0x03
MODE_RX_CONTINUOUS = 0x05

PA_BOOST = 0x80

IRQ_RX_TIMEOUT_MASK = 0x80
IRQ_RX_DONE_MASK = 0x40
IRQ_PAYLOAD_CRC_ERROR_MASK = 0x20
IRQ_VALID_HEADER_MASK = 0x10
IRQ_TX_DONE_MASK = 0x08
IRQ_CAD_DONE_MASK = 0x04
IRQ_FHSS_CHANGE_CHANNEL_MASK = 0x02
IRQ_CAD_DETECTED_MASK = 0x01


class SX1278:
    def __init__(self, spi, cs, rst, dio0, frequency=433E6):
        self.spi = spi
        self.cs = cs
        self.rst = rst
        self.dio0 = dio0
        self.frequency = int(frequency)

        self.cs.init(Pin.OUT, value=1)
        self.rst.init(Pin.OUT, value=1)
        self.dio0.init(Pin.IN)

        self.opmode_base = MODE_LONG_RANGE_MODE
        if self.frequency < 525_000_000:
            self.opmode_base |= MODE_LOW_FREQUENCY_MODE

        self.reset()

        version = self.read_register(REG_VERSION)
        if version != 0x12:
            raise Exception("SX1278 not found. REG_VERSION=0x{:02X}".format(version))

        self.sleep()
        self.set_frequency(self.frequency)

        self.write_register(REG_FIFO_TX_BASE_ADDR, 0x00)
        self.write_register(REG_FIFO_RX_BASE_ADDR, 0x00)

        self.write_register(REG_LNA, self.read_register(REG_LNA) | 0x03)
        self.write_register(REG_MODEM_CONFIG_3, 0x04)

        self.set_tx_power(17)
        self.set_spreading_factor(9)
        self.set_bandwidth(125000)
        self.set_coding_rate(8)
        self.set_preamble_length(12)
        self.set_sync_word(0x34)
        self.set_explicit_header_mode()
        self.enable_crc()

        self.idle()
        self.receive()

    def reset(self):
        self.rst.value(0)
        time.sleep_ms(20)
        self.rst.value(1)
        time.sleep_ms(20)

    def read_register(self, address):
        self.cs.value(0)
        self.spi.write(bytearray([address & 0x7F]))
        data = self.spi.read(1)
        self.cs.value(1)
        return data[0]

    def write_register(self, address, value):
        self.cs.value(0)
        self.spi.write(bytearray([address | 0x80, value]))
        self.cs.value(1)

    def sleep(self):
        self.write_register(REG_OP_MODE, self.opmode_base | MODE_SLEEP)

    def idle(self):
        self.write_register(REG_OP_MODE, self.opmode_base | MODE_STDBY)

    def receive(self):
        self.write_register(REG_DIO_MAPPING_1, 0x00)
        self.write_register(REG_OP_MODE, self.opmode_base | MODE_RX_CONTINUOUS)

    def set_frequency(self, freq_hz):
        frf = int((freq_hz << 19) / 32000000)
        self.write_register(REG_FRF_MSB, (frf >> 16) & 0xFF)
        self.write_register(REG_FRF_MID, (frf >> 8) & 0xFF)
        self.write_register(REG_FRF_LSB, frf & 0xFF)

    def set_tx_power(self, level):
        if level < 2:
            level = 2
        if level > 17:
            level = 17
        self.write_register(REG_PA_CONFIG, PA_BOOST | (level - 2))

    def set_spreading_factor(self, sf):
        if sf < 6:
            sf = 6
        if sf > 12:
            sf = 12

        if sf == 6:
            self.write_register(REG_DETECTION_OPTIMIZE, 0xC5)
            self.write_register(REG_DETECTION_THRESHOLD, 0x0C)
        else:
            self.write_register(REG_DETECTION_OPTIMIZE, 0xC3)
            self.write_register(REG_DETECTION_THRESHOLD, 0x0A)

        mc2 = self.read_register(REG_MODEM_CONFIG_2)
        mc2 = (mc2 & 0x0F) | ((sf << 4) & 0xF0)
        self.write_register(REG_MODEM_CONFIG_2, mc2)

    def set_bandwidth(self, sbw):
        bins = [7800, 10400, 15600, 20800, 31250, 41700, 62500, 125000, 250000]
        bw = 7
        for i, val in enumerate(bins):
            if sbw <= val:
                bw = i
                break

        mc1 = self.read_register(REG_MODEM_CONFIG_1)
        mc1 = (mc1 & 0x0F) | (bw << 4)
        self.write_register(REG_MODEM_CONFIG_1, mc1)

    def set_coding_rate(self, denominator):
        if denominator < 5:
            denominator = 5
        if denominator > 8:
            denominator = 8
        cr = denominator - 4

        mc1 = self.read_register(REG_MODEM_CONFIG_1)
        mc1 = (mc1 & 0xF1) | (cr << 1)
        self.write_register(REG_MODEM_CONFIG_1, mc1)

    def set_preamble_length(self, length):
        self.write_register(REG_PREAMBLE_MSB, (length >> 8) & 0xFF)
        self.write_register(REG_PREAMBLE_LSB, length & 0xFF)

    def set_sync_word(self, sw):
        self.write_register(REG_SYNC_WORD, sw)

    def set_explicit_header_mode(self):
        mc1 = self.read_register(REG_MODEM_CONFIG_1)
        mc1 = mc1 & 0xFE
        self.write_register(REG_MODEM_CONFIG_1, mc1)

    def enable_crc(self):
        mc2 = self.read_register(REG_MODEM_CONFIG_2)
        mc2 = mc2 | 0x04
        self.write_register(REG_MODEM_CONFIG_2, mc2)

    def disable_crc(self):
        mc2 = self.read_register(REG_MODEM_CONFIG_2)
        mc2 = mc2 & 0xFB
        self.write_register(REG_MODEM_CONFIG_2, mc2)

    def begin_packet(self):
        self.idle()
        self.write_register(REG_DIO_MAPPING_1, 0x40)
        self.write_register(REG_FIFO_ADDR_PTR, 0)
        self.write_register(REG_PAYLOAD_LENGTH, 0)
        self.write_register(REG_IRQ_FLAGS, 0xFF)

    def write(self, buffer):
        current_len = self.read_register(REG_PAYLOAD_LENGTH)
        if isinstance(buffer, str):
            buffer = buffer.encode()

        for b in buffer:
            self.write_register(REG_FIFO, b)

        self.write_register(REG_PAYLOAD_LENGTH, current_len + len(buffer))

    def end_packet(self, timeout_ms=5000):
        self.write_register(REG_OP_MODE, self.opmode_base | MODE_TX)

        start = time.ticks_ms()
        while (self.read_register(REG_IRQ_FLAGS) & IRQ_TX_DONE_MASK) == 0:
            if time.ticks_diff(time.ticks_ms(), start) > timeout_ms:
                self.write_register(REG_IRQ_FLAGS, 0xFF)
                self.receive()
                return False

        self.write_register(REG_IRQ_FLAGS, IRQ_TX_DONE_MASK)
        self.receive()
        return True

    def send(self, data, timeout_ms=5000):
        self.begin_packet()
        self.write(data)
        return self.end_packet(timeout_ms=timeout_ms)

    def receive_packet(self):
        irq_flags = self.read_register(REG_IRQ_FLAGS)

        if (irq_flags & IRQ_RX_DONE_MASK) == 0:
            return None

        if irq_flags & IRQ_PAYLOAD_CRC_ERROR_MASK:
            self.write_register(REG_IRQ_FLAGS, 0xFF)
            self.receive()
            return None

        current_addr = self.read_register(REG_FIFO_RX_CURRENT_ADDR)
        packet_len = self.read_register(REG_RX_NB_BYTES)
        self.write_register(REG_FIFO_ADDR_PTR, current_addr)

        payload = bytearray()
        for _ in range(packet_len):
            payload.append(self.read_register(REG_FIFO))

        self.write_register(REG_IRQ_FLAGS, 0xFF)
        self.receive()

        try:
            return payload.decode().strip()
        except:
            return None
