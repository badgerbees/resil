"""Public interfaces and directed, reproducible benchmark vectors."""

import random


INTERFACES = {
    "word_framer_parity": (
        {"tx_data_kind": 1, "tx_word": 16, "rx_frame": 20},
        {"tx_frame": 20, "rx_data_kind": 1, "rx_sync_ok": 1, "rx_parity_ok": 1, "rx_word": 16},
    ),
    "csr_regfile": (
        {"clk": 1, "rst_n": 1, "write_en": 1, "host_addr": 3, "host_wdata": 16, "events": 3, "rx_command": 16},
        {"host_rdata": 16, "rt_address": 5, "bc_mode": 1, "start": 1, "command": 16, "payload": 16,
         "addressed": 1, "supported": 1},
    ),
    "bc_rt_fsm": (
        dict.fromkeys(("clk", "rst_n", "bc_mode", "start", "addressed", "supported", "rx_word_strobe", "rx_data_kind",
                       "rx_good", "status_sync_mid", "rx_message_error", "tx_done", "tx_parity_mid"), 1)
        | {"rt_address": 5, "command": 16, "payload": 16, "rx_status_rt": 5},
        {"tx_request": 1, "tx_data_kind": 1, "tx_word": 16, "events": 3},
    ),
}


def block_vectors(block):
    if block == "word_framer_parity":
        rand = random.Random(1553)
        yield "all_sync_classes_and_parities", [
            {"tx_data_kind": kind, "tx_word": word, "rx_frame": (sync << 17) | (word << 1) | parity}
            for sync in range(8) for parity in (0, 1) for kind in (0, 1)
            for word in (0, 65535, 0xAAAA, 0x8000, rand.randrange(65536))
        ]
    elif block == "csr_regfile":
        yield "reset_and_register_access", [dict(rst_n=0)] + [
            dict(write_en=write, host_addr=addr, host_wdata=data, events=(addr & 7))
            for addr in range(8) for write in (0, 1) for data in (0x25, 0xFFFF, 0, 7)
        ]
        yield "address_and_command_matrix", [dict(write_en=1, host_addr=0, host_wdata=5)] + [
            dict(rx_command=address << 11 | direction << 10 | subaddress << 5 | count)
            for address in (0, 5, 6, 31) for direction in (0, 1)
            for subaddress in (0, 1, 30, 31) for count in (0, 1, 2, 31)
        ]
    else:
        reset = dict(rst_n=0)
        command = dict(bc_mode=1, command=0x2821, payload=0xAC37, rx_status_rt=5)
        launch = [reset, command | {"start": 1}, command, command | {"tx_done": 1},
                  command, command | {"tx_parity_mid": 1}]
        for name, status in (("bc_receives_status", {}), ("bc_message_error", {"rx_message_error": 1}),
                             ("bc_wrong_address", {"rx_status_rt": 6})):
            yield name, launch + [command] * 280 + [command | {"status_sync_mid": 1},
                                                     command | {"rx_word_strobe": 1, "rx_good": 1} | status, command]
        yield "bc_no_response_timeout", launch + [command] * 673
        yield "bc_missing_status_word", launch + [command | {"status_sync_mid": 1}] + [command] * 961
        incoming = dict(rt_address=5, rx_word_strobe=1, rx_good=1, addressed=1, supported=1)
        yield "rt_sends_status", [reset, incoming, incoming | {"rx_data_kind": 1}] + [{}] * 290 + [{"tx_done": 1}]
        yield "rt_suppresses_status", [reset, incoming, incoming | {"rx_data_kind": 1, "rx_good": 0}] + [{}] * 300
        yield "rt_missing_payload", [reset, incoming] + [{}] * 1153
        yield "rt_unsupported_command", [reset, incoming | {"supported": 0}, {}]
        rand = random.Random(1553)
        yield "seeded_boundary_inputs", [reset] + [
            {pin: rand.randrange(1 << width) for pin, width in INTERFACES[block][0].items() if pin != "clk"}
            for _ in range(512)
        ]


def replay(block):
    ports = INTERFACES[block][0]
    defaults = {pin: int(pin == "rst_n") for pin in ports if pin != "clk"}
    vectors, bins = [], []
    for label, steps in block_vectors(block):
        vectors.extend(defaults | step for step in steps)
        bins.append(label)
    return vectors, bins
