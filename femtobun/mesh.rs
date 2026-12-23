// Femtobun mesh compiler and bounded interpreter. FBG1 is a little-endian,
// indexed triangle list. FBM1 is a lossless program over its attribute lanes.
// Include this file as a Rust module in a player. Only the decoder is needed.
use std::collections::HashSet;
use std::os::raw::{c_int, c_ulong};

pub type Result<T> = std::result::Result<T, &'static str>;
pub const MAX: usize = 256 << 20;
pub const ZLIB: u32 = 1;
pub const LZ4: u32 = 2;
const WIDTHS: [usize; 5] = [3, 3, 2, 2, 4];
const LITERAL: u8 = 0;
const SPLAT: u8 = 1;
const COPY: u8 = 2;
const OCTET: u8 = 3;
const DELTA: u8 = 4;

#[link(name = "z")]
unsafe extern "C" {
    fn compress2(
        dst: *mut u8,
        n: *mut c_ulong,
        src: *const u8,
        len: c_ulong,
        level: c_int,
    ) -> c_int;
    fn uncompress2(dst: *mut u8, n: *mut c_ulong, src: *const u8, len: *mut c_ulong) -> c_int;
    fn crc32(crc: c_ulong, data: *const u8, n: u32) -> c_ulong;
}
#[cfg(target_vendor = "apple")]
#[link(name = "compression")]
unsafe extern "C" {
    fn compression_encode_buffer(
        dst: *mut u8,
        n: usize,
        src: *const u8,
        len: usize,
        scratch: *mut u8,
        algo: u32,
    ) -> usize;
    fn compression_decode_buffer(
        dst: *mut u8,
        n: usize,
        src: *const u8,
        len: usize,
        scratch: *mut u8,
        algo: u32,
    ) -> usize;
}

fn crc(raw: &[u8]) -> u32 {
    // All callers enforce MAX, which also fits the zlib byte count.
    unsafe { crc32(0, raw.as_ptr(), raw.len() as u32) as u32 }
}
pub fn compress(src: &[u8], codec: u32) -> Result<Vec<u8>> {
    if src.is_empty() || src.len() > MAX {
        return Err("invalid input size");
    }
    let mut dst = vec![0; src.len() + src.len() / 64 + 256];
    let n = match codec {
        ZLIB => {
            let mut count = dst.len() as c_ulong;
            let status = unsafe {
                compress2(
                    dst.as_mut_ptr(),
                    &mut count,
                    src.as_ptr(),
                    src.len() as c_ulong,
                    1,
                )
            };
            if status != 0 {
                return Err("zlib failed");
            }
            count as usize
        }
        #[cfg(target_vendor = "apple")]
        LZ4 => unsafe {
            compression_encode_buffer(
                dst.as_mut_ptr(),
                dst.len(),
                src.as_ptr(),
                src.len(),
                std::ptr::null_mut(),
                0x100,
            )
        },
        _ => return Err("unsupported compression"),
    };
    if n == 0 || n > MAX {
        return Err("compressed size outside limits");
    }
    dst.truncate(n);
    Ok(dst)
}
pub fn expand(src: &[u8], len: usize, codec: u32) -> Result<Vec<u8>> {
    if src.is_empty() || src.len() > MAX || len == 0 || len > MAX {
        return Err("invalid compressed size");
    }
    // Leave room for one extra byte to catch output longer than declared.
    let mut dst = vec![0; len + 1];
    let n = match codec {
        ZLIB => {
            let mut count = dst.len() as c_ulong;
            let mut used = src.len() as c_ulong;
            let status =
                unsafe { uncompress2(dst.as_mut_ptr(), &mut count, src.as_ptr(), &mut used) };
            if status != 0 || used as usize != src.len() {
                return Err("malformed zlib stream");
            }
            count as usize
        }
        #[cfg(target_vendor = "apple")]
        LZ4 => unsafe {
            compression_decode_buffer(
                dst.as_mut_ptr(),
                dst.len(),
                src.as_ptr(),
                src.len(),
                std::ptr::null_mut(),
                0x100,
            )
        },
        _ => return Err("unsupported compression"),
    };
    if n != len {
        return Err("wrong decompressed size");
    }
    dst.truncate(n);
    Ok(dst)
}

pub fn take<'a>(data: &mut &'a [u8], n: usize) -> Result<&'a [u8]> {
    let (part, rest) = data.split_at_checked(n).ok_or("truncated geometry")?;
    *data = rest;
    Ok(part)
}
pub fn word(data: &mut &[u8]) -> Result<u32> {
    Ok(u32::from_le_bytes(take(data, 4)?.try_into().unwrap()))
}
fn put(dst: &mut Vec<u8>, x: u32) {
    dst.extend_from_slice(&x.to_le_bytes())
}
fn read32(b: &[u8]) -> u32 {
    u32::from_le_bytes(b[..4].try_into().unwrap())
}

#[derive(Default, Debug)]
pub struct Stats {
    pub groups: usize,
    pub vertices: usize,
    pub triangles: usize,
    pub constants: usize,
    pub copies: usize,
    pub octets: usize,
    pub literals: usize,
}
#[derive(Clone, Copy)]
struct Group {
    id: u32,
    n: usize,
    indices: usize,
    mask: u32,
}
impl Group {
    fn read(
        src: &mut &[u8],
        dst: &mut Vec<u8>,
        ids: &mut HashSet<u32>,
        budget: &mut usize,
    ) -> Result<Self> {
        let header = take(src, 16)?;
        let mut r = header;
        let g = Group {
            id: word(&mut r)?,
            n: word(&mut r)? as usize,
            indices: word(&mut r)? as usize,
            mask: word(&mut r)?,
        };
        if !ids.insert(g.id) || g.mask & 1 == 0 || g.mask > 31 || g.indices % 3 != 0 {
            return Err("invalid group");
        }
        let width: usize = g.widths().sum();
        let len = 16 + 4 * (width as u64 * g.n as u64 + g.indices as u64);
        if len > *budget as u64 {
            return Err("geometry exceeds output capacity");
        }
        *budget -= len as usize;
        dst.extend_from_slice(header);
        Ok(g)
    }
    fn widths(self) -> impl Iterator<Item = usize> {
        WIDTHS
            .into_iter()
            .enumerate()
            .filter_map(move |(k, w)| (self.mask & (1 << k) != 0).then_some(w))
    }
}

fn encode_lane(dst: &mut Vec<u8>, lane: &[u32], prev: &[Vec<u32>], s: &mut Stats) {
    if lane.iter().all(|&v| v == lane[0]) {
        dst.push(SPLAT);
        put(dst, lane[0]);
        s.constants += 1;
    } else if let Some(i) = prev.iter().position(|p| p == lane) {
        dst.extend_from_slice(&[COPY, i as u8]);
        s.copies += 1;
    } else if lane
        .iter()
        .all(|&v| ((f32::from_bits(v) as u8) as f32).to_bits() == v)
    {
        dst.push(OCTET);
        dst.extend(lane.iter().map(|&x| f32::from_bits(x) as u8));
        s.octets += 1;
    } else {
        dst.push(LITERAL);
        for b in [0, 8, 16, 24] {
            dst.extend(lane.iter().map(|x| (x >> b) as u8));
        }
        s.literals += 1;
    }
}
pub fn compile(raw: &[u8], codec: u32) -> Result<(Vec<u8>, Stats)> {
    let mut src = raw;
    if raw.len() > MAX || take(&mut src, 4)? != b"FBG1" {
        return Err("expected FBG1");
    }
    let groups = word(&mut src)? as usize;
    if !(1..=65535).contains(&groups) {
        return Err("invalid group count");
    }
    let mut stats = Stats {
        groups,
        ..Stats::default()
    };
    let mut ops = Vec::new();
    put(&mut ops, groups as u32);
    let mut ids = HashSet::new();
    let mut budget = src.len();
    for _ in 0..groups {
        let g = Group::read(&mut src, &mut ops, &mut ids, &mut budget)?;
        stats.vertices += g.n;
        stats.triangles += g.indices / 3;
        let mut prev = Vec::new();
        if g.n != 0 {
            for width in g.widths() {
                let block = take(&mut src, g.n * width * 4)?;
                for c in 0..width {
                    let lane: Vec<u32> = block
                        .chunks_exact(4 * width)
                        .map(|row| read32(&row[c * 4..]))
                        .collect();
                    encode_lane(&mut ops, &lane, &prev, &mut stats);
                    prev.push(lane);
                }
            }
        }
        let mut last = 0i32;
        let indices = take(&mut src, g.indices * 4)?;
        ops.push(DELTA);
        for chunk in indices.chunks_exact(4) {
            let value = read32(chunk);
            if value as usize >= g.n {
                return Err("index outside vertex buffer");
            }
            let d = value as i32 - last;
            last = value as i32;
            let mut code = ((d << 1) ^ (d >> 31)) as u32;
            while code >= 128 {
                ops.push((code as u8) | 128);
                code >>= 7;
            }
            ops.push(code as u8);
        }
    }
    if !src.is_empty() || budget != 0 {
        return Err("unexpected geometry length");
    }
    let body = compress(&ops, codec)?;
    let mut asset = b"FBM1".to_vec();
    for v in [
        codec,
        raw.len() as u32,
        ops.len() as u32,
        body.len() as u32,
        crc(raw),
        crc(&body),
    ] {
        put(&mut asset, v);
    }
    asset.extend_from_slice(&body);
    Ok((asset, stats))
}

fn execute(mut ops: &[u8], len: usize) -> Result<Vec<u8>> {
    if !(8..=MAX).contains(&len) {
        return Err("invalid geometry size");
    }
    let mut dst = b"FBG1".to_vec();
    let groups = word(&mut ops)?;
    if !(1..=65535).contains(&groups) {
        return Err("invalid group count");
    }
    put(&mut dst, groups);
    let mut ids = HashSet::new();
    let mut budget = len - 8;
    dst.reserve_exact(budget);
    for _ in 0..groups {
        let g = Group::read(&mut ops, &mut dst, &mut ids, &mut budget)?;
        let mut prev: Vec<(usize, usize)> = Vec::with_capacity(14);
        if g.n != 0 {
            for width in g.widths() {
                let mut start = dst.len();
                let stride = width * 4;
                dst.resize(start + stride * g.n, 0);
                for _ in 0..width {
                    let code = take(&mut ops, 1)?[0];
                    match code {
                        SPLAT => {
                            let v = take(&mut ops, 4)?;
                            for i in 0..g.n {
                                let j = start + i * stride;
                                dst[j..j + 4].copy_from_slice(v);
                            }
                        }
                        COPY => {
                            let k = take(&mut ops, 1)?[0] as usize;
                            let &(base, step) = prev.get(k).ok_or("invalid lane reference")?;
                            for i in 0..g.n {
                                let j = base + i * step;
                                dst.copy_within(j..j + 4, start + i * stride);
                            }
                        }
                        OCTET => {
                            let v = take(&mut ops, g.n)?;
                            for (i, &value) in v.iter().enumerate() {
                                let j = start + i * stride;
                                dst[j..j + 4].copy_from_slice(&(value as f32).to_le_bytes());
                            }
                        }
                        LITERAL => {
                            let v = take(&mut ops, g.n * 4)?;
                            for i in 0..g.n {
                                let j = start + i * stride;
                                dst[j..j + 4].copy_from_slice(&[
                                    v[i],
                                    v[g.n + i],
                                    v[2 * g.n + i],
                                    v[3 * g.n + i],
                                ]);
                            }
                        }
                        _ => return Err("unknown lane instruction"),
                    }
                    prev.push((start, stride));
                    start += 4;
                }
            }
        }
        if take(&mut ops, 1)?[0] != DELTA {
            return Err("missing indices");
        }
        let mut last = 0i32;
        for _ in 0..g.indices {
            let mut code = 0u32;
            for shift in [0, 7, 14, 21, 28] {
                let byte = take(&mut ops, 1)?[0];
                if shift == 28 && byte > 15 {
                    return Err("oversized integer");
                }
                code |= u32::from(byte & 127) << shift;
                if byte < 128 {
                    break;
                }
            }
            let d = (code >> 1) as i32 ^ -((code & 1) as i32);
            last = last.checked_add(d).ok_or("index overflow")?;
            if last < 0 || last as usize >= g.n {
                return Err("invalid triangle");
            }
            put(&mut dst, last as u32);
        }
    }
    if !ops.is_empty() || budget != 0 {
        return Err("invalid program size");
    }
    Ok(dst)
}
pub fn decode(mut asset: &[u8]) -> Result<Vec<u8>> {
    if take(&mut asset, 4)? != b"FBM1" {
        return Err("expected FBM1");
    }
    let codec = word(&mut asset)?;
    let raw = word(&mut asset)? as usize;
    let ops = word(&mut asset)? as usize;
    let size = word(&mut asset)? as usize;
    let hash = word(&mut asset)?;
    let packed = word(&mut asset)?;
    if size != asset.len() || size > MAX || raw > MAX || crc(asset) != packed {
        return Err("invalid mesh payload");
    }
    let bytes = execute(&expand(asset, ops, codec)?, raw)?;
    if crc(&bytes) != hash {
        return Err("invalid mesh output");
    }
    Ok(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sample() -> Vec<u8> {
        let mut v = b"FBG1".to_vec();
        // Empty rig, then positions and colors. Include signed zero and
        // NaN payloads so numeric equality cannot stand in for bit equality.
        for x in [2, 44, 0, 0, 1, 58, 3, 3, 17] {
            put(&mut v, x)
        }
        for n in [3, 4] {
            for i in 0..3 {
                put(&mut v, [0, 0x80000000, 0x7fc00001][i]);
                put(&mut v, (i as f32).to_bits());
                put(&mut v, 1f32.to_bits());
                if n == 4 {
                    put(&mut v, [0x7fffffff, 0, 0xff800000][i]);
                }
            }
        }
        for i in [2, 0, 1] {
            put(&mut v, i)
        }
        v
    }
    #[test]
    fn lossless() {
        let src = sample();
        for codec in [ZLIB, LZ4] {
            if codec == LZ4 && !cfg!(target_vendor = "apple") {
                continue;
            }
            let (blob, s) = compile(&src, codec).unwrap();
            assert_eq!((s.groups, s.vertices, s.triangles), (2, 3, 1));
            assert_eq!((s.copies, s.constants, s.octets, s.literals), (2, 2, 1, 2));
            assert_eq!(decode(&blob).unwrap(), src);
            assert_eq!(compile(&src, codec).unwrap().0, blob);
            for i in 0..blob.len() {
                assert!(decode(&blob[..i]).is_err());
            }
            let mut bad = blob.clone();
            *bad.last_mut().unwrap() ^= 1;
            assert!(decode(&bad).is_err());
            let mut large = blob.clone();
            large[8..12].copy_from_slice(&u32::MAX.to_le_bytes());
            assert!(decode(&large).is_err());
        }
    }
    #[test]
    fn malformed_inputs() {
        let src = sample();
        for n in 0..src.len() {
            assert!(compile(&src[..n], ZLIB).is_err());
        }
        for (pos, value) in [
            (24, 44u32),
            (28, u32::MAX),
            (32, 2),
            (36, 32),
            (src.len() - 4, 3),
        ] {
            let mut bad = src.clone();
            bad[pos..pos + 4].copy_from_slice(&value.to_le_bytes());
            assert!(compile(&bad, ZLIB).is_err());
        }
        let mut x = src.clone();
        x.push(0);
        assert!(compile(&x, ZLIB).is_err());
        let mut ops = src[4..40].to_vec();
        ops.insert(20, DELTA);
        ops.extend_from_slice(&[COPY, 0]);
        assert!(execute(&ops, src.len()).is_err());
    }
    #[test]
    fn multi_byte_indices() {
        let mut src = b"FBG1".to_vec();
        for v in [1, 0, 65537, 6, 1] {
            put(&mut src, v)
        }
        src.resize(src.len() + 65537 * 12, 0);
        for v in [0, 65536, 1, 2, 65535, 10] {
            put(&mut src, v)
        }
        let asset = compile(&src, ZLIB).unwrap().0;
        assert_eq!(decode(&asset).unwrap(), src);
    }
}
