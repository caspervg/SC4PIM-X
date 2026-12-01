//! Native Rust FSH (Maxis Texture) decoder matching ``FSHReader.py`` + ``FSHConverter.py``.
//!
//! Decodes QFS-compressed or raw FSH files directly into concatenated RGB and
//! Alpha byte buffers in a single GIL-free pass without intermediate RGBA
//! transposes or NumPy allocations.

use crate::{decode_qfs, is_qfs_compressed_bytes};

const CODE_32BIT: u8 = 0x7D;
const CODE_24BIT: u8 = 0x7F;
const CODE_4444: u8 = 0x6D;
const CODE_0565: u8 = 0x78;
const CODE_1555: u8 = 0x7E;
const CODE_DXT1: u8 = 0x60;
const CODE_DXT3: u8 = 0x61;
const CODE_DXT5: u8 = 0x62;

pub struct DecodedFsh {
    pub num_layers: usize,
    pub true_alpha: bool,
    pub rgb: Vec<u8>,
    pub alpha: Vec<u8>,
    pub width: usize,
    pub height: usize,
}

#[inline]
fn read_u16_le(data: &[u8], off: usize) -> Option<u16> {
    let slice: [u8; 2] = data.get(off..off + 2)?.try_into().ok()?;
    Some(u16::from_le_bytes(slice))
}

#[inline]
fn read_u32_le(data: &[u8], off: usize) -> Option<u32> {
    let slice: [u8; 4] = data.get(off..off + 4)?.try_into().ok()?;
    Some(u32::from_le_bytes(slice))
}

#[inline]
fn expected_data_size(code: u8, width: usize, height: usize) -> usize {
    match code {
        CODE_32BIT => width.saturating_mul(height).saturating_mul(4),
        CODE_24BIT => width.saturating_mul(height).saturating_mul(3),
        CODE_4444 | CODE_0565 | CODE_1555 => width.saturating_mul(height).saturating_mul(2),
        CODE_DXT1 => ((width + 3) / 4).saturating_mul((height + 3) / 4).saturating_mul(8),
        CODE_DXT3 | CODE_DXT5 => ((width + 3) / 4).saturating_mul((height + 3) / 4).saturating_mul(16),
        _ => 0,
    }
}

#[inline]
fn expand_rgb565(c: u16) -> [u8; 3] {
    let r = ((c >> 11) & 0x1F) as u8;
    let g = ((c >> 5) & 0x3F) as u8;
    let b = (c & 0x1F) as u8;
    [(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)]
}

fn decode_bitmap_into(
    code: u8,
    width: usize,
    height: usize,
    src: &[u8],
    rgb_out: &mut [u8],
    alpha_out: &mut [u8],
) -> Result<bool, &'static str> {
    let mut has_alpha = false;
    let pixels = width * height;

    match code {
        CODE_32BIT => {
            for i in 0..pixels {
                let s = i * 4;
                let d = i * 3;
                rgb_out[d] = src[s + 2];
                rgb_out[d + 1] = src[s + 1];
                rgb_out[d + 2] = src[s];
                let a = src[s + 3];
                alpha_out[i] = a;
                if a < 255 {
                    has_alpha = true;
                }
            }
        }
        CODE_24BIT => {
            for i in 0..pixels {
                let s = i * 3;
                rgb_out[s] = src[s + 2];
                rgb_out[s + 1] = src[s + 1];
                rgb_out[s + 2] = src[s];
            }
            alpha_out.fill(255);
        }
        CODE_4444 => {
            for i in 0..pixels {
                let v = u16::from_le_bytes([src[i * 2], src[i * 2 + 1]]);
                let a = ((v >> 12) & 0xF) as u8;
                let r = ((v >> 8) & 0xF) as u8;
                let g = ((v >> 4) & 0xF) as u8;
                let b = (v & 0xF) as u8;
                let d = i * 3;
                rgb_out[d] = (r << 4) | r;
                rgb_out[d + 1] = (g << 4) | g;
                rgb_out[d + 2] = (b << 4) | b;
                let a8 = (a << 4) | a;
                alpha_out[i] = a8;
                if a8 < 255 {
                    has_alpha = true;
                }
            }
        }
        CODE_0565 => {
            for i in 0..pixels {
                let v = u16::from_le_bytes([src[i * 2], src[i * 2 + 1]]);
                let rgb = expand_rgb565(v);
                let d = i * 3;
                rgb_out[d] = rgb[0];
                rgb_out[d + 1] = rgb[1];
                rgb_out[d + 2] = rgb[2];
            }
            alpha_out.fill(255);
        }
        CODE_1555 => {
            for i in 0..pixels {
                let v = u16::from_le_bytes([src[i * 2], src[i * 2 + 1]]);
                let a = (v >> 15) & 1;
                let r = ((v >> 10) & 0x1F) as u8;
                let g = ((v >> 5) & 0x1F) as u8;
                let b = (v & 0x1F) as u8;
                let d = i * 3;
                rgb_out[d] = (r << 3) | (r >> 2);
                rgb_out[d + 1] = (g << 3) | (g >> 2);
                rgb_out[d + 2] = (b << 3) | (b >> 2);
                let a8 = if a == 1 { 255 } else { 0 };
                alpha_out[i] = a8;
                if a8 < 255 {
                    has_alpha = true;
                }
            }
        }
        CODE_DXT1 | CODE_DXT3 | CODE_DXT5 => {
            if width % 4 != 0 || height % 4 != 0 {
                return Err("DXT dimensions must be multiple of 4");
            }
            let bw = width / 4;
            let bh = height / 4;
            let block_size = if code == CODE_DXT1 { 8 } else { 16 };

            for by in 0..bh {
                for bx in 0..bw {
                    let b_idx = by * bw + bx;
                    let block = &src[b_idx * block_size..(b_idx + 1) * block_size];
                    let color_block = if code == CODE_DXT1 { block } else { &block[8..16] };

                    let c0 = u16::from_le_bytes([color_block[0], color_block[1]]);
                    let c1 = u16::from_le_bytes([color_block[2], color_block[3]]);
                    let codes = u32::from_le_bytes([
                        color_block[4],
                        color_block[5],
                        color_block[6],
                        color_block[7],
                    ]);

                    let rgb0 = expand_rgb565(c0);
                    let rgb1 = expand_rgb565(c1);
                    let four = code != CODE_DXT1 || c0 > c1;

                    let mut pal = [[0u8; 4]; 4];
                    pal[0] = [rgb0[0], rgb0[1], rgb0[2], 255];
                    pal[1] = [rgb1[0], rgb1[1], rgb1[2], 255];
                    if four {
                        pal[2] = [
                            ((2 * rgb0[0] as u32 + rgb1[0] as u32) / 3) as u8,
                            ((2 * rgb0[1] as u32 + rgb1[1] as u32) / 3) as u8,
                            ((2 * rgb0[2] as u32 + rgb1[2] as u32) / 3) as u8,
                            255,
                        ];
                        pal[3] = [
                            ((rgb0[0] as u32 + 2 * rgb1[0] as u32) / 3) as u8,
                            ((rgb0[1] as u32 + 2 * rgb1[1] as u32) / 3) as u8,
                            ((rgb0[2] as u32 + 2 * rgb1[2] as u32) / 3) as u8,
                            255,
                        ];
                    } else {
                        pal[2] = [
                            ((rgb0[0] as u32 + rgb1[0] as u32) / 2) as u8,
                            ((rgb0[1] as u32 + rgb1[1] as u32) / 2) as u8,
                            ((rgb0[2] as u32 + rgb1[2] as u32) / 2) as u8,
                            255,
                        ];
                        pal[3] = [0, 0, 0, 0];
                    }

                    // Precompute alpha per texel for DXT3/DXT5
                    let mut dxt5_pal = [0u8; 8];
                    let mut dxt5_bits: u64 = 0;
                    if code == CODE_DXT5 {
                        let a0 = block[0] as u32;
                        let a1 = block[1] as u32;
                        dxt5_pal[0] = a0 as u8;
                        dxt5_pal[1] = a1 as u8;
                        if a0 > a1 {
                            dxt5_pal[2] = ((6 * a0 + a1) / 7) as u8;
                            dxt5_pal[3] = ((5 * a0 + 2 * a1) / 7) as u8;
                            dxt5_pal[4] = ((4 * a0 + 3 * a1) / 7) as u8;
                            dxt5_pal[5] = ((3 * a0 + 4 * a1) / 7) as u8;
                            dxt5_pal[6] = ((2 * a0 + 5 * a1) / 7) as u8;
                            dxt5_pal[7] = ((a0 + 6 * a1) / 7) as u8;
                        } else {
                            dxt5_pal[2] = ((4 * a0 + a1) / 5) as u8;
                            dxt5_pal[3] = ((3 * a0 + 2 * a1) / 5) as u8;
                            dxt5_pal[4] = ((2 * a0 + 3 * a1) / 5) as u8;
                            dxt5_pal[5] = ((a0 + 4 * a1) / 5) as u8;
                            dxt5_pal[6] = 0;
                            dxt5_pal[7] = 255;
                        }
                        dxt5_bits = (block[2] as u64)
                            | ((block[3] as u64) << 8)
                            | ((block[4] as u64) << 16)
                            | ((block[5] as u64) << 24)
                            | ((block[6] as u64) << 32)
                            | ((block[7] as u64) << 40);
                    }

                    let base_y = by * 4;
                    let base_x = bx * 4;
                    for py in 0..4 {
                        let row_start = (base_y + py) * width + base_x;
                        for px in 0..4 {
                            let ti = py * 4 + px;
                            let sel = ((codes >> (2 * ti)) & 0x03) as usize;
                            let c = pal[sel];
                            let p_idx = row_start + px;
                            let rgb_idx = p_idx * 3;
                            rgb_out[rgb_idx] = c[0];
                            rgb_out[rgb_idx + 1] = c[1];
                            rgb_out[rgb_idx + 2] = c[2];

                            let a = if code == CODE_DXT3 {
                                let ab = block[ti / 2];
                                let nib = if (ti & 1) == 0 { ab & 0x0F } else { (ab >> 4) & 0x0F };
                                nib * 17
                            } else if code == CODE_DXT5 {
                                let asel = ((dxt5_bits >> (3 * ti)) & 0x07) as usize;
                                dxt5_pal[asel]
                            } else {
                                c[3]
                            };
                            alpha_out[p_idx] = a;
                            if a < 255 {
                                has_alpha = true;
                            }
                        }
                    }
                }
            }
        }
        _ => return Err("Unsupported format code"),
    }

    Ok(has_alpha)
}

pub fn decode_fsh_bytes(buffer: &[u8]) -> Result<DecodedFsh, &'static str> {
    if buffer.len() < 16 {
        return Err("Buffer too small for FSH header");
    }

    let decompressed;
    let file_span: &[u8] = if is_qfs_compressed_bytes(buffer) {
        decompressed = decode_qfs(buffer).ok_or("Invalid QFS stream")?;
        &decompressed
    } else {
        buffer
    };

    if file_span.len() < 16 {
        return Err("Buffer too small for FSH header");
    }

    let magic = read_u32_le(file_span, 0).ok_or("Read past end of buffer")?;
    if !matches!(magic, 0x49504853 | 0x34363247 | 0x36363247 | 0x34353347) {
        return Err("Invalid FSH header");
    }
    let num_entries = read_u32_le(file_span, 8).ok_or("Read past end of buffer")? as usize;
    if num_entries == 0 {
        return Err("FSH file contains no entries");
    }

    let dir_end = 16usize
        .checked_add(num_entries.checked_mul(8).ok_or("FSH directory overflow")?)
        .ok_or("FSH directory overflow")?;
    if dir_end > file_span.len() {
        return Err("Read past end of buffer");
    }

    let mut offsets = Vec::with_capacity(num_entries);
    for i in 0..num_entries {
        let off = read_u32_le(file_span, 16 + i * 8 + 4).ok_or("Read past end of buffer")? as usize;
        offsets.push(off);
    }

    // Collect mip-0 slices for all valid entries matching the first layer's size
    let mut layer_specs: Vec<(u8, usize, usize, &[u8])> = Vec::with_capacity(num_entries);
    let mut target_dims: Option<(usize, usize)> = None;

    for i in 0..num_entries {
        let offset = offsets[i];
        let next_offset = if i + 1 < num_entries {
            offsets[i + 1]
        } else {
            file_span.len()
        };
        if offset >= file_span.len() || offset >= next_offset || next_offset > file_span.len() {
            return Err("Invalid FSH directory offsets");
        }
        let entry_data = &file_span[offset..next_offset];
        if entry_data.len() < 16 {
            return Err("Read past end of buffer");
        }

        let format_code = entry_data[0] & 0x7F;
        let width = read_u16_le(entry_data, 4).unwrap() as usize;
        let height = read_u16_le(entry_data, 6).unwrap() as usize;
        if width == 0 || height == 0 {
            return Err("Invalid bitmap dimensions");
        }
        if matches!(format_code, CODE_DXT1 | CODE_DXT3) && (width % 4 != 0 || height % 4 != 0) {
            continue;
        }
        let mip0_size = expected_data_size(format_code, width, height);
        if mip0_size == 0 {
            return Err("Unsupported format code");
        }
        if 16 + mip0_size > entry_data.len() {
            return Err("Read past end of buffer");
        }

        match target_dims {
            None => target_dims = Some((width, height)),
            Some(dims) if dims != (width, height) => break,
            _ => {}
        }
        layer_specs.push((format_code, width, height, &entry_data[16..16 + mip0_size]));
    }

    let (width, height) = target_dims.ok_or("FSH entry contains no bitmaps")?;
    let num_layers = layer_specs.len();
    let layer_pixels = width * height;
    let mut rgb = vec![0u8; num_layers * layer_pixels * 3];
    let mut alpha = vec![0u8; num_layers * layer_pixels];
    let mut true_alpha = false;

    for (li, (code, w, h, src)) in layer_specs.into_iter().enumerate() {
        let rgb_slice = &mut rgb[li * layer_pixels * 3..(li + 1) * layer_pixels * 3];
        let alpha_slice = &mut alpha[li * layer_pixels..(li + 1) * layer_pixels];
        if decode_bitmap_into(code, w, h, src, rgb_slice, alpha_slice)? {
            true_alpha = true;
        }
    }

    Ok(DecodedFsh {
        num_layers,
        true_alpha,
        rgb,
        alpha,
        width,
        height,
    })
}
