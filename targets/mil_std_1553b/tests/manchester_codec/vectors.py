"""Deterministic directed and seeded stimulus for the protocol-model benchmark."""

import random


def _pins(*, rst_n=1, rx_manch=0, tx_valid=0, tx_bit=0):
    return dict(rst_n=rst_n, rx_manch=rx_manch, tx_valid=tx_valid, tx_bit=tx_bit)


def _tx(bit):
    return [_pins(tx_valid=1, tx_bit=bit)] + [_pins()] * 47


def _rx(bit):
    return [_pins(rx_manch=bit)] * 24 + [_pins(rx_manch=1 - bit)] * 24


def directed_scenarios():
    reset = _pins(rst_n=0)
    idle = _pins()
    reset_outputs = dict(tx_manch=0, rx_valid=0, rx_bit=0)
    generator = random.Random(1553)
    random_bits = [generator.randrange(2) for _ in range(12)]

    yield "tx_zero", [reset, *_tx(0), idle], {1: {"tx_manch": 0}, 25: {"tx_manch": 1}, 49: reset_outputs}
    yield "reset_during_tx", [reset, *_tx(1)[:4], reset, idle], {4: {"tx_manch": 1}, 5: reset_outputs, 6: reset_outputs}
    yield "rx_one", [reset, *_rx(1), idle], {47: {"rx_valid": 0}, 48: {"rx_valid": 1, "rx_bit": 1}, 49: {"rx_valid": 0}}
    yield "rx_zero", [reset, *_rx(1), *_rx(0), idle], {48: {"rx_valid": 1, "rx_bit": 1}, 96: {"rx_valid": 1, "rx_bit": 0}}
    yield "rx_invalid", [reset, *([_pins(rx_manch=1)] * 48), idle], {48: {"rx_valid": 0, "rx_bit": 0}, 49: {"rx_valid": 0}}

    vectors = [reset]
    checks = {}
    for bit in random_bits:
        start = len(vectors)
        vectors.extend(_tx(bit))
        checks[start] = {"tx_manch": bit}
        checks[start + 24] = {"tx_manch": 1 - bit}
    yield "seeded_tx", vectors, checks
