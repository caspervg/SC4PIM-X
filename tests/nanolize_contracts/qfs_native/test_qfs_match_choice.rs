use sc4pimx_qfs::{decode_qfs, encode_qfs};

pub fn tests() -> Vec<(&'static str, fn())> {
    vec![
        ("equal_matches_take_nearest", equal_matches_take_nearest),
        ("equal_score_takes_longer", equal_score_takes_longer),
        ("better_score_beats_nearness", better_score_beats_nearness),
        ("search_stops_after_96_candidates", search_stops_after_96_candidates),
        ("only_last_64_matched_positions_are_indexed", only_last_64_matched_positions_are_indexed),
        ("match_of_256_ends_the_search", match_of_256_ends_the_search),
        ("mixed_content_matches_python", mixed_content_matches_python),
        ("same_input_twice_around_another", same_input_twice_around_another),
    ]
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

/// A fixed xorshift byte sequence.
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

fn equal_matches_take_nearest() {
    pinned(b"WXYZ1WXYZ2WXYZ3", 18, 0x415da4588b064e12, &[0x05, 0x04, b'2', 0xFD, b'3']);
}

fn equal_score_takes_longer() {
    // Ten bytes nearby and eleven bytes more than 1024 back save the same.
    let p: Vec<u8> = (100..111).collect();
    let mut data = p.clone();
    data.push(0xF0);
    data.extend(vec![0u8; 1100]);
    data.extend_from_slice(&p[..10]);
    data.push(0xF1);
    data.extend_from_slice(&p);
    pinned(&data, 35, 0x534c4026de664f5e, &[0x87, 0x44, 0x62, 0xF1, 0xFC]);
}

fn better_score_beats_nearness() {
    pinned(b"ABCDEF\xf0ABCDE\xf1ABCDEF", 19, 0x759d0da3195bb52b, &[0x0D, 0x0C, 0xF1, 0xFC]);
}

fn search_stops_after_96_candidates() {
    // "ABCDEFGH", `k` other places that start with "ABC", then "ABCDEFGH" again.
    let chain = |k: u8| {
        let mut data = b"ABCDEFGH".to_vec();
        for i in 0..k {
            data.extend_from_slice(&[b'A', b'B', b'C', 0x80 + i]);
        }
        data.extend_from_slice(b"ABCDEFGH");
        data
    };
    pinned(&chain(95), 302, 0xea52031eb4360870, &[0x35, 0x83, 0xDE, 0xFC]);
    pinned(&chain(96), 307, 0xa933aa270e451180, &[0x28, 0x87, 0xFC]);
}

fn only_last_64_matched_positions_are_indexed() {
    // A block of 100 bytes twice, then ten bytes of it from the given place.
    let case = |from: usize| {
        let block: Vec<u8> = (1..=100).collect();
        let mut data = [block.clone(), block.clone()].concat();
        data.push(0xEE);
        data.extend_from_slice(&block[from..from + 10]);
        data
    };
    pinned(&case(35), 114, 0xd99bb7a374c519a9, &[0x1D, 0xA5, 0xEE, 0xFC]);
    pinned(&case(36), 114, 0xc5650a42382b9f6, &[0x1D, 0x40, 0xEE, 0xFC]);
    pinned(&case(5), 114, 0xcd1f49a1ba7111df, &[0x1D, 0xC3, 0xEE, 0xFC]);
}

fn match_of_256_ends_the_search() {
    // 400 bytes, a repeat of their start, then all 400 again.
    let block = noise(400, 1);
    let case = |n: usize| {
        let mut data = block.clone();
        data.push(0);
        data.extend_from_slice(&block[..n]);
        data.push(1);
        data.extend_from_slice(&block);
        data
    };
    pinned(&case(255), 420, 0x1acb6c9eadbee5e2, &[0xC1, 0x01, 0x90, 0xFA, 0x00, 0xC5, 0x02, 0x90, 0x8B, 0x01, 0xFC]);
    pinned(&case(256), 424, 0x2b3af882e1dae20f, &[0xC1, 0x01, 0x90, 0xFB, 0x00, 0xC1, 0x01, 0x00, 0xFB, 0x01, 0xC0, 0x02, 0x91, 0x8B, 0xFC]);
}

fn mixed_content() -> Vec<u8> {
    let words: [&[u8]; 8] = [b"lot", b"Config", b"Property", b"SC4", b"-", b"texture", b"\0\0\0\0", b"exemplar"];
    let r = noise(20000, 99);
    let mut out: Vec<u8> = Vec::new();
    for i in (0..6000).step_by(3) {
        let k = r[i] as usize;
        if k < 150 {
            out.extend_from_slice(words[k % 8]);
        } else if k < 200 {
            out.extend_from_slice(&r[i + 1..i + 1 + (r[i + 2] % 9) as usize]);
        } else if k < 240 && out.len() > 50 {
            let start = (r[i + 1] as usize * 256 + r[i + 2] as usize) % (out.len() - 40);
            let end = (start + 3 + k % 37).min(out.len());
            out.extend_from_within(start..end);
        } else {
            out.extend(std::iter::repeat(r[i + 1]).take(r[i + 2] as usize));
        }
    }
    out
}

fn mixed_content_matches_python() {
    let data = mixed_content();
    assert_eq!(data.len(), 30419);
    pinned(&data, 4891, 0x7c6d0032884a1391, &[0xD5, 0x42, 0x10, 0x06, 0xFC]);
    let low: Vec<u8> = noise(60000, 5).iter().map(|b| b & 3).collect();
    pinned(&low, 26204, 0xd079124803dd9447, &[0x83, 0x04, 0xEA, 0x00, 0x71, 0xFC]);
    pinned(&noise(3000, 11), 3033, 0x58a4077b5293c65e, &[0x91, 0x17, 0xD4, 0x01, 0x87, 0xFC]);
}

fn same_input_twice_around_another() {
    let first = encode_qfs(b"abcabcabc");
    assert!(encode_qfs(&mixed_content()).is_some());
    assert_eq!(encode_qfs(b"abcabcabc"), first);
    assert_eq!(first.as_deref(), Some(&b"\x10\xfb\x00\x00\x09\x0f\x02abc\xfc"[..]));
}
