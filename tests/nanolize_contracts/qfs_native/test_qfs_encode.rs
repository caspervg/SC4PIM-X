use sc4pimx_qfs::{decode_qfs, encode_qfs};

pub fn tests() -> Vec<(&'static str, fn())> {
    vec![
        ("tiny_inputs", tiny_inputs),
        ("repetitive_inputs", repetitive_inputs),
        ("literal_run_boundaries", literal_run_boundaries),
        ("copy_length_picks_packet_form", copy_length_picks_packet_form),
        ("offset_limits_for_short_matches", offset_limits_for_short_matches),
        ("largest_offset", largest_offset),
        ("largest_copy_length", largest_copy_length),
        ("largest_input_and_one_more", largest_input_and_one_more),
    ]
}

fn check(input: &[u8], expected: &[u8]) {
    assert_eq!(encode_qfs(input).as_deref(), Some(expected), "input length {}", input.len());
}

fn fnv(data: &[u8]) -> u64 {
    data.iter().fold(0xcbf2_9ce4_8422_2325, |h, &b| (h ^ b as u64).wrapping_mul(0x100_0000_01b3))
}

/// Encodes and compares length, digest and last bytes with the Python codec's output.
fn pinned(input: &[u8], len: usize, digest: u64, tail: &[u8]) {
    let out = encode_qfs(input).expect("encode");
    assert!(out.ends_with(tail), "tail of {:?}", &out[out.len().saturating_sub(16)..]);
    assert_eq!(out.len(), len);
    assert_eq!(fnv(&out), digest);
    assert_eq!(decode_qfs(&out).as_deref(), Some(input));
}

fn counting(n: usize) -> Vec<u8> {
    (0..n).map(|i| i as u8).collect()
}

/// The first `n` bytes of a marker, zeros, and the same bytes again `distance` further on.
fn at(distance: usize, n: usize) -> Vec<u8> {
    let marker: Vec<u8> = (1..=n as u8).collect();
    let mut data = marker.clone();
    data.resize(distance, 0);
    data.extend_from_slice(&marker);
    data
}

fn tiny_inputs() {
    check(b"", b"\x10\xfb\x00\x00\x00\xfc");
    check(b"a", b"\x10\xfb\x00\x00\x01\xfda");
    check(b"ab", b"\x10\xfb\x00\x00\x02\xfeab");
    check(b"abc", b"\x10\xfb\x00\x00\x03\xffabc");
    check(b"abcd", b"\x10\xfb\x00\x00\x04\xe0abcd\xfc");
    check(b"abcde", b"\x10\xfb\x00\x00\x05\xe0abcd\xfde");
}

fn repetitive_inputs() {
    check(b"aaaa", b"\x10\xfb\x00\x00\x04\x01\x00a\xfc");
    check(b"aaaaaaaa", b"\x10\xfb\x00\x00\x08\x11\x00a\xfc");
    check(b"abcabcabc", b"\x10\xfb\x00\x00\x09\x0f\x02abc\xfc");
    check(&[b'a'; 40], b"\x10\xfb\x00\x00\x28\xa3\x40\x00a\xfc");
}

fn literal_run_boundaries() {
    let header = |n: usize| vec![0x10, 0xFB, 0, 0, n as u8];
    for (n, terminal) in [(112, 0), (113, 1), (115, 3)] {
        let data = counting(n);
        let mut expected = header(n);
        expected.push(0xFB);
        expected.extend_from_slice(&data[..112]);
        expected.push(0xFC + terminal);
        expected.extend_from_slice(&data[112..]);
        check(&data, &expected);
    }
    for (n, terminal) in [(116, 0), (117, 1)] {
        let data = counting(n);
        let mut expected = header(n);
        expected.push(0xFB);
        expected.extend_from_slice(&data[..112]);
        expected.push(0xE0);
        expected.extend_from_slice(&data[112..116]);
        expected.push(0xFC + terminal);
        expected.extend_from_slice(&data[116..]);
        check(&data, &expected);
    }
}

fn copy_length_picks_packet_form() {
    // 100 distinct bytes, then the first `len` of them again.
    let case = |len: usize| {
        let mut data = counting(100);
        data.extend(counting(len));
        data
    };
    pinned(&case(10), 109, 0x6c8416380f8ef34d, &[0x1C, 0x63, 0xFC]);
    pinned(&case(11), 110, 0xfdfec19e397b245f, &[0x87, 0x00, 0x63, 0xFC]);
    pinned(&case(67), 110, 0xdfabb98f90d61a9f, &[0xBF, 0x00, 0x63, 0xFC]);
    pinned(&case(68), 111, 0x5ba36000e3acb4ae, &[0xC0, 0x00, 0x63, 0x3F, 0xFC]);
}

fn offset_limits_for_short_matches() {
    // Three bytes are copied from 1024 back and written as literals from 1025 back.
    pinned(&at(1024, 3), 17, 0xa3e0469e00cba05, &[0x60, 0xFF, 0xFC]);
    pinned(&at(1025, 3), 18, 0x9c1725c1e8bac333, &[0xFF, 1, 2, 3]);
    pinned(&at(1025, 4), 19, 0xce4044c69058f6ff, &[0x80, 0x04, 0x00, 0xFC]);
    // Four bytes reach 16384 back, five are needed beyond that.
    pinned(&at(16384, 4), 79, 0xdc2165b1e67064c4, &[0x80, 0x3F, 0xFF, 0xFC]);
    pinned(&at(16385, 4), 81, 0xcc3ee0c7405e0a7a, &[0xE0, 1, 2, 3, 4, 0xFC]);
    pinned(&at(16385, 5), 81, 0x1804fc22007de98a, &[0xC0, 0x40, 0x00, 0x00, 0xFC]);
    // The same offsets change the form that a longer match takes.
    pinned(&at(1024, 10), 24, 0x9c30170561258e6, &[0x7C, 0xFF, 0xFC]);
    pinned(&at(1025, 10), 25, 0x517ed396d45bec2b, &[0x86, 0x04, 0x00, 0xFC]);
    pinned(&at(16384, 12), 87, 0x17910389edd8126e, &[0x88, 0x3F, 0xFF, 0xFC]);
    pinned(&at(16385, 12), 88, 0x841045130080cdab, &[0xC0, 0x40, 0x00, 0x07, 0xFC]);
}

fn largest_offset() {
    pinned(&at(131072, 5), 529, 0xd3ed93577ab2a2dc, &[0xD0, 0xFF, 0xFF, 0x00, 0xFC]);
    pinned(&at(131073, 5), 531, 0x6f7d4cf879b0070e, &[0xE0, 1, 2, 3, 4, 0xFD, 5]);
}

fn largest_copy_length() {
    check(&[0; 1029], b"\x10\xfb\x00\x04\x05\xcd\x00\x00\xff\x00\xfc");
    check(&[0; 1030], b"\x10\xfb\x00\x04\x06\xcd\x00\x00\xff\x00\xfd\x00");
    check(&[0; 1032], b"\x10\xfb\x00\x04\x08\xcd\x00\x00\xff\x00\x00\x00\xfc");
}

fn largest_input_and_one_more() {
    let mut data = vec![0u8; 0xFF_FFFF];
    let out = encode_qfs(&data).expect("the largest size fits the header");
    assert_eq!(&out[..5], &[0x10, 0xFB, 0xFF, 0xFF, 0xFF]);
    assert_eq!(out.len(), 65291);
    assert_eq!(fnv(&out), 0xcc3b64be4fc7829d);
    assert!(decode_qfs(&out).is_some_and(|d| d == data));
    data.push(0);
    assert!(encode_qfs(&data).is_none());
    check(b"a", b"\x10\xfb\x00\x00\x01\xfda");
}
