"""1.3.2: the status bar names the interface the link was opened on, not the one
the path table points to now."""

import time

from bitchr.rrc.radio import RadioMonitor, read_state

HUB = bytes.fromhex("7039005a0c3de945a5e6be383cdc3c60")
TDECK = "RNodeInterface[Tdeck]"
TCP = "TCPInterface[Hub TCP Olografix/hub.example:4242]"


class TwoPaths:
    """A shared instance with the hub behind a radio and behind a TCP hub."""

    def __init__(self, iface=TDECK):
        self.iface = iface
        self.fail = False
        self.gone = False

    def get_next_hop_if_name(self, h):
        if self.fail:
            raise ConnectionError("rpc down")
        return self.iface

    def get_interface_stats(self):
        radio = {"name": TDECK, "short_name": "Tdeck", "type": "RNodeInterface", "status": True,
                 "bitrate": 3125.0, "airtime_short": 0.0, "airtime_long": 0.95}
        tcp = {"name": TCP, "short_name": "Hub TCP Olografix", "type": "TCPClientInterface",
               "status": True, "bitrate": 10000000}
        return {"interfaces": [tcp] if self.gone else [tcp, radio]}


def test_the_label_stays_on_the_links_interface_when_the_path_moves():
    r = TwoPaths()
    m = RadioMonitor(r, HUB, max_airtime=0.9)
    m.pin()  # the link is opened over the T-Deck
    assert m.pinned == TDECK and m.state.radio and m.state.short_name == "Tdeck"
    r.iface = TCP  # an announce heard first over TCP moves the path
    m.update(read_state(r, HUB, m.pinned))
    assert m.state.radio and m.state.short_name == "Tdeck"
    assert m.blocking()  # and the duty-cycle queue still sees the radio


def test_a_new_link_pins_the_new_path():
    r = TwoPaths()
    m = RadioMonitor(r, HUB)
    m.pin()
    r.iface = TCP
    m.pin()  # reconnected: this link goes over TCP
    assert m.pinned == TCP and not m.state.radio and m.state.interface == TCP


def test_without_a_pin_the_monitor_follows_the_path():
    r = TwoPaths()
    r.fail = True
    m = RadioMonitor(r, HUB)
    m.pin()  # the RPC does not answer
    assert m.pinned is None
    r.fail = False
    r.iface = TCP
    m.update(read_state(r, HUB, m.pinned))
    assert m.state.interface == TCP and not m.state.radio


def test_a_pinned_interface_that_disappears_is_not_called_lan():
    r = TwoPaths()
    m = RadioMonitor(r, HUB)
    m.pin()
    r.gone = True
    m.update(read_state(r, HUB, m.pinned))
    assert m.state.interface is None and not m.state.radio and m.state.fresh


def test_the_monitor_thread_reads_the_pinned_interface():
    r = TwoPaths()
    m = RadioMonitor(r, HUB, interval=0.05)
    m.pin()
    r.iface = TCP
    m.start()
    time.sleep(0.2)
    m.stop()
    assert m.state.short_name == "Tdeck"
