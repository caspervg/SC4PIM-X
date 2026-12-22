use sc4pimx_qfs::{decode_qfs, is_qfs_compressed_bytes};

pub fn tests() -> Vec<(&'static str, fn())> {
    vec![
        ("magic_header", magic_header),
        ("empty_stream_and_minimum_length", empty_stream_and_minimum_length),
        ("extended_header", extended_header),
        ("terminal_packet_literals", terminal_packet_literals),
        ("literal_run_smallest_and_largest", literal_run_smallest_and_largest),
        ("short_copy_packet_fields", short_copy_packet_fields),
        ("medium_copy_packet_fields", medium_copy_packet_fields),
        ("long_copy_packet_fields", long_copy_packet_fields),
        ("overlapping_copies", overlapping_copies),
        ("offset_beyond_produced_output", offset_beyond_produced_output),
        ("declared_size_must_match", declared_size_must_match),
        ("truncated_streams", truncated_streams),
        ("failure_leaves_no_state", failure_leaves_no_state),
    ]
}

/// A stream with the plain five byte header, the declared size and the packets.
fn stream(size: usize, body: &[u8]) -> Vec<u8> {
    let mut s = vec![0x10, 0xFB, (size >> 16) as u8, (size >> 8) as u8, size as u8];
    s.extend_from_slice(body);
    s
}

fn sample(n: usize) -> Vec<u8> {
    (0..n).map(|i| ((i * 31 + i / 256 * 7) % 251) as u8).collect()
}

/// Literal run packets for data whose length is a multiple of four.
fn runs(data: &[u8]) -> Vec<u8> {
    let mut body = Vec::new();
    for chunk in data.chunks(112) {
        body.push(0xE0 + (chunk.len() / 4 - 1) as u8);
        body.extend_from_slice(chunk);
    }
    body
}

/// The output of `prefix` literals followed by one copy packet and the stop command.
fn decode_after(prefix: &[u8], packet: &[u8], added: usize) -> Option<Vec<u8>> {
    let mut body = runs(prefix);
    body.extend_from_slice(packet);
    body.push(0xFC);
    decode_qfs(&stream(prefix.len() + added, &body))
}

fn repeated(prefix: &[u8], offset: usize, len: usize) -> Vec<u8> {
    let mut out = prefix.to_vec();
    for _ in 0..len {
        out.push(out[out.len() - offset]);
    }
    out
}

fn magic_header() {
    assert!(is_qfs_compressed_bytes(&[0x10, 0xFB]));
    assert!(is_qfs_compressed_bytes(&[0x11, 0xFB]));
    assert!(is_qfs_compressed_bytes(&[0x10, 0xFB, 0, 0, 0, 0xFC]));
    assert!(!is_qfs_compressed_bytes(&[]));
    assert!(!is_qfs_compressed_bytes(&[0x10]));
    assert!(!is_qfs_compressed_bytes(&[0x12, 0xFB]));
    assert!(!is_qfs_compressed_bytes(&[0x90, 0xFB]));
    assert!(!is_qfs_compressed_bytes(&[0x10, 0xFA]));
    assert!(!is_qfs_compressed_bytes(&[0xFB, 0x10]));
    assert!(!is_qfs_compressed_bytes(&[0, 0x10, 0xFB]));
}

fn empty_stream_and_minimum_length() {
    assert_eq!(decode_qfs(&[0x10, 0xFB, 0, 0, 0, 0xFC]), Some(Vec::new()));
    assert_eq!(decode_qfs(&[]), None);
    assert_eq!(decode_qfs(&[0x10, 0xFB]), None);
    assert_eq!(decode_qfs(&[0x10, 0xFB, 0, 0]), None);
    assert_eq!(decode_qfs(&[0x10, 0xFB, 0, 0, 0]), None);
    assert_eq!(decode_qfs(&[0x10, 0xFA, 0, 0, 0, 0xFC]), None);
    assert_eq!(decode_qfs(&[0x12, 0xFB, 0, 0, 0, 0xFC]), None);
}

fn extended_header() {
    let s = [0x11, 0xFB, 0, 0, 3, 9, 9, 9, 0xFF, b'S', b'C', b'4'];
    assert_eq!(decode_qfs(&s), Some(b"SC4".to_vec()));
    assert_eq!(decode_qfs(&[0x11, 0xFB, 0, 0, 0, 1, 2, 3, 0xFC]), Some(Vec::new()));
    assert_eq!(decode_qfs(&[0x11, 0xFB, 0, 0, 0, 1, 2, 3]), None);
    assert_eq!(decode_qfs(&[0x11, 0xFB, 0, 0, 0, 0xFC]), None);
}

fn terminal_packet_literals() {
    assert_eq!(decode_qfs(&stream(1, b"\xfda")), Some(b"a".to_vec()));
    assert_eq!(decode_qfs(&stream(2, b"\xfeab")), Some(b"ab".to_vec()));
    assert_eq!(decode_qfs(&stream(3, b"\xffabc")), Some(b"abc".to_vec()));
    // Bytes after the stop command are not read.
    assert_eq!(decode_qfs(&stream(1, b"\xfdatrailing")), Some(b"a".to_vec()));
    assert_eq!(decode_qfs(&stream(3, b"\xffab")), None);
}

fn literal_run_smallest_and_largest() {
    assert_eq!(decode_qfs(&stream(4, b"\xe0abcd\xfc")), Some(b"abcd".to_vec()));
    let data = sample(112);
    let mut body = vec![0xFB];
    body.extend_from_slice(&data);
    body.push(0xFC);
    assert_eq!(decode_qfs(&stream(112, &body)), Some(data));
}

fn short_copy_packet_fields() {
    let p = sample(1024);
    // Offset 1024, length 10, no attached literal.
    assert_eq!(decode_after(&p, &[0x7C, 0xFF], 10), Some(repeated(&p, 1024, 10)));
    // Offset 257, length 3.
    assert_eq!(decode_after(&p, &[0x20, 0x00], 3), Some(repeated(&p, 257, 3)));
    // Three attached literals come before the copy.
    let mut with_literals = p.clone();
    with_literals.extend_from_slice(b"xyz");
    assert_eq!(decode_after(&p, b"\x03\x04xyz", 6), Some(repeated(&with_literals, 5, 3)));
}

fn medium_copy_packet_fields() {
    let p = sample(16384);
    // Offset 16384, length 67.
    assert_eq!(decode_after(&p, &[0xBF, 0x3F, 0xFF], 67), Some(repeated(&p, 16384, 67)));
    // Offset 259, length 4, two attached literals.
    let mut with_literals = p.clone();
    with_literals.extend_from_slice(b"hi");
    assert_eq!(decode_after(&p, b"\x80\x81\x02hi", 6), Some(repeated(&with_literals, 259, 4)));
}

fn long_copy_packet_fields() {
    let p = sample(131072);
    // Offset 131072, length 1028.
    assert_eq!(decode_after(&p, &[0xDC, 0xFF, 0xFF, 0xFF], 1028), Some(repeated(&p, 131072, 1028)));
    // Offset 258, length 262, one attached literal.
    let mut with_literals = p.clone();
    with_literals.push(b'!');
    assert_eq!(decode_after(&p, b"\xc5\x01\x01\x01!", 263), Some(repeated(&with_literals, 258, 262)));
    // The largest offset with one byte too little before it.
    assert_eq!(decode_after(&p[..131068], &[0xD0, 0xFF, 0xFF, 0x00], 5), None);
}

fn overlapping_copies() {
    // Offset 1, 2, 3 and 4 with length 7 after the literals "abcd".
    assert_eq!(decode_after(b"abcd", &[0x10, 0x00], 7), Some(b"abcdddddddd".to_vec()));
    assert_eq!(decode_after(b"abcd", &[0x10, 0x01], 7), Some(b"abcdcdcdcdc".to_vec()));
    assert_eq!(decode_after(b"abcd", &[0x10, 0x02], 7), Some(b"abcdbcdbcdb".to_vec()));
    assert_eq!(decode_after(b"abcd", &[0x10, 0x03], 7), Some(b"abcdabcdabc".to_vec()));
}

fn offset_beyond_produced_output() {
    assert_eq!(decode_qfs(&stream(3, &[0x00, 0x00, 0xFC])), None);
    // The attached literals count towards what a copy may reach.
    assert_eq!(decode_qfs(&stream(5, b"\x02\x01ab\xfc")), Some(b"ababa".to_vec()));
    assert_eq!(decode_qfs(&stream(5, b"\x02\x02ab\xfc")), None);
}

fn declared_size_must_match() {
    // Too small for a literal run, a copy and the terminal literals.
    assert_eq!(decode_qfs(&stream(3, b"\xe0abcd\xfc")), None);
    assert_eq!(decode_qfs(&stream(6, b"\xe0abcd\x00\x00\xfc")), None);
    assert_eq!(decode_qfs(&stream(2, b"\xffabc")), None);
    // Too large.
    assert_eq!(decode_qfs(&stream(5, b"\xe0abcd\xfc")), None);
    assert_eq!(decode_qfs(&stream(0xFF_FFFF, b"\xfc")), None);
    assert_eq!(decode_qfs(&stream(0x01_0000, b"\xfc")), None);
}

fn truncated_streams() {
    // Literal run, short, medium, long and terminal packets.
    let whole = stream(20, b"\xe0abcd\x01\x00X\x80\x40\x02Y\xc1\x00\x03\x00Z\xfdW");
    assert_eq!(decode_qfs(&whole), Some(b"abcdXXXXYXXYXZXYXZXW".to_vec()));
    for cut in 0..whole.len() {
        assert_eq!(decode_qfs(&whole[..cut]), None, "cut at {cut}");
    }
}

fn failure_leaves_no_state() {
    let good = stream(4, b"\xe0abcd\xfc");
    assert_eq!(decode_qfs(&good), Some(b"abcd".to_vec()));
    assert_eq!(decode_qfs(&good[..good.len() - 1]), None);
    assert_eq!(decode_qfs(&good), Some(b"abcd".to_vec()));
}
