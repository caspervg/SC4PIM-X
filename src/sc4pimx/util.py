from math import fmod


def basic_cmp(x, y) -> int:
    return (x > y) - (x < y)


def round_to_int(a):
    return int(round(a))


def clamp_to_tile(x):
    """Keep a lot coordinate (16 units per tile) off the far edge of its tile."""
    if fmod(x, 16) < 0.5 and x > 16:
        return int(x - 1) // 16 * 16 + 15.5
    return int(x) // 16 * 16 + min(fmod(x, 16), 15.5)


def test(condition, val_true, val_false):
    return val_true if condition else val_false


def less_than(v1, v2):
    return v1 < v2


def greater_than(v1, v2):
    return v1 > v2


class DictWrapper:
    """Mapping with attribute access; "a.b" looks up key b of item a, "" for other unknown strings."""

    def __init__(self, mapping):
        object.__setattr__(self, "mapping", mapping)

    def __getitem__(self, key):
        if isinstance(key, str) and key[:2].upper() == "0X":
            key = "0x" + key[2:10].upper() + key[10:]
        if key in self.mapping:
            return self.mapping[key]
        if not isinstance(key, str):
            raise KeyError
        head, dot, tail = key.partition(".")
        return self.mapping[head][tail] if dot else ""

    def __setitem__(self, key, value):
        self.mapping[key] = value

    def __getattr__(self, attr):
        if attr in self.mapping:
            return self.mapping[attr]
        raise AttributeError(attr)

    __setattr__ = __setitem__

    def __str__(self):
        return str(self.mapping)

    __repr__ = __str__

    def __len__(self):
        return len(self.mapping)

    def update(self, other):
        self.mapping.update(other.mapping)

    def keys(self):
        return self.mapping.keys()

    def values(self):
        return self.mapping.values()
