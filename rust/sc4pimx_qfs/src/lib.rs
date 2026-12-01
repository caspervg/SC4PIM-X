//! Native Rust QFS / EA RefPack codec for SimCity 4 DBPF entries.
//!
//! Matches ``src/sc4pimx/QFS.py`` bit-for-bit on packet semantics and error
//! handling (malformed streams return ``None`` rather than panicking), while
//! releasing the Python GIL during decode and encode.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

mod fsh;

const MAGIC0: u8 = 0x10;
const MAGIC1: u8 = 0xFB;
const MAGIC: u16 = ((MAGIC0 as u16) << 8) | (MAGIC1 as u16);
const MAX_SIZE: usize = 0x00FF_FFFF;
const MAX_OFFSET: usize = 131_072;
const MAX_COPY: usize = 1_028;
const MIN_MATCH: usize = 3;

const HASH_BITS: usize = 16;
const HASH_SIZE: usize = 1 << HASH_BITS;
const HASH_MASK: usize = HASH_SIZE - 1;
const MAX_CHAIN: usize = 96;
const NICE_MATCH: usize = 256;
const MATCH_INSERT_LIMIT: usize = 64;

#[inline]
pub fn is_qfs_compressed_bytes(data: &[u8]) -> bool {
    data.len() >= 2 && ((((data[0] & 0xFE) as u16) << 8) | (data[1] as u16)) == MAGIC
}

pub fn decode_qfs(data: &[u8]) -> Option<Vec<u8>> {
    let n = data.len();
    if n < 5 || !is_qfs_compressed_bytes(data) {
        return None;
    }

    let size = ((data[2] as usize) << 16) | ((data[3] as usize) << 8) | (data[4] as usize);
    let mut p = if (data[0] & 0x01) != 0 { 8 } else { 5 };
    if p > n {
        return None;
    }

    let mut out = vec![0u8; size];
    let mut out_pos: usize = 0;

    loop {
        if p >= n {
            return None;
        }
        let c0 = data[p];
        p += 1;

        if c0 >= 0xFC {
            let num_literal = (c0 & 0x03) as usize;
            if p + num_literal > n || out_pos + num_literal > size {
                return None;
            }
            if num_literal > 0 {
                out[out_pos..out_pos + num_literal].copy_from_slice(&data[p..p + num_literal]);
                out_pos += num_literal;
            }
            return if out_pos == size { Some(out) } else { None };
        }

        let (num_literal, copy_len, copy_offset): (usize, usize, usize);
        if c0 <= 0x7F {
            if p >= n {
                return None;
            }
            let c1 = data[p];
            p += 1;
            num_literal = (c0 & 0x03) as usize;
            copy_len = (((c0 >> 2) & 0x07) as usize) + 3;
            copy_offset = (((c0 & 0x60) as usize) << 3) + (c1 as usize) + 1;
        } else if c0 <= 0xBF {
            if p + 1 >= n {
                return None;
            }
            let c1 = data[p];
            let c2 = data[p + 1];
            p += 2;
            num_literal = ((c1 >> 6) & 0x03) as usize;
            copy_len = ((c0 & 0x3F) as usize) + 4;
            copy_offset = (((c1 & 0x3F) as usize) << 8) + (c2 as usize) + 1;
        } else if c0 <= 0xDF {
            if p + 2 >= n {
                return None;
            }
            let c1 = data[p];
            let c2 = data[p + 1];
            let c3 = data[p + 2];
            p += 3;
            num_literal = (c0 & 0x03) as usize;
            copy_len = (((c0 & 0x0C) as usize) << 6) + (c3 as usize) + 5;
            copy_offset = (((c0 & 0x10) as usize) << 12) + ((c1 as usize) << 8) + (c2 as usize) + 1;
        } else {
            let lit = (((c0 & 0x1F) as usize) << 2) + 4;
            if p + lit > n || out_pos + lit > size {
                return None;
            }
            out[out_pos..out_pos + lit].copy_from_slice(&data[p..p + lit]);
            p += lit;
            out_pos += lit;
            continue;
        }

        if p + num_literal > n {
            return None;
        }
        let packet_len = num_literal + copy_len;
        if copy_offset > out_pos + num_literal || out_pos + packet_len > size {
            return None;
        }

        if num_literal > 0 {
            out[out_pos..out_pos + num_literal].copy_from_slice(&data[p..p + num_literal]);
            p += num_literal;
            out_pos += num_literal;
        }

        let src = out_pos - copy_offset;
        if copy_offset >= copy_len {
            out.copy_within(src..src + copy_len, out_pos);
        } else if copy_offset == 1 {
            let b = out[src];
            out[out_pos..out_pos + copy_len].fill(b);
        } else {
            for i in 0..copy_len {
                out[out_pos + i] = out[src + i];
            }
        }
        out_pos += copy_len;
    }
}

#[inline]
fn hash3(b0: u8, b1: u8, b2: u8) -> usize {
    (((b0 as usize) << 8) ^ ((b1 as usize) << 4) ^ (b2 as usize)) & HASH_MASK
}

fn emit_literal_runs(out: &mut Vec<u8>, data: &[u8], start: usize, end: usize) {
    let mut pos = start;
    while pos < end {
        let chunk = (end - pos).min(112);
        out.push(0xE0 | (((chunk - 4) >> 2) as u8));
        out.extend_from_slice(&data[pos..pos + chunk]);
        pos += chunk;
    }
}

fn emit_pending_literals(out: &mut Vec<u8>, data: &[u8], start: usize, end: usize) -> usize {
    let literal_len = end - start;
    let attached = literal_len & 0x03;
    let flush_end = end - attached;
    emit_literal_runs(out, data, start, flush_end);
    flush_end
}

fn emit_final_literals(out: &mut Vec<u8>, data: &[u8], start: usize, end: usize) {
    let literal_len = end - start;
    let terminal = literal_len & 0x03;
    let flush_end = end - terminal;
    emit_literal_runs(out, data, start, flush_end);
    out.push(0xFC | (terminal as u8));
    if terminal > 0 {
        out.extend_from_slice(&data[flush_end..end]);
    }
}

fn emit_copy_packet(
    out: &mut Vec<u8>,
    data: &[u8],
    literal_start: usize,
    literal_count: usize,
    copy_len: usize,
    copy_offset: usize,
) {
    let offset = copy_offset - 1;
    if copy_offset <= 1024 && copy_len <= 10 {
        out.push((((offset >> 8) << 5) | ((copy_len - 3) << 2) | literal_count) as u8);
        out.push((offset & 0xFF) as u8);
    } else if copy_offset <= 16384 && copy_len <= 67 {
        out.push((0x80 | (copy_len - 4)) as u8);
        out.push(((literal_count << 6) | ((offset >> 8) & 0x3F)) as u8);
        out.push((offset & 0xFF) as u8);
    } else {
        let length = copy_len - 5;
        out.push((0xC0 | literal_count | ((length >> 8) << 2) | ((offset >> 16) << 4)) as u8);
        out.push(((offset >> 8) & 0xFF) as u8);
        out.push((offset & 0xFF) as u8);
        out.push((length & 0xFF) as u8);
    }
    if literal_count > 0 {
        out.extend_from_slice(&data[literal_start..literal_start + literal_count]);
    }
}

pub fn encode_qfs(data: &[u8]) -> Option<Vec<u8>> {
    let n = data.len();
    if n > MAX_SIZE {
        return None;
    }

    let mut out = Vec::with_capacity(n.min(65_536) + 16);
    out.extend_from_slice(&[
        MAGIC0,
        MAGIC1,
        ((n >> 16) & 0xFF) as u8,
        ((n >> 8) & 0xFF) as u8,
        (n & 0xFF) as u8,
    ]);

    if n == 0 {
        out.push(0xFC);
        return Some(out);
    }

    if n < MIN_MATCH {
        emit_final_literals(&mut out, data, 0, n);
        return Some(out);
    }

    let mut prev = vec![-1i32; n];
    let mut head = vec![-1i32; HASH_SIZE];
    let last_hash_pos = n - MIN_MATCH;

    let mut pos: usize = 0;
    let mut literal_start: usize = 0;

    while pos <= last_hash_pos {
        let b0 = data[pos];
        let b1 = data[pos + 1];
        let b2 = data[pos + 2];
        let h = hash3(b0, b1, b2);
        let mut candidate = head[h];

        let mut best_len: usize = 0;
        let mut best_offset: usize = 0;

        if candidate >= 0 {
            let max_len = (n - pos).min(MAX_COPY);
            if max_len >= MIN_MATCH {
                let min_candidate = pos.saturating_sub(MAX_OFFSET) as i32;
                let mut best_score: isize = 0;
                let mut steps = MAX_CHAIN;

                while candidate >= min_candidate && steps > 0 {
                    steps -= 1;
                    let c = candidate as usize;
                    if data[c] == b0 && data[c + 1] == b1 && data[c + 2] == b2 {
                        let offset = pos - c;
                        let min_len = if offset <= 1024 {
                            3
                        } else if offset <= 16384 {
                            4
                        } else {
                            5
                        };
                        if max_len >= min_len {
                            let mut length = MIN_MATCH;
                            while length < max_len && data[c + length] == data[pos + length] {
                                length += 1;
                            }
                            if length >= min_len {
                                let score = if length <= 10 && offset <= 1024 {
                                    (length as isize) - 2
                                } else if length <= 67 && offset <= 16384 {
                                    (length as isize) - 3
                                } else {
                                    (length as isize) - 4
                                };
                                if score > best_score || (score == best_score && length > best_len) {
                                    best_len = length;
                                    best_offset = offset;
                                    best_score = score;
                                    if length == max_len || length >= NICE_MATCH {
                                        break;
                                    }
                                }
                            }
                        }
                    }
                    candidate = prev[c];
                }
            }
        }

        if best_len > 0 {
            literal_start = emit_pending_literals(&mut out, data, literal_start, pos);
            let literal_count = pos - literal_start;
            emit_copy_packet(&mut out, data, literal_start, literal_count, best_len, best_offset);

            prev[pos] = head[h];
            head[h] = pos as i32;
            let insert_end = (pos + best_len).min(last_hash_pos + 1);
            if insert_end > pos + 1 {
                let insert_start = insert_end.saturating_sub(MATCH_INSERT_LIMIT).max(pos + 1);
                for insert_pos in insert_start..insert_end {
                    let hh = hash3(data[insert_pos], data[insert_pos + 1], data[insert_pos + 2]);
                    prev[insert_pos] = head[hh];
                    head[hh] = insert_pos as i32;
                }
            }

            pos += best_len;
            literal_start = pos;
        } else {
            prev[pos] = head[h];
            head[h] = pos as i32;
            pos += 1;
        }
    }

    emit_final_literals(&mut out, data, literal_start, n);
    Some(out)
}

#[pyfunction]
fn is_qfs_compressed(buffer: &[u8]) -> bool {
    is_qfs_compressed_bytes(buffer)
}

#[pyfunction]
fn decode<'py>(py: Python<'py>, buffer: &[u8]) -> Option<Bound<'py, PyBytes>> {
    let result = py.allow_threads(|| decode_qfs(buffer));
    result.map(|bytes| PyBytes::new(py, &bytes))
}

#[pyfunction]
fn encode<'py>(py: Python<'py>, buffer: &[u8]) -> Option<Bound<'py, PyBytes>> {
    let result = py.allow_threads(|| encode_qfs(buffer));
    result.map(|bytes| PyBytes::new(py, &bytes))
}

#[pyfunction]
fn decode_fsh<'py>(
    py: Python<'py>,
    buffer: &[u8],
) -> PyResult<(usize, bool, Bound<'py, PyBytes>, Bound<'py, PyBytes>, (usize, usize))> {
    let decoded = py
        .allow_threads(|| fsh::decode_fsh_bytes(buffer))
        .map_err(PyValueError::new_err)?;
    Ok((
        decoded.num_layers,
        decoded.true_alpha,
        PyBytes::new(py, &decoded.rgb),
        PyBytes::new(py, &decoded.alpha),
        (decoded.width, decoded.height),
    ))
}

#[pymodule]
fn sc4pimx_qfs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(is_qfs_compressed, m)?)?;
    m.add_function(wrap_pyfunction!(decode, m)?)?;
    m.add_function(wrap_pyfunction!(encode, m)?)?;
    m.add_function(wrap_pyfunction!(decode_fsh, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_trip_boundaries() {
        let payloads: Vec<Vec<u8>> = vec![
            vec![],
            b"x".to_vec(),
            b"xy".to_vec(),
            b"xyz".to_vec(),
            b"wxyz".to_vec(),
            vec![b'A'; 2048],
            (0..1025).map(|i| ((i * 17) & 0xFF) as u8).collect(),
            b"0123456789ABCDEF".repeat(1025)[..16385].to_vec(),
            b"long-window-".repeat(12000)[..131073].to_vec(),
        ];
        for p in payloads {
            let enc = encode_qfs(&p).expect("encode");
            assert!(is_qfs_compressed_bytes(&enc));
            let dec = decode_qfs(&enc).expect("decode");
            assert_eq!(dec, p);
        }
    }

    #[test]
    fn malformed_returns_none() {
        let bad: &[&[u8]] = &[
            b"",
            b"\x10",
            b"\x10\xfa\x00\x00\x00\xfc",
            b"\x10\xfb\x00\x00\x01",
            b"\x10\xfb\x00\x00\x04\xe0abc",
            b"\x10\xfb\x00\x00\x04\x00\x00\xfc",
            b"\x10\xfb\x00\x00\x04\xfc",
            b"\x11\xfb\x00\x00\x00\x00\x00",
        ];
        for s in bad {
            assert!(decode_qfs(s).is_none());
        }
    }
}
