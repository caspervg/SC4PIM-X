use sc4pimx_qfs::{decode_qfs, encode_qfs, is_qfs_compressed_bytes};

pub fn scenarios() -> Vec<(&'static str, fn() -> String)> {
    vec![
        ("magic_all_two_byte_prefixes", magic_all_two_byte_prefixes),
        ("encode_periodic_lengths_0_to_40", encode_periodic_lengths_0_to_40),
        ("encode_small_alphabets", encode_small_alphabets),
        ("encode_periods_around_offset_limits", encode_periods_around_offset_limits),
        ("decode_single_byte_changes", decode_single_byte_changes),
        ("decode_extended_single_byte_changes", decode_extended_single_byte_changes),
        ("decode_every_prefix", decode_every_prefix),
        ("decode_each_control_byte", decode_each_control_byte),
    ]
}

fn hex(data: &[u8]) -> String {
    data.iter().map(|b| format!("{b:02x}")).collect()
}

fn fnv(data: &[u8]) -> u64 {
    data.iter().fold(0xcbf2_9ce4_8422_2325, |h, &b| (h ^ b as u64).wrapping_mul(0x100_0000_01b3))
}

fn shown(result: Option<Vec<u8>>) -> String {
    match result {
        None => "none".to_string(),
        Some(d) if d.len() <= 48 => hex(&d),
        Some(d) => format!("len={} fnv={:016x}", d.len(), fnv(&d)),
    }
}

fn noise(n: usize, mut s: u32) -> Vec<u8> {
    (0..n)
        .map(|_| {
            s ^= s << 13;
            s ^= s >> 17;
            s ^= s << 5;
            (s >> 24) as u8
        })
        .collect()
}

fn encoded_line(label: String, data: &[u8]) -> String {
    let out = encode_qfs(data);
    let back = out.as_deref().and_then(decode_qfs);
    format!("{label}: {} round_trip={}\n", shown(out), back.as_deref() == Some(data))
}

fn magic_all_two_byte_prefixes() -> String {
    let mut text = String::new();
    for a in 0..=255u8 {
        for b in 0..=255u8 {
            if is_qfs_compressed_bytes(&[a, b]) {
                text += &format!("{a:02x}{b:02x}\n");
            }
        }
    }
    text
}

fn encode_periodic_lengths_0_to_40() -> String {
    let mut text = String::new();
    for period in [1usize, 2, 3, 5] {
        for n in 0..=40usize {
            let data: Vec<u8> = (0..n).map(|i| b'a' + (i % period) as u8).collect();
            text += &encoded_line(format!("p{period} n{n}"), &data);
        }
    }
    text
}

fn encode_small_alphabets() -> String {
    let mut text = String::new();
    for mask in [1u8, 3, 7, 15, 63] {
        for n in [17usize, 40, 1000, 5000, 70000] {
            let data: Vec<u8> = noise(n, 1234 + n as u32).iter().map(|b| b & mask).collect();
            text += &encoded_line(format!("mask{mask} n{n}"), &data);
        }
    }
    text
}

fn encode_periods_around_offset_limits() -> String {
    let mut text = String::new();
    for period in [1023usize, 1024, 1025, 16383, 16384, 16385, 131071, 131072, 131073] {
        let block = noise(period, 77);
        let data: Vec<u8> = (0..period + 3000).map(|i| block[i % period]).collect();
        text += &encoded_line(format!("period{period}"), &data);
    }
    text
}

/// A valid stream with every packet class.
const PACKETS: &[u8] = b"\x10\xfb\x00\x00\x14\xe0abcd\x01\x00X\x80\x40\x02Y\xc1\x00\x03\x00Z\xfdW";

fn changes(whole: &[u8]) -> String {
    let mut text = format!("unchanged: {}\n", shown(decode_qfs(whole)));
    for at in 0..whole.len() {
        for value in [0x00u8, 0x01, 0x03, 0x11, 0x7f, 0x80, 0xbf, 0xc0, 0xdf, 0xe0, 0xfc, 0xff] {
            let mut s = whole.to_vec();
            s[at] = value;
            text += &format!("{at}={value:02x}: {}\n", shown(decode_qfs(&s)));
        }
    }
    text
}

fn decode_single_byte_changes() -> String {
    changes(PACKETS)
}

fn decode_extended_single_byte_changes() -> String {
    let mut s = PACKETS[..5].to_vec();
    s[0] = 0x11;
    s.extend_from_slice(b"\x00\x00\x00");
    s.extend_from_slice(&PACKETS[5..]);
    changes(&s)
}

fn decode_every_prefix() -> String {
    let mut text = String::new();
    for cut in 0..=PACKETS.len() {
        text += &format!("{cut}: {}\n", shown(decode_qfs(&PACKETS[..cut])));
    }
    text
}

fn decode_each_control_byte() -> String {
    // 112 literals, the control byte under test, then bytes that serve as its operands.
    let mut text = String::new();
    for c0 in 0..=255u8 {
        let mut s = vec![0x10, 0xFB, 0, 0, 0, 0xFB];
        s.extend((0..112u8).map(|i| i.wrapping_mul(7)));
        s.push(c0);
        s.extend_from_slice(&[0x00, 0x05, 0x02]);
        if c0 >= 0xE0 {
            s.extend((0..112u8).map(|i| i.wrapping_add(1)));
        }
        s.push(0xFC);
        // Find the declared size at which the stream is valid, if any.
        let mut found = "none".to_string();
        for size in 112..1400usize {
            s[3] = (size >> 8) as u8;
            s[4] = size as u8;
            if let Some(out) = decode_qfs(&s) {
                found = format!("size={size} fnv={:016x}", fnv(&out));
                break;
            }
        }
        text += &format!("{c0:02x}: {found}\n");
    }
    text
}
