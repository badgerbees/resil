"""Public, cycle-by-cycle stimulus with independently calculated checkpoints."""

import random


def parity_word(word):
    payload = word & 0x7FFFFFFF
    return payload | ((1 ^ (payload.bit_count() & 1)) << 31)


def serial_bits(word):
    return [(word >> bit) & 1 for bit in (*range(7, -1, -1), *range(8, 32))]


def rz_wave(word):
    return [pin for bit in serial_bits(word) for pin in ([2 if bit else 1] * 5 + [0] * 5)]


def _tx_case(words):
    vectors = [{"rst_n": 0, "word_valid": 0, "word_data": 0}]
    checks = {0: {"word_ready": 1, "tx_hi": 0, "tx_lo": 0}}
    for word in words:
        for tick, level in enumerate(rz_wave(parity_word(word)) + [0] * 40):
            checks[len(vectors)] = {"tx_hi": level >> 1, "tx_lo": level & 1, "word_ready": int(tick == 359)}
            # Data changes after acceptance; a valid pulse while busy must be ignored.
            vectors.append({"rst_n": 1, "word_valid": int(tick in (0, 100)),
                            "word_data": word if tick == 0 else 0xFFFFFFFF ^ word})
    return vectors, checks


def _rx_case(levels, expected_word=None, *, parity=False, errors=(), resets=()):
    vectors = [{"rst_n": 0, "rx_hi": 0, "rx_lo": 0}]
    checks = {0: {"word_valid": 0, "word_data": 0, "parity_err": 0, "line_err": 0}}
    for cycle, level in enumerate(levels, 1):
        vectors.append({"rst_n": int(cycle not in resets), "rx_hi": level >> 1, "rx_lo": level & 1})
        checks[cycle] = {"line_err": int(cycle in errors)}
    # For cases beginning with one complete cell-aligned word, check the exact strobe.
    if expected_word is not None or parity:
        for cycle in range(1, len(vectors)):
            checks[cycle].update(word_valid=int(cycle == 320 and not parity), parity_err=int(cycle == 320 and parity))
        checks[320]["word_data"] = 0 if parity else expected_word
    return vectors, checks


def cases(block):
    if block == "arinc429_tx":
        rand = random.Random(429)
        yield "label_and_parity", *_tx_case([0xA9A5B496, 0x7FFFFFFF, *(rand.getrandbits(32) for _ in range(4))])
        yield "consecutive_words", *_tx_case([0x00000080, 0x80000101])
        vectors, checks = _tx_case([0x00000180])
        yield "reset_during_word", vectors[:18] + [vectors[0]], {**{i: checks[i] for i in range(18)}, 18: checks[0]}
        return

    word = parity_word(0x5ABC0296)
    stream = rz_wave(word)
    yield "valid_word", *_rx_case(stream + [0] * 40, expected_word=word)
    vectors, checks = _rx_case(stream + [0] * 40 + rz_wave(parity_word(0xAED)) + [0] * 5)
    checks[320].update(word_valid=1, word_data=word, parity_err=0)
    checks[680].update(word_valid=1, word_data=parity_word(0xAED), parity_err=0)
    yield "consecutive_words", vectors, checks
    yield "bad_parity", *_rx_case(rz_wave(word ^ (1 << 31)) + [0] * 45, parity=True)
    yield "invalid_11", *_rx_case([3] + [0] * 40 + [2, 3] + [0] * 40, errors=(1, 43))
    vectors, checks = _rx_case(stream + [0] * 39 + [2, 1] + [0] * 40, errors=(360, 361))
    checks[320].update(word_valid=1, word_data=word)
    checks[361].update(word_valid=0, word_data=word)
    yield "short_gap", vectors, checks
    patterns = ([2, 0], [1, 2], [2] * 6, [2] * 5 + [0] * 6, [1] * 5 + [0] * 7)
    malformed, errors = [], []
    for pattern in patterns:
        first_error = 2 if len(pattern) == 2 else 6 if len(pattern) == 6 else 11
        errors.append(len(malformed) + first_error)
        malformed.extend(pattern + [0] * 40)
    yield "malformed_pulse", *_rx_case(malformed, errors=errors)
    vectors, checks = _rx_case(stream[:15] + [0], resets=(16,))
    checks[16] = checks[0]
    yield "reset_during_word", vectors, checks


def replay(block):
    vectors, checks, bins = [], {}, []
    for name, scenario, expected in cases(block):
        checks.update({len(vectors) + edge: pins for edge, pins in expected.items()})
        vectors.extend(scenario)
        bins.append(name)
    return vectors, checks, bins
