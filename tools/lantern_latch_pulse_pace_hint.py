"""Small offline decline hints for a trusted, synchronized catalog experiment.

One complete message is supplied by its host. The host also binds the ordered
SKU list, initial totals, observation number and expected mode. There is no
origin authentication, integrity protection, delivery or replay tracking here.
Counts detect truncated entries but cannot detect a missing whole message.
Treat a match only as a reason to recheck current watch conditions privately.
"""

_TAGS = {"bell": b"B", "items": b"I", "band": b"D", "range": b"R"}
_MAX = 10**12 - 1


def _require(ok):
    if not ok:
        raise ValueError("Invalid catalog or decline hint")


def _valid(value):
    return type(value) is int and 1 <= value <= _MAX


def _header(mode, step, initial):
    _require(type(mode) is str and mode in _TAGS and _valid(step))
    _require(type(initial) in (list, tuple) and 1 <= len(initial) <= 2000)
    _require(all(_valid(price) for price in initial))


def _put(buf, value):
    while value >= 128:
        buf.append((value & 127) | 128)
        value >>= 7
    buf.append(value)


def _take(raw, pos):
    """Return a canonical unsigned LEB128 and the next offset, including zero."""
    value = 0
    for shift in range(0, 42, 7):
        _require(pos < len(raw))
        byte = raw[pos]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            _require(value <= _MAX and (shift == 0 or byte != 0))
            return value, pos
    raise ValueError("Oversized decline hint integer")


def _width(initial):
    return max(1, (initial + 11) // 12)


def encode(mode, step, initial, previous, current):
    """Encode all strict drops, without using private thresholds or identifiers.

    The tag byte is followed by a positive ULEB128 step. Beyond the bell, a
    ULEB128 count precedes ascending zero-based ULEB128 indices. A band adds
    one byte per index (inclusive low bound in high nibble, high in low nibble).
    An exact range adds new and old totals in that order as ULEB128 values.
    """
    _header(mode, step, initial)
    for vector in (previous, current):
        _require(type(vector) in (list, tuple) and len(vector) == len(initial))
        _require(all(_valid(price) for price in vector))
    falling = [i for i in range(len(initial)) if current[i] < previous[i]]
    if not falling:
        return b""
    buf = bytearray(_TAGS[mode])
    _put(buf, step)
    if mode != "bell":
        _put(buf, len(falling))
        for i in falling:
            _put(buf, i)
            if mode == "band":
                width = _width(initial[i])
                low = min(15, current[i] // width)
                high = min(15, (previous[i] - 1) // width)
                buf.append((low << 4) | high)
            elif mode == "range":
                _put(buf, current[i])
                _put(buf, previous[i])
    return bytes(buf)


def match(mode, step, initial, caps, raw):
    """Count possible watched crossings. A catalog-wide bell always scores one.

    With trusted matching inputs, a band can overestimate crossings but never
    exclude a cap in [new, old). Even unwatched entries must be well formed.
    Empty bytes represent no reported drops, not proof that no drops occurred.
    """
    _header(mode, step, initial)
    _require(type(caps) in (list, tuple) and len(caps) == len(initial))
    _require(all(cap is None or (type(cap) is int and cap > 0) for cap in caps))
    _require(type(raw) is bytes)
    if not raw:
        return 0
    _require(raw[:1] == _TAGS[mode])
    observed, pos = _take(raw, 1)
    _require(observed == step)
    if mode == "bell":
        _require(pos == len(raw))
        return 1
    count, pos = _take(raw, pos)
    _require(1 <= count <= len(initial))
    last = -1
    found = 0
    for _ in range(count):
        i, pos = _take(raw, pos)
        _require(last < i < len(initial))
        last = i
        cap = caps[i]
        if mode == "range":
            new, pos = _take(raw, pos)
            old, pos = _take(raw, pos)
            _require(0 < new < old)
            found += cap is not None and new <= cap < old
        elif mode == "band":
            _require(pos < len(raw))
            low, high = divmod(raw[pos], 16)
            pos += 1
            width = _width(initial[i])
            # Both endpoint bands must contain a possible positive total
            # below the largest representable old price.
            _require(min(15, 1 // width) <= low <= high <= min(15, (_MAX - 1) // width))
            found += cap is not None and low <= min(15, cap // width) <= high
        else:
            found += cap is not None
    _require(pos == len(raw))
    return found
