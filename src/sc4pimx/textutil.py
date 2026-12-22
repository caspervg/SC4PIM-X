import codecs


def parse_sc4_xml(data):
    """minidom document of an SC4 XML payload, which may hold cp1252 bytes under a UTF-8 declaration."""
    import xml.dom.minidom

    if isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
        for encoding in ("utf-8", "cp1252", "latin-1"):
            try:
                data = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
    return xml.dom.minidom.parseString(data)


def decode_sc4_text(data: bytes) -> str:
    """UTF-16-LE, falling back to Latin-1 for malformed payloads."""
    try:
        return data.decode("utf-16-le")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")


def read_ltext(entry):
    """Text of a DBPF LTEXT entry (4-byte header), None when missing or unreadable."""
    if entry is None:
        return None
    try:
        if getattr(entry, "content", None) is None:
            entry.read_file(None, True, True)
        return decode_sc4_text(entry.content[4:])
    except Exception:
        return None


def encode_sc4_text(text: str) -> bytes:
    return text.encode("utf-16-le")


def decode_sc4_string_prop(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode("latin-1", errors="replace")
    return str(value)


def decode_unicode_escape(value: str) -> str:
    return codecs.decode(value, "unicode_escape")


def encode_unicode_escape(value: str) -> str:
    return codecs.encode(value, "unicode_escape").decode("ascii")
