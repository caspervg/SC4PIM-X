use crate::{decode_qfs, is_qfs_compressed_bytes};

const BGRA8888: u8 = 0x7D;
const BGR888: u8 = 0x7F;
const ARGB4444: u8 = 0x6D;
const RGB565: u8 = 0x78;
const ARGB1555: u8 = 0x7E;
const DXT1: u8 = 0x60;
const DXT3: u8 = 0x61;
const DXT5: u8 = 0x62;

/// `rgb` (3 bytes per pixel) and `alpha` (1) hold `num_layers` images of `width` x `height`, one after another.
pub struct DecodedFsh {
    pub num_layers: usize,
    pub true_alpha: bool,
    pub rgb: Vec<u8>,
    pub alpha: Vec<u8>,
    pub width: usize,
    pub height: usize,
}

fn le32(data: &[u8], at: usize) -> usize {
    u32::from_le_bytes(*data[at..].first_chunk().unwrap()) as usize
}

/// Widens the low `bits` bits of `value` to 8 bits.
fn widen(value: u16, bits: u32) -> u8 {
    let high = (value as u8) << (8 - bits);
    high | high >> bits
}

fn mix(a: u8, b: u8, wa: u16, wb: u16) -> u8 {
    ((wa * u16::from(a) + wb * u16::from(b)) / (wa + wb)) as u8
}

fn unpack<const N: usize>(src: &[u8], rgb: &mut [u8], alpha: &mut [u8], rgba: impl Fn([u8; N]) -> [u8; 4]) {
    for ((pixel, color), opacity) in src.chunks_exact(N).zip(rgb.chunks_exact_mut(3)).zip(alpha) {
        let [r, g, b, a] = rgba(pixel.try_into().unwrap());
        color.copy_from_slice(&[r, g, b]);
        *opacity = a;
    }
}

fn unpack_dxt(code: u8, width: usize, src: &[u8], rgb: &mut [u8], alpha: &mut [u8]) {
    let across = width / 4;
    for (index, block) in src.chunks_exact(if code == DXT1 { 8 } else { 16 }).enumerate() {
        let colors = &block[block.len() - 8..];
        let ends = [0, 2].map(|at| u16::from_le_bytes([colors[at], colors[at + 1]]));
        let [p, q] = ends.map(|v| [widen(v >> 11, 5), widen(v >> 5, 6), widen(v, 5)]);
        let blend = |wp, wq| {
            let [r, g, b] = std::array::from_fn(|i| mix(p[i], q[i], wp, wq));
            [r, g, b, 255]
        };
        let palette = if code == DXT1 && ends[0] <= ends[1] {
            [blend(1, 0), blend(0, 1), blend(1, 1), [0; 4]]
        } else {
            [blend(1, 0), blend(0, 1), blend(2, 1), blend(1, 2)]
        };
        let selectors = le32(colors, 4);

        // DXT3: 4 bits of alpha per texel. DXT5: two endpoints, then 3-bit indices.
        let bits = u64::from_le_bytes(*block.first_chunk().unwrap());
        let mut levels = [0, 0, 0, 0, 0, 0, 0, 255];
        if code == DXT5 {
            let [a, b] = [block[0], block[1]];
            let steps = if a > b { 7 } else { 5 };
            levels[..2].copy_from_slice(&[a, b]);
            for i in 1..steps {
                levels[usize::from(i) + 1] = mix(a, b, steps - i, i);
            }
        }

        for texel in 0..16 {
            let at = (index / across * 4 + texel / 4) * width + index % across * 4 + texel % 4;
            let [r, g, b, a] = palette[selectors >> (2 * texel) & 3];
            rgb[3 * at..3 * at + 3].copy_from_slice(&[r, g, b]);
            alpha[at] = match code {
                DXT3 => (bits >> (4 * texel) & 15) as u8 * 17,
                DXT5 => levels[(bits >> (16 + 3 * texel) & 7) as usize],
                _ => a,
            };
        }
    }
}

/// Decodes the first mip level of each leading entry that matches the first one's size.
pub fn decode_fsh_bytes(buffer: &[u8]) -> Result<DecodedFsh, &'static str> {
    const PAST_END: &str = "Read past end of buffer";
    let unpacked;
    let mut file = buffer;
    if buffer.len() >= 16 && is_qfs_compressed_bytes(buffer) {
        unpacked = decode_qfs(buffer).ok_or("Invalid QFS stream")?;
        file = &unpacked;
    }
    if file.len() < 16 {
        return Err("Buffer too small for FSH header");
    }
    if !matches!(&file[..4], b"SHPI" | b"G264" | b"G266" | b"G354") {
        return Err("Invalid FSH header");
    }
    let entries = le32(file, 8);
    if entries == 0 {
        return Err("FSH file contains no entries");
    }
    let directory_end = entries.checked_mul(8).and_then(|bytes| bytes.checked_add(16));
    if directory_end.ok_or("FSH directory overflow")? > file.len() {
        return Err(PAST_END);
    }

    let (mut width, mut height) = (0, 0);
    let mut layers = Vec::new();
    for i in 0..entries {
        let start = le32(file, 20 + 8 * i);
        let end = if i + 1 < entries { le32(file, 28 + 8 * i) } else { file.len() };
        if start >= end || end > file.len() {
            return Err("Invalid FSH directory offsets");
        }
        let entry = &file[start..end];
        if entry.len() < 16 {
            return Err(PAST_END);
        }
        let code = entry[0] & 0x7F;
        let [w, h] = [4, 6].map(|at| usize::from(u16::from_le_bytes([entry[at], entry[at + 1]])));
        if w == 0 || h == 0 {
            return Err("Invalid bitmap dimensions");
        }
        if matches!(code, DXT1 | DXT3) && (w % 4 != 0 || h % 4 != 0) {
            continue;
        }
        let (side, bytes) = match code {
            BGRA8888 => (1, 4),
            BGR888 => (1, 3),
            ARGB4444 | RGB565 | ARGB1555 => (1, 2),
            DXT1 => (4, 8),
            DXT3 | DXT5 => (4, 16),
            _ => return Err("Unsupported format code"),
        };
        let size = w.div_ceil(side).saturating_mul(h.div_ceil(side)).saturating_mul(bytes);
        let data = entry.get(16..size.saturating_add(16)).ok_or(PAST_END)?;
        if layers.is_empty() {
            (width, height) = (w, h);
        } else if (w, h) != (width, height) {
            break;
        }
        layers.push((code, data));
    }
    if layers.is_empty() {
        return Err("FSH entry contains no bitmaps");
    }

    let pixels = width * height;
    let mut rgb = vec![0; layers.len() * pixels * 3];
    let mut alpha = vec![0; layers.len() * pixels];
    let outputs = rgb.chunks_exact_mut(pixels * 3).zip(alpha.chunks_exact_mut(pixels));
    for (&(code, src), (rgb, alpha)) in layers.iter().zip(outputs) {
        match code {
            BGRA8888 => unpack(src, rgb, alpha, |[b, g, r, a]| [r, g, b, a]),
            BGR888 => unpack(src, rgb, alpha, |[b, g, r]| [r, g, b, 255]),
            ARGB4444 => unpack(src, rgb, alpha, |pixel| {
                let v = u16::from_le_bytes(pixel);
                [v >> 8, v >> 4, v, v >> 12].map(|nibble| (nibble & 15) as u8 * 17)
            }),
            RGB565 => unpack(src, rgb, alpha, |pixel| {
                let v = u16::from_le_bytes(pixel);
                [widen(v >> 11, 5), widen(v >> 5, 6), widen(v, 5), 255]
            }),
            ARGB1555 => unpack(src, rgb, alpha, |pixel| {
                let v = u16::from_le_bytes(pixel);
                [widen(v >> 10, 5), widen(v >> 5, 5), widen(v, 5), (v >> 15) as u8 * 255]
            }),
            // Only DXT5 can still have other sizes here.
            _ if width % 4 != 0 || height % 4 != 0 => return Err("DXT dimensions must be multiple of 4"),
            _ => unpack_dxt(code, width, src, rgb, alpha),
        }
    }

    Ok(DecodedFsh {
        num_layers: layers.len(),
        true_alpha: alpha.iter().fold(255, |all, &a| all & a) != 255,
        rgb,
        alpha,
        width,
        height,
    })
}
