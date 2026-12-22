use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

pub mod fsh;

const WINDOW: usize = 131_072;
const MAX_COPY: usize = 1_028;

pub fn is_qfs_compressed_bytes(data: &[u8]) -> bool {
    matches!(data, [0x10 | 0x11, 0xFB, ..])
}

fn take<const N: usize>(input: &mut &[u8]) -> Option<[usize; N]> {
    let (head, tail) = input.split_first_chunk::<N>()?;
    *input = tail;
    Some(head.map(usize::from))
}

pub fn decode_qfs(data: &[u8]) -> Option<Vec<u8>> {
    if data.len() < 5 || !is_qfs_compressed_bytes(data) {
        return None;
    }
    let size = u32::from_be_bytes([0, data[2], data[3], data[4]]) as usize;
    // Flag bit 0 means three extra header bytes.
    let mut input = data.get(if data[0] & 1 == 0 { 5 } else { 8 }..)?;
    let mut out = Vec::with_capacity(size);
    loop {
        let [c] = take(&mut input)?;
        let (literals, length, offset) = match c {
            0..=0x7F => {
                let [a] = take(&mut input)?;
                (c & 3, (c >> 2 & 7) + 3, ((c & 0x60) << 3) + a + 1)
            }
            0x80..=0xBF => {
                let [a, b] = take(&mut input)?;
                (a >> 6, (c & 0x3F) + 4, ((a & 0x3F) << 8) + b + 1)
            }
            0xC0..=0xDF => {
                let [a, b, d] = take(&mut input)?;
                (c & 3, ((c & 0x0C) << 6) + d + 5, ((c & 0x10) << 12) + (a << 8) + b + 1)
            }
            0xE0..=0xFB => (((c & 0x1F) << 2) + 4, 0, 0),
            _ => (c & 3, 0, 0),
        };
        let (literal, rest) = input.split_at_checked(literals)?;
        input = rest;
        if offset > out.len() + literals || out.len() + literals + length > size {
            return None;
        }
        out.extend_from_slice(literal);
        // An overlapping copy repeats with period `offset`, so each pass can double the chunk.
        let mut done = 0;
        while done < length {
            let from = out.len() - done - offset;
            let chunk = (length - done).min(offset + done);
            out.extend_from_within(from..from + chunk);
            done += chunk;
        }
        if c >= 0xFC {
            return (out.len() == size).then_some(out);
        }
    }
}

/// Bytes in the header of a copy packet.
fn cost(length: usize, offset: usize) -> usize {
    if length <= 10 && offset <= 1024 {
        2
    } else if length <= 67 && offset <= 16_384 {
        3
    } else {
        4
    }
}

/// Writes all whole groups of four as literal packets and returns the 0..=3 bytes left over.
fn literal_runs<'a>(out: &mut Vec<u8>, pending: &'a [u8]) -> &'a [u8] {
    let (runs, rest) = pending.split_at(pending.len() & !3);
    for run in runs.chunks(112) {
        out.push(0xE0 | ((run.len() - 4) / 4) as u8);
        out.extend_from_slice(run);
    }
    rest
}

/// Chain links are position + 1; 0 ends a chain.
struct Chains {
    head: Vec<u32>,
    prev: Vec<u32>,
}

impl Chains {
    fn slot(data: &[u8], pos: usize) -> usize {
        let [a, b, c] = [0, 1, 2].map(|i| usize::from(data[pos + i]));
        (a << 8 ^ b << 4 ^ c) & 0xFFFF
    }

    fn insert(&mut self, data: &[u8], pos: usize) {
        let slot = Self::slot(data, pos);
        self.prev[pos] = self.head[slot];
        self.head[slot] = pos as u32 + 1;
    }

    /// Returns (length, offset) of the best match, with length 0 if none saves space.
    fn best_match(&self, data: &[u8], pos: usize) -> (usize, usize) {
        let limit = (data.len() - pos).min(MAX_COPY);
        let floor = pos.saturating_sub(WINDOW);
        let mut link = self.head[Self::slot(data, pos)] as usize;
        let (mut best_length, mut best_offset, mut best_score) = (0, 0, 1);
        for _ in 0..96 {
            if link <= floor {
                break;
            }
            let at = link - 1;
            // Offsets only grow along a chain, so only a longer match can replace the best.
            if data[at + best_length] == data[pos + best_length] && data[at..at + 3] == data[pos..pos + 3] {
                let length = data[at..].iter().zip(&data[pos..pos + limit]).take_while(|(a, b)| a == b).count();
                let score = length.saturating_sub(cost(length, pos - at));
                if length > best_length && score >= best_score {
                    (best_length, best_offset, best_score) = (length, pos - at, score);
                    if length == limit || length >= 256 {
                        break;
                    }
                }
            }
            link = self.prev[at] as usize;
        }
        (best_length, best_offset)
    }
}

pub fn encode_qfs(data: &[u8]) -> Option<Vec<u8>> {
    let n = data.len();
    if n > 0x00FF_FFFF {
        return None;
    }
    let mut out = Vec::with_capacity(n.min(65_536) + 16);
    out.extend_from_slice(&[0x10, 0xFB, (n >> 16) as u8, (n >> 8) as u8, n as u8]);

    let mut chains = Chains { head: vec![0; 1 << 16], prev: vec![0; n] };
    let (mut pos, mut start) = (0, 0);
    while pos + 3 <= n {
        let (length, offset) = chains.best_match(data, pos);
        chains.insert(data, pos);
        if length == 0 {
            pos += 1;
            continue;
        }
        let literals = literal_runs(&mut out, &data[start..pos]);
        let (count, size, back) = (literals.len(), cost(length, offset), offset - 1);
        let header = match size {
            2 => [(back >> 8) << 5 | (length - 3) << 2 | count, back, 0, 0],
            3 => [0x80 | (length - 4), count << 6 | back >> 8, back, 0],
            _ => {
                let extra = length - 5;
                [0xC0 | count | (extra >> 8) << 2 | (back >> 16) << 4, back >> 8, back, extra]
            }
        };
        out.extend(header[..size].iter().map(|&byte| byte as u8));
        out.extend_from_slice(literals);

        // Only the last 64 positions covered by a match are indexed.
        let end = (pos + length).min(n - 2);
        for i in end.saturating_sub(64).max(pos + 1)..end {
            chains.insert(data, i);
        }
        pos += length;
        start = pos;
    }
    let rest = literal_runs(&mut out, &data[start..]);
    out.push(0xFC | rest.len() as u8);
    out.extend_from_slice(rest);
    Some(out)
}

#[pyfunction]
fn is_qfs_compressed(buffer: &[u8]) -> bool {
    is_qfs_compressed_bytes(buffer)
}

#[pyfunction]
fn decode<'py>(py: Python<'py>, buffer: &[u8]) -> Option<Bound<'py, PyBytes>> {
    py.detach(|| decode_qfs(buffer)).map(|out| PyBytes::new(py, &out))
}

#[pyfunction]
fn encode<'py>(py: Python<'py>, buffer: &[u8]) -> Option<Bound<'py, PyBytes>> {
    py.detach(|| encode_qfs(buffer)).map(|out| PyBytes::new(py, &out))
}

type FshTuple<'py> = (usize, bool, Bound<'py, PyBytes>, Bound<'py, PyBytes>, (usize, usize));

#[pyfunction]
fn decode_fsh<'py>(py: Python<'py>, buffer: &[u8]) -> PyResult<FshTuple<'py>> {
    let image = py.detach(|| fsh::decode_fsh_bytes(buffer)).map_err(PyValueError::new_err)?;
    Ok((
        image.num_layers,
        image.true_alpha,
        PyBytes::new(py, &image.rgb),
        PyBytes::new(py, &image.alpha),
        (image.width, image.height),
    ))
}

#[pymodule]
fn sc4pimx_qfs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(is_qfs_compressed, m)?)?;
    m.add_function(wrap_pyfunction!(decode, m)?)?;
    m.add_function(wrap_pyfunction!(encode, m)?)?;
    m.add_function(wrap_pyfunction!(decode_fsh, m)?)
}
