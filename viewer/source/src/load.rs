//! Pattern files in and out. Only two-state B3/S23, which is all gol_engines runs.
use gol_engines::{BigInt, Pattern, PatternFormat, PatternNode};
use std::{collections::HashMap, io::Read};

const NOT_LIFE: &str = "is not supported. gol_engines only runs standard Life (B3/S23) on an unbounded grid.";

/// Where a pattern has a built-in screen. Read from a comment in the .mc file:
///   #C screen X Y DX DY COLUMNS ROWS SIZE FULL [1]
/// Pixel (i, j) is the square of SIZE cells whose top-left cell is (X + i*DX, Y + j*DY),
/// and it counts as white when FULL of its cells are alive. A 1 at the end: the pixels are made of ordinary tiles.
#[derive(Clone)]
pub struct Screen {
    pub at: [f64; 4],
    pub cols: usize,
    pub rows: usize,
    pub size: f64,
    pub full: f64,
    pub tiles: bool,
}
impl Screen {
    fn read(s: &str) -> Option<Screen> {
        let n: Vec<f64> = s.split_whitespace().map(|t| t.parse().ok().filter(|v: &f64| v.is_finite())).collect::<Option<_>>()?;
        let ok = (n.len() == 8 || n.len() == 9) && (1. ..=1024.).contains(&n[4]) && (1. ..=1024.).contains(&n[5]) && n[6] >= 1. && n[7] >= 1.;
        ok.then(|| Screen { at: [n[0], n[1], n[2], n[3]], cols: n[4] as usize, rows: n[5] as usize, size: n[6], full: n[7], tiles: n.get(8) == Some(&1.) })
    }
    pub fn comment(&self) -> String {
        let [x, y, dx, dy] = self.at;
        format!("#C screen {x} {y} {dx} {dy} {} {} {} {}{}\n", self.cols, self.rows, self.size, self.full, if self.tiles { " 1" } else { "" })
    }
}
pub type Loaded = (Pattern, BigInt, Option<Screen>);

fn check_rule(rule: &str) -> Result<(), String> {
    match rule.trim().to_uppercase().as_str() {
        "" | "B3/S23" | "23/3" | "LIFE" | "B3S23" | "CONWAY'S LIFE" => Ok(()),
        _ => Err(format!("Rule \"{}\" {NOT_LIFE}", rule.trim())),
    }
}

fn generation(s: &str) -> BigInt {
    let digits: String = s.chars().filter(char::is_ascii_digit).collect();
    digits.parse().unwrap_or_default()
}

pub fn parse(data: &[u8]) -> Result<Loaded, String> {
    let mut buf = Vec::new();
    let data = if data.starts_with(&[0x1f, 0x8b]) {
        flate2::read::MultiGzDecoder::new(data).read_to_end(&mut buf).map_err(|e| format!("Could not unpack the file: {e}"))?;
        &buf[..]
    } else {
        data
    };
    if data.starts_with(b"PK") {
        return Err("This is a zip file. Unpack it first and open the pattern inside.".into());
    }
    if data.starts_with(b"[M2]") { macrocell(data) } else { rle(&String::from_utf8_lossy(data)) }
}

fn macrocell(data: &[u8]) -> Result<Loaded, String> {
    let mut screen = None;
    let mut at = data.iter().position(|&b| b == b'\n').map_or(data.len(), |i| i + 1);
    let mut start = 0i32.into();
    while data.get(at) == Some(&b'#') {
        let end = data[at..].iter().position(|&b| b == b'\n').map_or(data.len(), |i| at + i + 1);
        let line = String::from_utf8_lossy(&data[at..end]);
        if let Some(r) = line.strip_prefix("#R") {
            check_rule(r)?;
        } else if let Some(g) = line.strip_prefix("#G") {
            start = generation(g);
        } else if let Some(s) = line.strip_prefix("#C screen ") {
            screen = Screen::read(s);
        }
        at = end;
    }
    // Comments are dropped so that the library only sees the header and the nodes.
    let body = [b"[M2]\n", &data[at..]].concat();
    let mut p = Pattern::from_format(PatternFormat::Macrocell, &body).map_err(|e| format!("Could not read this pattern: {e}"))?;
    p.expand(4);
    Ok((p, start, screen))
}

fn rle(text: &str) -> Result<Loaded, String> {
    let bad = || "This does not look like a Life pattern. It should be a .mc, .mc.gz or .rle file.".to_string();
    let (mut pos, mut start) = (None, BigInt::default());
    let mut lines = text.lines();
    let header = loop {
        let l = lines.next().ok_or_else(bad)?.trim();
        if l.starts_with('#') {
            if let Some((x, y)) = l.split_once("Pos=").and_then(|(_, s)| s.split_whitespace().next()?.split_once(',')) {
                pos = x.parse::<i64>().ok().zip(y.parse::<i64>().ok());
            }
            if let Some((_, g)) = l.split_once("Gen=") {
                start = generation(g.split_whitespace().next().unwrap_or(""));
            }
        } else if !l.is_empty() {
            break l;
        }
    };
    let mut parts = header.splitn(3, ',');
    let mut field = |key: &str| parts.next().and_then(|p| p.split_once('=')).filter(|(k, _)| k.trim() == key).map(|(_, v)| v.trim());
    let w: i64 = field("x").and_then(|v| v.parse().ok()).ok_or_else(bad)?;
    let h: i64 = field("y").and_then(|v| v.parse().ok()).ok_or_else(bad)?;
    check_rule(field("rule").unwrap_or(""))?;
    let (x0, y0) = pos.unwrap_or((-(w / 2), -(h / 2)));
    const FAR: i64 = 1 << 40;
    if x0.abs() > FAR || y0.abs() > FAR {
        return Err("This pattern is placed too far from the origin.".into());
    }
    let mut leaves: HashMap<(i64, i64), u64> = HashMap::new();
    let (mut x, mut y, mut n) = (x0, y0, 0i64);
    'all: for l in lines.filter(|l| !l.starts_with('#')) {
        for c in l.chars() {
            if let Some(d) = c.to_digit(10) {
                n = (n * 10 + i64::from(d)).min(FAR);
                continue;
            }
            if c.is_whitespace() {
                continue;
            }
            let run = std::mem::take(&mut n).max(1);
            match c {
                'b' | '.' => x += run,
                '$' => (x, y) = (x0, y + run),
                '!' => break 'all,
                'o' | 'A' => {
                    for i in x..x + run {
                        *leaves.entry((i >> 3, y >> 3)).or_default() |= 1 << ((y & 7) * 8 + (i & 7));
                        if leaves.len() > 30_000_000 {
                            return Err("This .rle file is too large. Save it as .mc in Golly first.".into());
                        }
                    }
                    x += run;
                }
                _ => return Err("This is not a two-state pattern, so gol_engines cannot run it.".into()),
            }
            if x.abs() > 2 * FAR || y.abs() > 2 * FAR {
                return Err(bad());
            }
        }
    }
    Ok((from_leaves(leaves), start, None))
}

/// Build a field centred on the origin from 8x8 blocks keyed by block coordinates.
pub fn from_leaves(leaves: HashMap<(i64, i64), u64>) -> Pattern {
    let reach = leaves.keys().map(|&(x, y)| x.max(-x - 1).max(y).max(-y - 1) + 1).max().unwrap_or(1);
    let size = 4 + (reach as u64).next_power_of_two().ilog2(); // half the field is `reach` blocks or more
    let off = 1i64 << (size - 4);
    let mut p = Pattern::new(Some(size));
    let mut blank = p.find_or_create_node(PatternNode::Leaf(0));
    let mut level: HashMap<(i64, i64), u32> =
        leaves.into_iter().map(|((x, y), v)| ((x + off, y + off), p.find_or_create_node(PatternNode::Leaf(v)))).collect();
    for _ in 3..size {
        let mut up: HashMap<(i64, i64), [u32; 4]> = HashMap::new();
        for ((x, y), n) in level {
            up.entry((x >> 1, y >> 1)).or_insert([blank; 4])[((y & 1) * 2 + (x & 1)) as usize] = n;
        }
        level = up.into_iter().map(|(k, [nw, ne, sw, se])| (k, p.find_or_create_node(PatternNode::Node { nw, ne, sw, se }))).collect();
        blank = p.find_or_create_node(PatternNode::Node { nw: blank, ne: blank, sw: blank, se: blank });
    }
    let root = level.get(&(0, 0)).copied().unwrap_or(blank);
    // SAFETY: `root` was just created in `p` and is `size` levels tall.
    unsafe { p.change_root(root, size) };
    p
}

/// Turn cells on or off, growing the field when needed.
pub fn set_cells(p: &mut Pattern, cells: &[(i64, i64)], on: bool) {
    for &(x, y) in cells {
        while p.get_size_log2() < 62 && { let h = 1i64 << (p.get_size_log2() - 1); x < -h || x >= h || y < -h || y >= h } {
            let l = p.get_size_log2();
            let mut b = p.find_or_create_node(PatternNode::Leaf(0));
            for _ in 3..l - 1 {
                b = p.find_or_create_node(PatternNode::Node { nw: b, ne: b, sw: b, se: b });
            }
            let PatternNode::Node { nw, ne, sw, se } = *p.get_node(p.get_root()) else { return };
            let nw = p.find_or_create_node(PatternNode::Node { nw: b, ne: b, sw: b, se: nw });
            let ne = p.find_or_create_node(PatternNode::Node { nw: b, ne: b, sw: ne, se: b });
            let sw = p.find_or_create_node(PatternNode::Node { nw: b, ne: sw, sw: b, se: b });
            let se = p.find_or_create_node(PatternNode::Node { nw: se, ne: b, sw: b, se: b });
            let r = p.find_or_create_node(PatternNode::Node { nw, ne, sw, se });
            // SAFETY: `r` belongs to `p` and is one level taller than the old root.
            unsafe { p.change_root(r, l + 1) };
        }
        let l = p.get_size_log2();
        if l > 62 {
            return;
        }
        let h = 1i64 << (l - 1);
        let r = set(p, p.get_root(), l, x + h, y + h, on);
        // SAFETY: `set` returns a node of the same height as the one it was given.
        unsafe { p.change_root(r, l) };
    }
}

fn set(p: &mut Pattern, n: u32, l: u32, x: i64, y: i64, on: bool) -> u32 {
    let new = match *p.get_node(n) {
        PatternNode::Leaf(v) => {
            let b = 1u64 << (y * 8 + x);
            PatternNode::Leaf(if on { v | b } else { v & !b })
        }
        PatternNode::Node { nw, ne, sw, se } => {
            let mut k = [nw, ne, sw, se];
            let i = ((y >> (l - 1)) * 2 + (x >> (l - 1))) as usize;
            let m = (1i64 << (l - 1)) - 1;
            k[i] = set(p, k[i], l - 1, x & m, y & m, on);
            PatternNode::Node { nw: k[0], ne: k[1], sw: k[2], se: k[3] }
        }
    };
    p.find_or_create_node(new)
}

pub fn save(p: &Pattern, generation: &BigInt, screen: Option<&Screen>) -> Result<Vec<u8>, String> {
    let mc = p.to_format(PatternFormat::Macrocell).map_err(|e| e.to_string())?;
    let nodes = mc.split_inclusive(|&b| b == b'\n').skip_while(|l| l[0] == b'[' || l[0] == b'#').collect::<Vec<_>>().concat();
    let note = screen.map_or(String::new(), Screen::comment);
    Ok([format!("[M2] (life-multicore)\n#R B3/S23\n#G {generation}\n{note}").into_bytes(), nodes].concat())
}
