//! Long steps through a circuit made of known tiles.
//!
//! A tile does the same thing every time: what is in it depends only on the ships that came in during the last
//! few ticks (one tick is 60 generations). So a tile only needs a new look when a wire that leads into it changes.
//! This file finds the tiles in the pattern, follows the wires between them, and then passes on only the changes.
//! At the end of a step it fills in the cells: every tile's content is calculated with the rules of Life from the
//! ships that came in, once, and remembered.
//!
//! All times here are in half ticks: ships cross upright edges at even times and level edges at odd ones.
use super::{Cells, LEAF, S, Stop, TileEngine, Worker};
use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hasher};
use std::io::Read;
use std::sync::atomic::Ordering::Relaxed;
use gol_engines::platform::Instant;
use std::time::Duration;

#[derive(Default, Clone, Copy)]
pub struct Fx(u64);
impl Hasher for Fx {
    fn finish(&self) -> u64 {
        self.0 ^ self.0 >> 29
    }
    fn write(&mut self, b: &[u8]) {
        for c in b.chunks(8) {
            let mut v = [0; 8];
            v[..c.len()].copy_from_slice(c);
            self.write_u64(u64::from_le_bytes(v));
        }
    }
    fn write_u64(&mut self, v: u64) {
        self.0 = (self.0.rotate_left(5) ^ v).wrapping_mul(0x9E37_79B9_7F4A_7C15);
    }
    fn write_u32(&mut self, v: u32) {
        self.write_u64(v.into());
    }
    fn write_u16(&mut self, v: u16) {
        self.write_u64(v.into());
    }
    fn write_u8(&mut self, v: u8) {
        self.write_u64(v.into());
    }
    fn write_usize(&mut self, v: usize) {
        self.write_u64(v as u64);
    }
}
type Map<K, V> = HashMap<K, V, BuildHasherDefault<Fx>>;

/// Directions: 0 east, 1 south, 2 west, 3 north.
const STEP: [(i32, i32); 4] = [(1, 0), (0, 1), (-1, 0), (0, -1)];
/// The ship as it crosses an edge, seen from the middle of that edge.
const SHIP: [[(i32, i32); 9]; 4] = [
    [(0, -4), (3, -4), (4, -3), (0, -2), (4, -2), (1, -1), (2, -1), (3, -1), (4, -1)],
    [(1, 0), (3, 0), (0, 1), (0, 2), (0, 3), (3, 3), (0, 4), (1, 4), (2, 4)],
    [(-5, 0), (-4, 0), (-3, 0), (-2, 0), (-5, 1), (-1, 1), (-5, 2), (-4, 3), (-1, 3)],
    [(-3, -5), (-2, -5), (-1, -5), (-4, -4), (-1, -4), (-1, -3), (-1, -2), (-4, -1), (-2, -1)],
];
const NONE: u32 = u32::MAX;
const PASS: u8 = 0;
const AND: u8 = 1;
const OR: u8 = 2;
const NOT: u8 = 3;
const HALF_ADDER: u8 = 4;
/// (p0 or p1) and not (p2 and p3): the sum of a half adder.
const SUM: u8 = 6;
type Port = (i32, i32, u8);
/// What came in, newest first, one bit per tick.
type Window = [u64; 3];

struct Gadget {
    w: i32,
    h: i32,
    kind: u8,
    ins: Vec<Port>,
    outs: Vec<Port>,
    /// After this many ticks nothing is left of a ship that came in.
    memory: usize,
    /// For every output, how long each input takes.
    delays: Vec<Vec<u32>>,
    /// The cells while nothing comes in, row by row.
    quiet: Vec<[u64; 10]>,
}

fn library() -> Vec<Gadget> {
    let mut b = vec![];
    flate2::read::GzDecoder::new(&include_bytes!("tiles.bin.gz")[..]).read_to_end(&mut b).unwrap();
    let mut p = 0;
    let mut take = |n: usize| {
        p += n;
        &b[p - n..p]
    };
    let n = take(2)[0] as usize;
    let mut all: Vec<Gadget> = (0..n).map(|_| {
        let r = take(8).to_vec();
        let mut ports = |n: u8| (0..n).map(|_| { let q = take(3); (i32::from(q[0]), i32::from(q[1]), q[2]) }).collect::<Vec<Port>>();
        let (ins, outs) = (ports(r[5]), ports(r[6]));
        let delays = outs.iter().map(|_| { let n = take(1)[0]; (0..n).map(|_| { let q = take(2); u32::from(q[0]) | u32::from(q[1]) << 8 }).collect() }).collect();
        let (w, h) = (i32::from(r[2]), i32::from(r[3]));
        let row = (150 * w as usize).div_ceil(8);
        let quiet = take(row * 150 * h as usize).chunks(row).map(|c| {
            let mut o = [0; 10];
            c.iter().enumerate().for_each(|(i, &v)| o[i / 8] |= u64::from(v) << (i % 8 * 8));
            o
        }).collect();
        Gadget { w, h, kind: r[4], ins, outs, memory: r[7].into(), delays, quiet }
    }).collect();
    // A wire is an empty tile that a stream of ships flies through.
    all.extend((0..4).map(|d| Gadget { w: 1, h: 1, kind: PASS, ins: vec![(0, 0, d)], outs: vec![(0, 0, d)], memory: 5, delays: vec![vec![10]], quiet: vec![[0; 10]; 150] }));
    all
}

const PAD: usize = 20;
type Row = [u64; 12];
fn half_tick(f: &mut Vec<Row>, g: &mut Vec<Row>) {
    for _ in 0..30 {
        for y in 1..f.len() - 1 {
            let (a, b, c) = (&f[y - 1], &f[y], &f[y + 1]);
            for w in 1..11 {
                let l = |r: &Row| r[w] << 1 | r[w - 1] >> 63;
                let r = |r: &Row| r[w] >> 1 | r[w + 1] << 63;
                let (a0, a1, a2, b0, b2, c0, c1, c2) = (l(a), a[w], r(a), l(b), r(b), l(c), c[w], r(c));
                let (s1, k1) = (a0 ^ a1 ^ a2, (a0 & a1) | (a2 & (a0 | a1)));
                let (s2, k2) = (c0 ^ c1 ^ c2, (c0 & c1) | (c2 & (c0 | c1)));
                let (s3, k3) = (b0 ^ b2, b0 & b2);
                let (s, k4) = (s1 ^ s2 ^ s3, (s1 & s2) | (s3 & (s1 | s2)));
                let four = ((k1 | k2) & (k3 | k4)) | (k1 & k2) | (k3 & k4);
                g[y][w] = (k1 ^ k2 ^ k3 ^ k4) & !four & (s | b[w]);
            }
        }
        std::mem::swap(f, g);
    }
}

/// The middle of the edge where a ship comes in (or goes out).
fn centre((x, y, d): Port, out: bool) -> (i32, i32) {
    let (s, (dx, dy)) = (if out { 75 } else { -75 }, STEP[d as usize]);
    (150 * x + 75 + s * dx, 150 * y + 75 + s * dy)
}

/// What a gadget looks like at the end of a tick, given what came in: its 75 x 75 blocks, row by row.
/// The file may lie `down` rows higher than the grid of blocks.
fn picture(e: &TileEngine, g: &Gadget, win: &[Window], down: usize) -> Vec<u32> {
    let n = 150 * g.h as usize + 2 * PAD;
    let mut f = vec![[0u64; 12]; n + 2];
    let mut other = f.clone();
    for (y, r) in g.quiet.iter().enumerate() {
        let o = &mut f[y + PAD + 1];
        for w in 0..10 {
            o[w + 1] |= r[w] << PAD;
            o[w + 2] |= r[w] >> (64 - PAD);
        }
    }
    let m = g.memory;
    for h in 0..=2 * m {
        for &p in g.outs.iter().filter(|p| usize::from(p.2) % 2 == h % 2) {
            let (x, y) = centre(p, true);
            for y in y - 6..y + 6 {
                for x in x - 6..x + 6 {
                    let x = (x + PAD as i32) as usize;
                    f[(y + PAD as i32 + 1) as usize][x / 64 + 1] &= !(1 << (x % 64));
                }
            }
        }
        for (&p, v) in g.ins.iter().zip(win).filter(|(p, _)| usize::from(p.2) % 2 == h % 2) {
            let i = m - h.div_ceil(2);
            if v[i / 64] >> (i % 64) & 1 == 1 {
                let (x, y) = centre(p, false);
                for (a, b) in SHIP[usize::from(p.2)] {
                    let x = (x + a + PAD as i32) as usize;
                    f[(y + b + PAD as i32 + 1) as usize][x / 64 + 1] |= 1 << (x % 64);
                }
            }
        }
        if h < 2 * m {
            half_tick(&mut f, &mut other);
        }
    }
    (0..4 * g.w * g.h).map(|i| {
        let (bx, by) = ((i % (2 * g.w)) as usize * S + PAD, (i / (2 * g.w)) as usize * S + PAD + 1 + down);
        let d: Cells = std::array::from_fn(|y| {
            let r = &f[by + y];
            let at = |x: usize| { let (w, s) = (x / 64 + 1, x % 64); r[w] >> s | if s > 0 { r[w + 1] << (64 - s) } else { 0 } };
            [at(bx), at(bx + 64) & ((1 << 11) - 1)]
        });
        e.leaf(&d)
    }).collect()
}

/// A gadget at its place in the field.
struct Part {
    g: u16,
    at: (i32, i32),
    /// The signal at each input: which net, and how long after its source.
    ins: [(u32, u32); 2],
    /// Its content now, a number in `Pictures`.
    now: u32,
}
/// A straight piece of wire: `len` empty tiles in a row that ships fly through.
struct Run {
    net: u32,
    /// How long after its source the signal comes into the first tile, and where that tile is.
    off: u32,
    at: (i32, i32),
    len: u32,
    /// The last ticks as each tile saw them are in `Signals::cells` from here on.
    first: u32,
    d: u8,
    /// What all its tiles looked like: 0 empty, 1 full of ships, 2 mixed.
    state: u8,
}
/// The straight pieces in each row and column of tiles, so that a tile can be found again.
#[derive(Default)]
struct Lines {
    /// (direction is up or down, which line) -> (lowest place, piece), sorted.
    of: Map<(bool, i32), Vec<(i32, u32)>>,
}
impl Lines {
    fn new(runs: &[Run]) -> Self {
        let mut of: Map<(bool, i32), Vec<(i32, u32)>> = Map::default();
        for (i, r) in runs.iter().enumerate() {
            let up = r.d % 2 == 1;
            let (line, p) = if up { r.at } else { (r.at.1, r.at.0) };
            let low = if r.d < 2 { p } else { p - r.len as i32 + 1 };
            of.entry((up, line)).or_default().push((low, i as u32));
        }
        of.values_mut().for_each(|v| { v.sort_unstable(); v.shrink_to_fit(); });
        Lines { of }
    }
    /// The piece that runs through a tile from side to side (or up and down), and the how manieth of its tiles that is.
    fn find(&self, runs: &[Run], (x, y): (i32, i32), up: bool) -> Option<(u32, u32)> {
        let (line, p) = if up { (x, y) } else { (y, x) };
        let v = self.of.get(&(up, line))?;
        let &(low, i) = v[..v.partition_point(|q| q.0 <= p)].last()?;
        let r = &runs[i as usize];
        let k = (p - low) as u32;
        (k < r.len).then(|| (i, if r.d < 2 { k } else { r.len - 1 - k }))
    }
}
/// One bit for every place of a large field that is mostly empty.
struct Bits {
    chunk: Map<(i32, i32), u32>,
    data: Vec<[u64; 64]>,
    last: ((i32, i32), u32),
}
impl Default for Bits {
    fn default() -> Self { Bits { chunk: Map::default(), data: vec![], last: ((i32::MIN, 0), 0) } }
}
impl Bits {
    /// Sets a bit, and says whether it was set before.
    #[inline]
    fn set(&mut self, x: i32, y: i32) -> bool {
        let k = (x >> 6, y >> 6);
        if self.last.0 != k {
            let n = self.data.len() as u32;
            let i = *self.chunk.entry(k).or_insert(n);
            if i == n { self.data.push([0; 64]); }
            self.last = (k, i);
        }
        let w = &mut self.data[self.last.1 as usize][(y & 63) as usize];
        let was = *w >> (x & 63) & 1 == 1;
        *w |= 1 << (x & 63);
        was
    }
    #[inline]
    fn find(&mut self, x: i32, y: i32) -> Option<&mut u64> {
        let k = (x >> 6, y >> 6);
        if self.last.0 != k {
            self.last = (k, *self.chunk.get(&k)?);
        }
        Some(&mut self.data[self.last.1 as usize][(y & 63) as usize])
    }
    fn get(&mut self, x: i32, y: i32) -> bool {
        self.find(x, y).is_some_and(|w| *w >> (x & 63) & 1 == 1)
    }
    /// Clears a bit, and says whether it was set.
    fn take(&mut self, x: i32, y: i32) -> bool {
        self.find(x, y).is_some_and(|w| { let was = *w >> (x & 63) & 1 == 1; *w &= !(1 << (x & 63)); was })
    }
}
struct Net {
    on: bool,
    /// When it changed, as far back as anyone can still see. Filled in from the log when the cells are wanted.
    changes: Vec<u64>,
    reach: u64,
    parts: Vec<u32>,
    /// Its parts may not look as they did when the cells were last filled in.
    moved: bool,
    /// For the net of an echo: how many changes there were last time, times 2, + 1 if it was on.
    seen: u32,
}
impl Net {
    /// The number of changes up to time `t`, and the value then.
    fn at(&self, t: i64) -> (usize, bool) {
        let mut n = self.changes.len();
        if n > 24 && self.changes[n - 24] as i64 > t {
            n = self.changes.partition_point(|&c| c as i64 <= t);
        }
        while n > 0 && self.changes[n - 1] as i64 > t {
            n -= 1;
        }
        (n, self.on ^ ((self.changes.len() - n) % 2 == 1))
    }
    /// `n` bits, one per tick, going back from time `t`, into `o` (which is zero).
    fn bits(&self, t: i64, n: usize, o: &mut [u64]) {
        let (mut k, mut v) = self.at(t);
        let mut i = 0;
        while i < n {
            let end = if k == 0 { n } else { (((t - self.changes[k - 1] as i64) / 2) as usize + 1).min(n) };
            if v { ones(o, i, end.max(i)); }
            i = i.max(end);
            v = !v;
            k = k.wrapping_sub(1);
        }
    }
    /// `n` bits, one per tick, going back from time `t`.
    fn window(&self, t: i64, n: usize) -> Window {
        let mut o = [0u64; 3];
        let (mut k, mut v) = self.at(t);
        let mut i = 0;
        while i < n {
            let end = if k == 0 { n } else { (((t - self.changes[k - 1] as i64) / 2) as usize + 1).min(n) };
            if v {
                (i..end).for_each(|i| o[i / 64] |= 1 << (i % 64));
            }
            i = i.max(end);
            v = !v;
            k = k.wrapping_sub(1);
        }
        o
    }
}
/// Sets the bits from `a` up to `b`.
fn ones(o: &mut [u64], a: usize, b: usize) {
    let mut i = a;
    while i < b {
        let (w, s) = (i / 64, i % 64);
        let n = (64 - s).min(b - i);
        o[w] |= (!0u64 >> (64 - n)) << s;
        i += n;
    }
}
/// A piece of the field that is not made of known tiles but only takes ships in, such as a screen pixel.
struct Blob {
    /// Corner and size, in tiles.
    at: (i32, i32),
    size: (i32, i32),
    kind: u32,
    ins: Vec<(Port, u32, u32)>,
    now: u32,
}
/// Everything that can still matter for a blob: per input its first value, and how many half ticks ago it changed.
type Story = (u32, Vec<(bool, Vec<u32>)>);

/// What will arrive and when: a list for every half tick, on a dial that is longer than the longest wire.
struct Wheel {
    first: Vec<u32>,
    busy: Vec<u64>,
    /// (what arrives, the next in the list)
    items: Vec<(u32, u32)>,
    free: u32,
}
impl Wheel {
    #[inline(always)]
    fn put(&mut self, t: u64, v: u32) {
        let i = t as usize & (self.first.len() - 1);
        let next = self.first[i];
        let k = self.free;
        if k == NONE {
            self.first[i] = self.items.len() as u32;
            self.items.push((v, next));
        } else {
            self.free = self.items[k as usize].1;
            self.items[k as usize] = (v, next);
            self.first[i] = k;
        }
        self.busy[i / 64] |= 1 << (i % 64);
    }
}
/// A gate in one byte: its inputs (bits 0 to 3), its kind (4 to 6), and its output (7).
const ON: u8 = 1 << 7;
/// Kind: part of a memory loop, or a gate that listens to one.
const SPECIAL: u8 = 7;
/// Kind: an AND gate that does not listen to one of its inputs while the other one is off.
const DOZING: u8 = 5;
/// The output that belongs to the lower seven bits.
const OUTPUT: [bool; 128] = {
    let mut o = [false; 128];
    let mut i = 0;
    while i < 128 {
        let (k, p) = (i as u8 >> 4, i as u8 & 15);
        o[i] = match k { PASS => p & 1 == 1, AND | SPECIAL | DOZING => p & 3 == 3, OR => p & 3 != 0, NOT => p & 1 == 0, _ => p & 3 != 0 && p & 12 != 12 };
        i += 1;
    }
    o
};

/// A long loop that holds bits: x = new or b, a = x and keep, b = a or write, and b goes back to x.
/// While nobody writes, x(t) = x(t - length), so there is nothing to work out. Only the three control wires count.
struct Loop {
    /// From x to a, from a to b, and from b back to x.
    delay: [u64; 3],
    length: u64,
    odd: u64,
    /// x for one time round, one bit per tick.
    ring: Vec<bool>,
    /// x is known before this time.
    done: u64,
    /// keep, write and new, as they reach x; and their changes that are still to come.
    control: [bool; 3],
    coming: std::collections::VecDeque<(u64, u8)>,
    /// What was in the ring before it was written over, for as long as it can still be seen.
    /// Time << 1 | value, in order.
    before: std::collections::VecDeque<u64>,
}
impl Loop {
    fn place(&self, t: u64) -> usize {
        ((t - self.odd) / 2 % (self.length / 2)) as usize
    }
    fn hears(&mut self, which: u8, t: u64) {
        let t = t + match which { 0 => self.delay[1] + self.delay[2], 1 => self.delay[2], _ => 0 };
        let mut i = self.coming.len();
        while i > 0 && self.coming[i - 1].0 > t { i -= 1; }
        self.coming.insert(i, (t, which));
    }
    /// Works x out for all times before `t`.
    fn settle(&mut self, t: u64) {
        while self.done < t {
            let next = self.coming.front().map_or(t, |c| c.0.min(t));
            let [keep, write, new] = self.control;
            if !keep || write || new {
                let mut u = self.done + (self.done + self.odd) % 2;
                while u < next {
                    let i = self.place(u);
                    let v = write || new;
                    if self.ring[i] != v {
                        self.before.push_back(u << 1 | u64::from(self.ring[i]));
                        self.ring[i] = v;
                    }
                    u += 2;
                }
                let old = next.saturating_sub(self.length);
                while self.before.front().is_some_and(|q| q >> 1 < old) { self.before.pop_front(); }
            }
            self.done = next;
            while self.coming.front().is_some_and(|c| c.0 == next) {
                let (_, w) = self.coming.pop_front().unwrap();
                self.control[usize::from(w)] ^= true;
            }
        }
    }
    /// x at time `t`, which must be known and not more than two times round ago.
    fn x(&self, t: u64) -> bool {
        if t + self.length < self.done && !self.before.is_empty() {
            let i = self.before.partition_point(|q| q >> 1 < t + self.length);
            if let Some(q) = self.before.get(i) && q >> 1 == t + self.length { return q & 1 == 1; }
        }
        self.ring[self.place(t)]
    }
}
/// A gate that listens to a loop only while its other input is on.
struct Tap {
    looped: u32,
    delay: u64,
    /// Which of its inputs comes from the loop.
    pin: u8,
    next: u64,
}

/// A net with many AND gates, such as a clock: most of them are off, and need not hear of its changes.
struct Crier {
    net: u32,
    /// Its last changes, as long as one can still be on its way.
    times: std::collections::VecDeque<u64>,
    farthest: u64,
    /// The gates that listen now: numbers in `ears`.
    awake: Vec<u32>,
}
/// The input of a dozing gate that hears a crier.
struct Ear {
    crier: u32,
    by: u32,
    pin: u8,
    /// It hears the opposite, from this time on (0: it does not).
    not: u64,
    gate: u32,
    /// Its place in `awake`.
    place: u32,
}

pub struct Signals {
    criers: Vec<Crier>,
    /// Which crier a net is.
    crier_of: Vec<u32>,
    /// NOT gates behind a crier that lead only to dozing gates: (their net, the crier's net, how much later).
    /// Nobody works them out; what they did is filled in when the cells are wanted.
    echoes: Vec<(u32, u32, u32)>,
    ears: Vec<Ear>,
    /// For every gate its ear.
    ear_of: Vec<u32>,

    lib: Vec<Gadget>,
    down: usize,
    kind: Vec<u8>,
    gates: Vec<u8>,
    nets: Vec<Net>,
    /// Net n leads to `sinks[from[n]..from[n + 1]]`.
    from: Vec<u32>,
    /// Clean `log` up when it is longer than this.
    full: usize,
    /// Which net changed when, for the last while.
    log: Vec<(u64, u32)>,
    reach: u64,
    /// Gate << 2 | input, and how much later.
    sinks: Vec<(u32, u32)>,
    wheel: Wheel,
    loops: Vec<Loop>,
    /// For every loop the nets of keep, write and new, and how long they take to their gate.
    controls: Vec<[(u32, u32); 3]>,
    /// 1 for a net whose changes come at odd times.
    parity: Vec<u64>,
    /// For a net that is part of a loop: which loop, and whether it is a, b or x.
    in_loop: Map<u32, (u32, u8)>,
    taps: Vec<Tap>,
    /// For gates of a loop and taps: number << 3 | (0 to 2, or 3 for a tap).
    role: Vec<u32>,
    /// Everything up to and including this half tick has been worked out.
    time: u64,
    start: u64,
    parts: Vec<Part>,
    /// The tiles of the gadgets.
    tiles: Map<(i32, i32), u32>,
    /// The wires: net n has the pieces `run_from[n]..run_from[n + 1]`.
    runs: Vec<Run>,
    run_from: Vec<u32>,
    cells: Vec<u8>,
    lines: Lines,
    /// What a tile of wire looks like: direction << 6 | the last ticks.
    wire_looks: Vec<u32>,
    blobs: Vec<Blob>,
    level: usize,
    pictures: Vec<Vec<u32>>,
    known: Map<[u64; 4], u32>,
    both: Map<(u32, u32), u32>,
    /// Blob contents by story, and the first ones: `quiet[kind]`.
    stories: Map<Story, u32>,
    contents: Vec<Vec<u32>>,
    steady: usize,
    span: u64,
    blob_nodes: Map<(u32, u32, i32, i32), u32>,
    // The field as it was last filled in.
    root: u32,
    epoch: u64,
    dirty: Vec<Bits>,
}

fn neighbour((x, y, d): Port) -> Port {
    let (dx, dy) = STEP[d as usize];
    (x + dx, y + dy, d)
}

/// The parts of the field while they are being read.
struct Reading {
    lib: Vec<Gadget>,
    parts: Vec<Part>,
    ports: Map<Port, (u32, u8)>,
    tiles: Map<(i32, i32), u32>,
    pieces: Vec<Run>,
    /// Tiles of wire so far.
    count: u32,
    /// Tiles where a wire does not simply go on.
    busy: Bits,
    /// Tiles with a wire from side to side, and up or down.
    across: [Bits; 2],
    inside: Map<(i32, i32), u32>,
    blobs: Vec<Blob>,
    /// Where a run of ships starts that is already on its way: its gate.
    runs: Map<Port, u32>,
    gates: Map<(u32, u8), u32>,
    limit: i32,
}
impl Reading {
    /// Follows a signal from its source to everything it reaches. None: this is not a circuit as we know them.
    fn follow(&mut self, net: u32, from: Port, own: bool) -> Option<(Vec<(u32, u32)>, Vec<u32>, u64)> {
        let (mut sinks, mut parts, mut reach) = (vec![], vec![], 0u64);
        let mut todo = vec![(from, 0u32, own)];
        while let Some((p, off, own)) = todo.pop() {
            reach = reach.max(off.into());
            if let (false, Some(&g)) = (own, self.runs.get(&p)) {
                if off == 0 { return None; }
                sinks.push((g << 2, off));
                continue;
            }
            let (x, y, d) = p;
            if !(0..self.limit).contains(&x) || !(0..self.limit).contains(&y) { return None; }
            if let Some(&b) = self.inside.get(&(x, y)) {
                self.blobs[b as usize].ins.push((p, net, off));
                continue;
            }
            if let Some(&(i, pin)) = self.ports.get(&p) {
                let part = &mut self.parts[i as usize];
                if part.ins[usize::from(pin)].0 != NONE { return None; }
                part.ins[usize::from(pin)] = (net, off);
                parts.push(i);
                let g = &self.lib[usize::from(part.g)];
                for (q, &(a, b, d)) in g.outs.iter().enumerate() {
                    let by = &g.delays[q];
                    if g.kind == PASS {
                        todo.push((neighbour((part.at.0 + a, part.at.1 + b, d)), off + by[0], false));
                        continue;
                    }
                    let gate = self.gates[&(i, q as u8)];
                    for j in (usize::from(pin)..by.len()).step_by(g.ins.len()) {
                        sinks.push((gate << 2 | j as u32, off + by[j]));
                    }
                }
                continue;
            }
            // Empty tiles: the ships fly on. Another stream may cross.
            let (dx, dy) = STEP[usize::from(d)];
            let (mut a, mut b, mut len) = (x, y, 0u32);
            loop {
                if len == 0 && self.tiles.contains_key(&(a, b)) || self.across[usize::from(d) % 2].set(a, b) { return None; }
                (a, b, len) = (a + dx, b + dy, len + 1);
                if !(0..self.limit).contains(&a) || !(0..self.limit).contains(&b) || self.busy.get(a, b) { break; }
            }
            self.pieces.push(Run { net, off, at: (x, y), len, first: self.count, d, state: 0 });
            self.count = self.count.checked_add(len)?;
            todo.push(((a, b, d), off + 10 * len, false));
        }
        Some((sinks, parts, reach))
    }
}

impl Signals {
    /// Reads the circuit that is in the field now. None if it is anything but known tiles, wires and pixels at rest.
    /// `pixels` are the parts of the field (left, top, right, bottom, in cells) that belong together as one screen pixel.
    pub fn read(e: &mut TileEngine, pixels: &[[f64; 4]]) -> Option<Self> {
        Self::read_at(e, 1, pixels).or_else(|| Self::read_at(e, 0, pixels))
    }
    fn read_at(e: &mut TileEngine, down: usize, pixels: &[[f64; 4]]) -> Option<Self> {
        let lib = library();
        if e.level < 4 { return None; }
        let tile = |leaves: &[u32], w: i32, i: i32| {
            let (x, y) = ((i % w) as usize, (i / w) as usize);
            let r = 2 * w as usize;
            [leaves[2 * y * r + 2 * x], leaves[2 * y * r + 2 * x + 1], leaves[(2 * y + 1) * r + 2 * x], leaves[(2 * y + 1) * r + 2 * x + 1]]
        };
        let blank = [e.empty[0]; 4];
        // Every tile of every gadget at rest, and where in the gadget it is.
        let mut looks: Map<[u32; 4], Vec<(usize, i32)>> = Map::default();
        let mut rest = vec![];
        for (i, g) in lib.iter().enumerate() {
            let leaves = picture(e, g, &[[0; 3]; 2][..g.ins.len()], down);
            let t: Vec<_> = (0..g.w * g.h).map(|j| tile(&leaves, g.w, j)).collect();
            if let Some(first) = t.iter().position(|t| *t != blank) {
                looks.entry(t[first]).or_default().push((i, first as i32));
            }
            rest.push(t);
        }
        // All tiles with something in them.
        let mut filled: Map<(i32, i32), [u32; 4]> = Map::default();
        let mut todo = vec![(e.level, e.root, 0i32, 0i32)];
        while let Some((l, n, x, y)) = todo.pop() {
            if n == e.empty[l] { continue; }
            let c = e.parts(n);
            if l == 1 {
                filled.insert((x, y), c);
                continue;
            }
            for (i, c) in c.into_iter().enumerate() {
                todo.push((l - 1, c, x * 2 + (i as i32 & 1), y * 2 + (i as i32 >> 1)));
            }
        }
        let limit = 1 << (e.level - 1);
        let mut r = Reading { lib, parts: vec![], ports: Map::default(), tiles: Map::default(), pieces: vec![], count: 0, busy: Bits::default(), across: Default::default(), inside: Map::default(), blobs: vec![], runs: Map::default(), gates: Map::default(), limit };
        let mut ships: Map<Port, u8> = Map::default();
        let mut flying: Map<[u32; 4], Option<[u8; 4]>> = Map::default();
        let mut odd = vec![];
        let mut found = vec![];
        let mut covered: Map<(i32, i32), ()> = Map::default();
        for (&(x, y), c) in &filled {
            for &(i, first) in looks.get(c).into_iter().flatten() {
                let g = &r.lib[i];
                let (ox, oy) = (x - first % g.w, y - first / g.w);
                if (0..g.w * g.h).all(|j| *filled.get(&(ox + j % g.w, oy + j / g.w)).unwrap_or(&blank) == rest[i][j as usize]) {
                    (0..g.w * g.h).for_each(|j| { covered.insert((ox + j % g.w, oy + j / g.w), ()); });
                    found.push((i, ox, oy));
                }
            }
        }
        if found.is_empty() { return None; }
        for (&(x, y), c) in &filled {
            if covered.contains_key(&(x, y)) { continue; }
            match flying.entry(*c).or_insert_with(|| only_ships(e, c, down as i32)) {
                Some(b) => b.iter().enumerate().filter(|(_, b)| **b != 0).for_each(|(d, &b)| { ships.insert((x, y, d as u8), b); }),
                None => odd.push((x, y)),
            }
        }
        // A screen pixel is one blob, with everything that is in it.
        let mut boxes: Vec<[i32; 4]> = pixels.iter().map(|p| p.map(|v| (v / 150.).floor() as i32 + limit / 2)).collect();
        let mut taken: Map<(i32, i32), ()> = Map::default();
        for b in &boxes {
            for y in b[1]..b[3] { for x in b[0]..b[2] { taken.insert((x, y), ()); } }
        }
        odd.retain(|p| !taken.contains_key(p));
        // Other unknown tiles close to each other make one blob.
        let mut group: Map<(i32, i32), u32> = Map::default();
        for &(x, y) in &odd { group.insert((x >> 2, y >> 2), NONE); }
        for k in group.keys().copied().collect::<Vec<_>>() {
            if group[&k] != NONE { continue; }
            let id = boxes.len() as u32;
            boxes.push([i32::MAX, i32::MAX, i32::MIN, i32::MIN]);
            let mut todo = vec![k];
            while let Some((x, y)) = todo.pop() {
                match group.get_mut(&(x, y)) {
                    Some(g) if *g == NONE => *g = id,
                    _ => continue,
                }
                for i in 0..9 { todo.push((x + i % 3 - 1, y + i / 3 - 1)); }
            }
        }
        for &(x, y) in &odd {
            let b = &mut boxes[group[&(x >> 2, y >> 2)] as usize];
            *b = [b[0].min(x), b[1].min(y), b[2].max(x + 1), b[3].max(y + 1)];
        }
        let mut kinds: HashMap<Vec<u32>, u32> = HashMap::new();
        let mut contents: Vec<Vec<u32>> = vec![];
        for (i, b) in boxes.iter().enumerate() {
            let (w, h) = (b[2] - b[0], b[3] - b[1]);
            if w > 400 || h > 400 { return None; }
            let mut leaves = vec![e.empty[0]; (4 * w * h) as usize];
            for y in b[1]..b[3] {
                for x in b[0]..b[2] {
                    if r.inside.insert((x, y), i as u32).is_some() { return None; }
                    r.busy.set(x, y);
                    if let Some(c) = filled.get(&(x, y)) {
                        for (j, &c) in c.iter().enumerate() {
                            leaves[(((y - b[1]) * 2 + (j as i32 >> 1)) * 2 * w + (x - b[0]) * 2 + (j as i32 & 1)) as usize] = c;
                        }
                    }
                }
            }
            leaves.push(w as u32);
            let n = contents.len() as u32;
            let kind = *kinds.entry(leaves.clone()).or_insert_with(|| { leaves.pop(); contents.push(leaves); n });
            r.blobs.push(Blob { at: (b[0], b[1]), size: (w, h), kind, ins: vec![], now: kind });
        }
        // The gadgets outside blobs, and their gates.
        let mut kind = vec![];
        let mut sources = vec![];
        // Neighbours in the field become neighbours in memory.
        found.sort_unstable_by_key(|&(i, x, y)| (y >> 4, x >> 4, y, x, i));
        for (i, x, y) in found {
            if r.inside.contains_key(&(x, y)) { continue; }
            let (n, g) = (r.parts.len() as u32, &r.lib[i]);
            for (j, &(a, b, d)) in g.ins.iter().enumerate() { r.ports.insert((x + a, y + b, d), (n, j as u8)); }
            for j in 0..g.w * g.h {
                if r.tiles.insert((x + j % g.w, y + j / g.w), n).is_some() { return None; }
                r.busy.set(x + j % g.w, y + j / g.w);
            }
            if g.kind != PASS {
                for (q, &(a, b, d)) in g.outs.iter().enumerate() {
                    r.gates.insert((n, q as u8), kind.len() as u32);
                    kind.push(match (g.kind, q) { (HALF_ADDER, 0) => SUM, (HALF_ADDER, _) => AND, (k, _) => k });
                    sources.push((neighbour((x + a, y + b, d)), false));
                }
            }
            r.parts.push(Part { g: i as u16, at: (x, y), ins: [(NONE, 0); 2], now: 0 });
        }
        // Ships in one line with nothing but empty tiles in between belong to the same stream.
        let mut starts: Vec<Port> = ships.keys().copied().filter(|&(x, y, d)| {
            let (dx, dy) = STEP[usize::from(d)];
            !ships.contains_key(&(x - dx, y - dy, d))
        }).collect();
        let order = |&(x, y, d): &Port| { let (dx, dy) = STEP[usize::from(d)]; (d, if d % 2 == 0 { y } else { x }, x * dx + y * dy) };
        starts.sort_unstable_by_key(order);
        let mut before: Option<Port> = None;
        for &(x, y, d) in &starts {
            let q = order(&(x, y, d));
            let (dx, dy) = STEP[usize::from(d)];
            let joined = before.is_some_and(|b| {
                let o = order(&b);
                (o.0, o.1) == (q.0, q.1) && (1..=q.2 - o.2).all(|i| !r.busy.get(x + dx - dx * i, y + dy - dy * i))
            });
            before = Some((x, y, d));
            if joined { continue; }
            r.runs.insert((x, y, d), kind.len() as u32);
            kind.push(PASS);
            sources.push(((x, y, d), true));
        }
        // A wire that comes from behind must stop there.
        for &(x, y, _) in r.runs.keys() { r.busy.set(x, y); }
        // Gate n drives net n; one more net is never on.
        let mut nets = vec![];
        let mut sinks = vec![];
        let mut from = vec![];
        let mut run_from = vec![];
        let mut run_from_end = 0;
        for (n, &(p, own)) in sources.iter().enumerate() {
            let (s, parts, reach) = r.follow(n as u32, p, own)?;
            run_from.push(run_from_end);
            run_from_end = r.pieces.len() as u32;
            from.push(sinks.len() as u32);
            sinks.extend(s);
            nets.push(Net { on: false, changes: vec![], reach: reach + 400, parts, moved: true, seen: 0 });
        }
        let off = nets.len() as u32;
        from.extend([sinks.len() as u32; 2]);
        run_from.extend([run_from_end; 2]);
        let lines = Lines::new(&r.pieces);
        (r.across, r.busy) = Default::default();
        nets.push(Net { on: false, changes: vec![], reach: 0, parts: vec![], moved: true, seen: 0 });
        r.parts.iter_mut().for_each(|p| p.ins.iter_mut().for_each(|i| if i.0 == NONE { i.0 = off }));
        // Ships that are on their way: the net was on when they left. Times start late enough to look back.
        let begin = nets.iter().map(|n| n.reach).max().unwrap() * 4 + 1000 & !1;
        let mut left: Map<u32, Vec<u64>> = Map::default();
        for (&(x, y, d), bits) in &ships {
            if r.inside.contains_key(&(x, y)) { return None; }
            let (i, k) = lines.find(&r.pieces, (x, y), d % 2 == 1).filter(|&(i, _)| r.pieces[i as usize].d == d)?;
            let (net, by) = (r.pieces[i as usize].net, r.pieces[i as usize].off + 10 * k);
            for i in (0..5).filter(|i| bits >> i & 1 == 1) {
                left.entry(net).or_default().push(begin - u64::from(d % 2) - u64::from(by) - 2 * i);
            }
        }
        for (net, mut t) in left {
            t.sort_unstable();
            for (i, &v) in t.iter().enumerate() {
                if i == 0 || t[i - 1] + 2 != v { nets[net as usize].changes.push(v); }
                if t.get(i + 1) != Some(&(v + 2)) { nets[net as usize].changes.push(v + 2); }
            }
        }
        let far = sinks.iter().map(|s| s.1).max().unwrap_or(1).max(64);
        let size = (far as usize + 8).next_power_of_two();
        let big = r.blobs.iter().map(|b| b.size.0 + b.size.1).max().unwrap_or(0);
        let span = (big as u64 * 20).next_power_of_two();
        for b in &r.blobs {
            for &(_, n, by) in &b.ins { let n = &mut nets[n as usize]; n.reach = n.reach.max(u64::from(by) + 2 * span + 400); }
        }
        // The same order for all blobs, so that they can share what was worked out.
        r.blobs.iter_mut().for_each(|b| b.ins.sort_unstable_by_key(|i| i.0));
        let steady = contents.len();
        let mut s = Signals {
            criers: vec![], crier_of: vec![], echoes: vec![], ears: vec![], ear_of: vec![],
            lib: r.lib, down, gates: kind.iter().map(|k| k << 4).collect(), kind, nets, from, log: vec![], full: 1 << 18, reach: 0, sinks,
            wheel: Wheel { first: vec![NONE; size], busy: vec![0; size.div_ceil(64)], items: vec![], free: NONE }, time: begin, start: begin,
            loops: vec![], controls: vec![], parity: sources.iter().map(|s| u64::from(s.0.2 % 2)).collect(), in_loop: Map::default(), taps: vec![], role: vec![], parts: r.parts, tiles: r.tiles, cells: vec![0; r.count as usize], runs: r.pieces, run_from, lines, wire_looks: vec![NONE; 256], blobs: r.blobs, level: e.level, pictures: vec![], known: Map::default(), both: Map::default(),
            stories: Map::default(), contents, steady, span, blob_nodes: Map::default(), root: 0, epoch: e.epoch,
            dirty: (0..e.level).map(|_| Bits::default()).collect(),
        };
        s.find_loops();
        s.find_controls();
        let odd: Vec<bool> = sources.iter().map(|s| s.0.2 % 2 == 1).collect();
        s.find_criers(|_, g| begin + if odd[g] { 1 } else { 2 });
        // The ships on their way will arrive.
        for n in 0..s.nets.len() {
            for i in s.from[n]..s.from[n + 1] {
                let (to, by) = s.sinks[i as usize];
                for &c in &s.nets[n].changes {
                    if c + u64::from(by) <= begin { return None; }
                    s.wheel.put(c + u64::from(by), to);
                }
            }
            if s.crier_of[n] != NONE {
                let k = s.crier_of[n] as usize;
                s.criers[k].times = s.nets[n].changes.iter().copied().collect();
            }
            s.log.extend(s.nets[n].changes.iter().map(|&c| (c, n as u32)));
        }
        s.log.sort_unstable();
        s.reach = s.nets.iter().map(|n| n.reach).max().unwrap();
        // A NOT gate starts to send at the first chance.
        for g in 0..s.kind.len() {
            if s.gates[g] >> 4 & 7 == NOT {
                let odd = s.sources_odd(&sources, g);
                s.switch(g as u32, begin + if odd { 1 } else { 2 });
            }
        }
        // Filled in at the start, it must give back exactly the field it was read from.
        let was = e.root;
        s.fill(e, begin).ok()?;
        (e.root == was).then_some(s)
    }
    /// Finds the loops, and takes the wires inside them out of the ordinary work.
    fn find_loops(&mut self) {
        self.role = vec![NONE; self.kind.len()];
        for a in 0..self.kind.len() as u32 {
            if self.kind[a as usize] != AND { continue; }
            let out = |g: u32| if self.gates[g as usize] >> 4 == SPECIAL { vec![] } else { self.sinks[self.from[g as usize] as usize..self.from[g as usize + 1] as usize].to_vec() };
            let &[(b, d1)] = &out(a)[..] else { continue };
            let &[(x, d2)] = &out(b >> 2)[..] else { continue };
            if self.kind[(b >> 2) as usize] != OR || self.kind[(x >> 2) as usize] != OR { continue; }
            let from_x = out(x >> 2);
            let Some(&(back, d0)) = from_x.iter().find(|s| s.0 >> 2 == a) else { continue };
            let length = u64::from(d0 + d1 + d2);
            if length < 2000 || length % 2 != 0 || back & 3 > 1 { continue; }
            let taps: Vec<_> = from_x.iter().copied().filter(|s| s.0 >> 2 != a).collect();
            if taps.iter().any(|t| self.kind[(t.0 >> 2) as usize] != AND || self.role[(t.0 >> 2) as usize] != NONE) { continue; }
            let k = self.loops.len() as u32;
            // The parity of the times at x, from the part it belongs to: all changes of a net are an even time apart.
            let odd = self.parity[(x >> 2) as usize];
            self.loops.push(Loop { delay: [d0.into(), d1.into(), d2.into()], length, odd, ring: vec![false; length as usize / 2], done: self.start, control: [false; 3], coming: Default::default(), before: Default::default() });
            for (i, g) in [a, b >> 2, x >> 2].into_iter().enumerate() {
                self.in_loop.insert(g, (k, i as u8));
                self.role[g as usize] = k << 3 | i as u32;
                self.gates[g as usize] = SPECIAL << 4;
            }
            for (t, d) in taps {
                self.role[(t >> 2) as usize] = (self.taps.len() as u32) << 3 | 3;
                self.gates[(t >> 2) as usize] = SPECIAL << 4;
                self.taps.push(Tap { looped: k, delay: d.into(), pin: (t & 3) as u8, next: 0 });
            }
        }
    }
    fn find_controls(&mut self) {
        let off = self.nets.len() as u32 - 1;
        self.controls = vec![[(off, 0); 3]; self.loops.len()];
        for n in 0..self.nets.len() as u32 {
            if self.in_loop.contains_key(&n) { continue; }
            for i in self.from[n as usize]..self.from[n as usize + 1] {
                let (to, by) = self.sinks[i as usize];
                let r = self.role[(to >> 2) as usize];
                if r != NONE && r & 7 < 3 {
                    self.controls[(r >> 3) as usize][(r & 7) as usize] = (n, by);
                    let back = 2 * self.loops[(r >> 3) as usize].length + u64::from(by) + 400;
                    let n = &mut self.nets[n as usize];
                    n.reach = n.reach.max(back);
                }
            }
        }
    }
    /// Finds the AND gates that can doze, and takes those connections out of the ordinary ones.
    fn find_criers(&mut self, starts: impl Fn(&Self, usize) -> u64) {
        let gates = self.kind.len();
        self.ear_of = vec![NONE; gates];
        self.crier_of = vec![NONE; self.nets.len()];
        // Where the inputs of every plain AND gate come from, and how many there are behind each net, also through a NOT gate.
        let mut comes = vec![[NONE; 2]; gates];
        let plain = |s: &Self, to: u32| to != NONE && s.gates[(to >> 2) as usize] >> 4 == AND && to & 3 < 2;
        let out = |s: &Self, n: usize| s.from[n] as usize..s.from[n + 1] as usize;
        for n in 0..self.nets.len() {
            for i in out(self, n) {
                let to = self.sinks[i].0;
                if plain(self, to) { comes[(to >> 2) as usize][(to & 3) as usize] = n as u32; }
            }
        }
        let echo = |s: &Self, g: usize| s.gates[g] >> 4 == NOT && !out(s, g).is_empty() && out(s, g).all(|i| plain(s, s.sinks[i].0));
        let mut many: Vec<(usize, u32)> = (0..self.nets.len()).map(|n| (out(self, n).map(|i| {
            let to = self.sinks[i].0;
            if plain(self, to) { 1 } else if echo(self, (to >> 2) as usize) { out(self, (to >> 2) as usize).len() } else { 0 }
        }).sum::<usize>(), n as u32)).filter(|q| q.0 >= 2).collect();
        many.sort_unstable_by(|a, b| b.cmp(a));
        let mut gone = vec![false; self.nets.len()];
        for (_, n) in many {
            if gone[n as usize] { continue; }
            let k = self.criers.len() as u32;
            let mut c = Crier { net: n, times: Default::default(), farthest: 0, awake: vec![] };
            for i in out(self, n as usize) {
                let (to, by) = self.sinks[i];
                if to == NONE { continue; }
                let g = (to >> 2) as usize;
                let fits = |s: &Self, to: u32, me: u32| {
                    let q = comes[(to >> 2) as usize];
                    plain(s, to) && s.ear_of[(to >> 2) as usize] == NONE && !q.contains(&NONE) && q[(1 - (to & 3)) as usize] != me
                };
                if fits(self, to, n) {
                    self.hears(to, k, by, 0, &mut c);
                    self.sinks[i].0 = NONE;
                } else if echo(self, g) && self.crier_of[g] == NONE && out(self, g).all(|i| fits(self, self.sinks[i].0, g as u32)) {
                    let start = starts(self, g);
                    for i in out(self, g) {
                        let (to, more) = self.sinks[i];
                        self.hears(to, k, by + more, start + u64::from(more), &mut c);
                        self.wheel.put(start + u64::from(more), to);
                        self.sinks[i].0 = NONE;
                    }
                    self.echoes.push((g as u32, n, by));
                    self.gates[g] = PASS << 4;
                    gone[g] = true;
                    self.sinks[i].0 = NONE;
                    let reach = self.nets[g].reach + u64::from(by);
                    self.nets[n as usize].reach = self.nets[n as usize].reach.max(reach);
                }
            }
            if c.farthest > 0 {
                self.crier_of[n as usize] = k;
                self.criers.push(c);
            }
        }
        let old = std::mem::take(&mut self.sinks);
        let from = std::mem::take(&mut self.from);
        for n in 0..self.nets.len() {
            self.from.push(self.sinks.len() as u32);
            self.sinks.extend(old[from[n] as usize..from[n + 1] as usize].iter().copied().filter(|q| q.0 != NONE));
        }
        self.from.push(self.sinks.len() as u32);
    }
    fn hears(&mut self, to: u32, crier: u32, by: u32, not: u64, c: &mut Crier) {
        let g = (to >> 2) as usize;
        self.gates[g] = DOZING << 4 | self.gates[g] & 15;
        self.ear_of[g] = self.ears.len() as u32;
        self.ears.push(Ear { crier, by, pin: (to & 3) as u8, not, gate: g as u32, place: NONE });
        c.farthest = c.farthest.max(by.into());
    }
    /// What a crier sent out at time `t` or before.
    #[inline]
    fn heard(&self, crier: u32, t: u64) -> bool {
        let c = &self.criers[crier as usize];
        let mut on = self.gates[c.net as usize] & ON != 0;
        for &x in c.times.iter().rev() {
            if x <= t { break; }
            on = !on;
        }
        on
    }
    /// A change reaches a dozing gate. False if it does not matter.
    #[inline]
    fn doze(&mut self, g: usize, pin: u8, t: u64) -> bool {
        let e = self.ear_of[g];
        let Ear { crier, by, pin: ear, place, not, .. } = self.ears[e as usize];
        let value = |s: &mut Self| {
            let v = if not == 0 { s.heard(crier, t - u64::from(by)) } else { t >= not && !s.heard(crier, t - u64::from(by)) };
            s.gates[g] = s.gates[g] & !(1 << ear) | u8::from(v) << ear;
        };
        if pin == ear {
            if self.gates[g] >> (1 - ear) & 1 == 0 { return false; }
            value(self);
            return true;
        }
        self.gates[g] ^= 1 << pin;
        if self.gates[g] >> pin & 1 == 1 {
            // It wakes up: what does the crier say now, and what is on its way?
            value(self);
            let c = &mut self.criers[crier as usize];
            for &x in c.times.iter().rev() {
                if x + u64::from(by) <= t { break; }
                self.wheel.put(x + u64::from(by), (g as u32) << 2 | u32::from(ear));
            }
            if not > t { self.wheel.put(not, (g as u32) << 2 | u32::from(ear)); }
            self.ears[e as usize].place = c.awake.len() as u32;
            c.awake.push(e);
        } else {
            let c = &mut self.criers[crier as usize];
            c.awake.swap_remove(place as usize);
            if let Some(&m) = c.awake.get(place as usize) { self.ears[m as usize].place = place; }
        }
        true
    }
    /// A change reaches a gate of a loop or a tap. True if the gate must be looked at.
    fn special(&mut self, g: usize, pin: u8, t: u64) -> bool {
        let r = self.role[g];
        if r & 7 < 3 {
            self.loops[(r >> 3) as usize].hears((r & 7) as u8, t);
            return false;
        }
        let tap = &mut self.taps[(r >> 3) as usize];
        if pin == tap.pin {
            if t != tap.next { return false; }
        } else {
            self.gates[g] ^= 1 << pin;
        }
        if self.gates[g] >> (1 - tap.pin) & 1 == 0 {
            tap.next = 0;
            return true;
        }
        // Listening: the value now, and when it changes next, or when to look again.
        let l = &mut self.loops[tap.looped as usize];
        l.settle(t);
        let from = t - tap.delay;
        let from = from - (from + l.odd) % 2;
        let v = l.x(from);
        let mut u = from + 2;
        while u < l.done && l.x(u) == v { u += 2; }
        if u >= l.done { u = u.min(l.done + (l.done + l.odd) % 2); }
        self.gates[g] = self.gates[g] & !(1 << tap.pin) | u8::from(v) << tap.pin;
        tap.next = u + tap.delay;
        let next = tap.next;
        self.wheel.put(next, (g as u32) << 2 | u32::from(tap.pin));
        true
    }
    /// What came past a point of a net, newest first, one bit per tick.
    fn window(&self, n: u32, t: i64, count: usize) -> Window {
        let Some(&(k, which)) = self.in_loop.get(&n) else { return self.nets[n as usize].window(t, count) };
        let l = &self.loops[k as usize];
        let mut o = [0; 3];
        // The control wires, seen from the gate they lead to.
        let side = |i: u8, t: i64| { let (n, by) = self.controls[k as usize][usize::from(i)]; self.nets[n as usize].at(t - i64::from(by)).1 };
        let x = |t: i64| t >= self.start as i64 && l.x(t as u64);
        let a = |t: i64| side(0, t) && x(t - l.delay[0] as i64);
        for i in 0..count {
            let t = t - 2 * i as i64;
            let v = match which { 0 => a(t), 1 => side(1, t) || a(t - l.delay[1] as i64), _ => x(t) };
            if v { o[i / 64] |= 1 << (i % 64); }
        }
        o
    }
    /// The same for many ticks: `n` bits going back from time `t`, into `o` (which is zero).
    fn loop_bits(&self, n: u32, t: i64, count: usize, o: &mut [u64]) {
        for i in (0..count).step_by(64) {
            o[i / 64] = self.window(n, t - 2 * i as i64, (count - i).min(64))[0];
        }
    }
    /// The number of the picture of a tile of wire.
    fn wire_look(&mut self, e: &TileEngine, d: u8, v: u8) -> u32 {
        let i = usize::from(d) << 6 | usize::from(v);
        if self.wire_looks[i] == NONE {
            let g = self.lib.len() - 4 + usize::from(d);
            self.pictures.push(picture(e, &self.lib[g], &[[v.into(), 0, 0]], self.down));
            self.wire_looks[i] = self.pictures.len() as u32 - 1;
        }
        self.wire_looks[i]
    }
    fn sources_odd(&self, sources: &[(Port, bool)], g: usize) -> bool {
        sources[g].0.2 % 2 == 1
    }

    /// The output of a gate changes: tell everyone who is connected, each at its own time.
    #[inline(always)]
    fn switch(&mut self, g: u32, t: u64) {
        self.gates[g as usize] ^= ON;
        self.log.push((t, g));
        for &(to, by) in &self.sinks[self.from[g as usize] as usize..self.from[g as usize + 1] as usize] {
            self.wheel.put(t + u64::from(by), to);
        }
        let k = self.crier_of[g as usize];
        if k != NONE {
            let c = &mut self.criers[k as usize];
            while c.times.front().is_some_and(|&x| x + c.farthest + 2 < t) { c.times.pop_front(); }
            c.times.push_back(t);
            for &e in &c.awake {
                let e = &self.ears[e as usize];
                self.wheel.put(t + u64::from(e.by), e.gate << 2 | u32::from(e.pin));
            }
        }
    }

    /// Forgets changes that nobody can see any more, but not which nets they were in.
    fn tidy(&mut self) {
        let old = self.log.partition_point(|l| l.0 + self.reach < self.time);
        for (_, n) in self.log.drain(..old) { self.nets[n as usize].moved = true; }
        self.full = (self.log.len() * 2).max(1 << 18);
    }

    /// Passes changes on until half tick `end`, or until time is up or somebody asks to stop.
    fn run(&mut self, e: &TileEngine, end: u64, until: Option<(Instant, Duration)>) {
        let mask = self.wheel.first.len() as u64 - 1;
        let mut touched: Vec<u32> = vec![];
        let mut count = 0u32;
        while self.time < end {
            // The next half tick with something to do.
            let t = self.time + 1;
            let i = (t & mask) as usize;
            let w = self.wheel.busy[i / 64] >> (i % 64);
            if w == 0 {
                self.time = (t + 63 - i as u64 % 64).min(end);
                continue;
            }
            let t = t + u64::from(w.trailing_zeros());
            if t > end {
                self.time = end;
                break;
            }
            let i = (t & mask) as usize;
            self.wheel.busy[i / 64] &= !(1 << (i % 64));
            let mut k = std::mem::replace(&mut self.wheel.first[i], NONE);
            while k != NONE {
                let (v, next) = self.wheel.items[k as usize];
                self.wheel.items[k as usize].1 = self.wheel.free;
                self.wheel.free = k;
                k = next;
                let g = (v >> 2) as usize;
                let kind = self.gates[g] >> 4 & 7;
                if kind == SPECIAL {
                    if !self.special(g, (v & 3) as u8, t) { continue; }
                } else if kind == DOZING {
                    if !self.doze(g, (v & 3) as u8, t) { continue; }
                } else {
                    self.gates[g] ^= 1 << (v & 3);
                }
                touched.push(g as u32);
            }
            // All inputs have changed; a gate that is here twice does nothing the second time.
            for &g in &touched {
                let s = self.gates[g as usize];
                if OUTPUT[usize::from(s & 127)] != (s & ON != 0) {
                    self.switch(g, t);
                }
            }
            touched.clear();
            self.time = t;
            count += 1;
            if count & 1023 == 0 {
                if self.log.len() > self.full {
                    self.tidy();
                }
                if e.token.is_cancelled() || until.is_some_and(|(from, limit)| from.elapsed() > limit) {
                    // Stop at a whole tick.
                    return self.run(e, ((t + 2) & !1).min(end), None);
                }
            }
        }
    }
    /// Gives every net the changes that can still be seen at time `t`.
    fn look_back(&mut self, t: u64) {
        self.tidy();
        for n in &mut self.nets {
            n.moved |= !n.changes.is_empty();
            n.changes.clear();
        }
        for (n, g) in self.nets.iter_mut().zip(&self.gates) { n.on = g & ON != 0; }
        for &(c, n) in &self.log {
            let n = &mut self.nets[n as usize];
            n.moved = true;
            if c + n.reach >= t { n.changes.push(c); }
        }
        // What the NOT gates did that nobody listened to.
        for &(n, c, by) in &self.echoes {
            let by = u64::from(by);
            let start = self.start + 1 + (self.parity[n as usize] ^ 1);
            let mut own = std::mem::take(&mut self.nets[n as usize].changes);
            let from = &self.nets[c as usize];
            let old = t.saturating_sub(self.nets[n as usize].reach);
            // On since the start, and then the opposite of the crier.
            if start >= old && start <= self.time { own.push(start); }
            own.extend(from.changes.iter().map(|&x| x + by).filter(|&x| x > start && x >= old && x <= self.time));
            let off = from.at((self.time as i64) - by as i64).1;
            let me = &mut self.nets[n as usize];
            me.on = self.time >= start && !off;
            let now = own.len() as u32 * 2 + u32::from(me.on);
            me.moved |= !own.is_empty() || me.seen != now;
            me.seen = now;
            me.changes = own;
        }
    }

    /// Half ticks since the start.
    pub fn now(&self) -> u64 {
        self.time - self.start
    }

    /// The content of a gadget at time `t`, as a number in `pictures`.
    fn look(&mut self, e: &TileEngine, i: u32, t: u64) -> u32 {
        let p = &self.parts[i as usize];
        let g = &self.lib[usize::from(p.g)];
        let mut win = [[0; 3]; 2];
        for (j, port) in g.ins.iter().enumerate() {
            let odd = i64::from(port.2 % 2);
            let (n, by) = p.ins[j];
            win[j] = self.window(n, t as i64 - odd - i64::from(by), g.memory + 1 - odd as usize);
        }
        let key = [u64::from(p.g) | win[1][0] << 8, win[0][0], win[0][1], win[0][2]];
        if let Some(&k) = self.known.get(&key) {
            return k;
        }
        let k = self.pictures.len() as u32;
        self.pictures.push(picture(e, g, &win[..g.ins.len()], self.down));
        self.known.insert(key, k);
        k
    }

    fn mark(&mut self, l: usize, x: i32, y: i32) {
        let (mut x, mut y) = (x, y);
        for l in l..self.level {
            if self.dirty[l].set(x, y) { return; }
            (x, y) = (x >> 1, y >> 1);
        }
    }

    /// Looks at a piece of wire again at time `t`, all of its tiles in one go.
    fn look_along(&mut self, i: usize, t: u64, all: bool, looped: bool, scratch: &mut Vec<u64>) {
        let r = &self.runs[i];
        let odd = r.d % 2;
        let see = 6 - usize::from(odd);
        let (net, at, len, d, first, state) = (r.net, r.at, r.len as usize, r.d, r.first as usize, r.state);
        let (t, n) = (t as i64 - i64::from(odd) - i64::from(r.off), 5 * len + 1);
        if !looped {
            let q = &self.nets[net as usize];
            let ((a, v), (b, _)) = (q.at(t), q.at(t - 2 * n as i64));
            let new = if a == b { u8::from(v) } else { 2 };
            if new == state && new != 2 && !all { return; }
            self.runs[i].state = new;
            if new == 0 && all { self.cells[first..first + len].fill(0); return; }
        }
        scratch.clear();
        scratch.resize(n / 64 + 2, 0);
        if looped { self.loop_bits(net, t, n, scratch); } else { self.nets[net as usize].bits(t, n, scratch); }
        let (dx, dy) = STEP[usize::from(d)];
        for k in 0..len {
            let (w, s) = (5 * k / 64, 5 * k % 64);
            let v = (scratch[w] >> s | if s > 0 { scratch[w + 1] << (64 - s) } else { 0 }) as u8 & ((1 << see) - 1);
            if self.cells[first + k] != v || all && v != 0 {
                self.cells[first + k] = v;
                self.mark(1, at.0 + k as i32 * dx, at.1 + k as i32 * dy);
            }
        }
    }

    /// Fills in all cells as they are at half tick `t` (a whole tick) and puts them into the engine.
    fn fill(&mut self, e: &mut TileEngine, t: u64) -> Result<(), Stop> {
        let mut scratch = vec![];
        for _ in 0..3 {
            let all = self.root == 0 || self.epoch != e.epoch;
            if all {
                self.blob_nodes.clear();
                self.epoch = e.epoch;
            }
            self.look_back(t);
            self.loops.iter_mut().for_each(|l| l.settle(t + 1));
            for n in 0..self.nets.len() {
                if !all && !self.nets[n].moved && !self.in_loop.contains_key(&(n as u32)) { continue; }
                self.nets[n].moved = false;
                let parts = std::mem::take(&mut self.nets[n].parts);
                for &i in &parts {
                    let k = self.look(e, i, t);
                    let p = &mut self.parts[i as usize];
                    if k != p.now || all {
                        p.now = k;
                        let ((x, y), g) = (p.at, &self.lib[usize::from(p.g)]);
                        let g = (g.w, g.h);
                        for j in 0..g.0 * g.1 { let (a, b) = (x + j % g.0, y + j / g.0); self.mark(1, a, b); }
                    }
                }
                self.nets[n].parts = parts;
                let looped = self.in_loop.contains_key(&(n as u32));
                for i in self.run_from[n]..self.run_from[n + 1] { self.look_along(i as usize, t, all, looped, &mut scratch); }
            }
            if all {
                // Also what no signal ever reaches.
                for i in 0..self.parts.len() as u32 {
                    let k = self.look(e, i, t);
                    let p = &mut self.parts[i as usize];
                    p.now = k;
                    let ((x, y), g) = (p.at, &self.lib[usize::from(p.g)]);
                    let g = (g.w, g.h);
                    for j in 0..g.0 * g.1 { let (a, b) = (x + j % g.0, y + j / g.0); self.mark(1, a, b); }
                }
            }
            let mut new = vec![];
            for b in 0..self.blobs.len() {
                let k = self.blob(e, b, t)?;
                if k != self.blobs[b].now || all {
                    self.blobs[b].now = k;
                    new.push(b as u32);
                }
            }
            if self.epoch != e.epoch {
                self.root = 0; // a clean-up has given everything new numbers
                continue;
            }
            let mut w = e.workers.swap_remove(0);
            e.halt.store(false, Relaxed);
            let root = self.build(e, &mut w, self.level, 0, 0, if all { e.empty[self.level] } else { self.root }, &new);
            e.workers.insert(0, w);
            e.halt.store(false, Relaxed);
            if e.unfit.load(Relaxed) { return Err(Stop::Unfit); }
            if root == 0 {
                self.root = 0;
                e.collect(0.);
                continue;
            }
            self.root = root;
            (e.root, e.level) = (root, self.level);
            // Stories that are not over yet are different ones next time.
            if self.contents.len() > self.steady + 600 {
                self.stories.retain(|_, k| (*k as usize) < self.steady);
                let steady = self.steady;
                let kept: Vec<u32> = self.blobs.iter().map(|b| b.now).collect();
                if kept.iter().all(|&k| (k as usize) < steady) {
                    self.contents.truncate(steady);
                    self.blob_nodes.retain(|k, _| (k.0 as usize) < steady);
                }
            }
            return Ok(());
        }
        Err(Stop::Full)
    }

    fn build(&mut self, e: &TileEngine, w: &mut Worker, l: usize, x: i32, y: i32, was: u32, blobs: &[u32]) -> u32 {
        let dirty = l < self.level && self.dirty[l].take(x, y);
        if l < self.level && !dirty && blobs.is_empty() {
            return was;
        }
        let s = 1i32 << (l - 1);
        let (x0, y0) = (x * s, y * s);
        if let [b] = blobs {
            let b = &self.blobs[*b as usize];
            let (a, c) = (x0 - b.at.0, y0 - b.at.1);
            if a >= 0 && c >= 0 && a + s <= b.size.0 && c + s <= b.size.1 {
                let (k, width) = (b.now, b.size.0);
                return self.blob_node(e, w, k, width, l, a, c);
            }
        }
        if l == 1 {
            if let Some(&i) = self.tiles.get(&(x, y)) {
                let p = &self.parts[i as usize];
                let g = &self.lib[usize::from(p.g)];
                let of = &self.pictures[p.now as usize];
                return e.node(std::array::from_fn(|q| of[(2 * (y - p.at.1) as usize + (q >> 1)) * 2 * g.w as usize + 2 * (x - p.at.0) as usize + (q & 1)]), w);
            }
            let (mut c, mut wire) = ([e.empty[0]; 4], false);
            for up in [false, true] {
                let Some((i, k)) = self.lines.find(&self.runs, (x, y), up) else { continue };
                wire = true;
                let r = &self.runs[i as usize];
                let v = self.cells[(r.first + k) as usize];
                if v == 0 { continue; }
                let look = self.wire_look(e, r.d, v);
                for q in 0..4 {
                    let other = self.pictures[look as usize][q];
                    if other == e.empty[0] { continue; }
                    c[q] = if c[q] == e.empty[0] { other } else {
                        let was = c[q];
                        *self.both.entry((was, other)).or_insert_with(|| {
                            let (a, b) = (&e.leaves.at(was & !LEAF).d, &e.leaves.at(other & !LEAF).d);
                            e.leaf(&std::array::from_fn(|y| [a[y][0] | b[y][0], a[y][1] | b[y][1]]))
                        })
                    };
                }
            }
            if !wire { return was; }
            return e.node(c, w);
        }
        let c = e.parts(was);
        let h = s / 2;
        let k = std::array::from_fn(|i| {
            let (a, b) = (i as i32 & 1, i as i32 >> 1);
            let (p, q) = (x0 + a * h, y0 + b * h);
            let near: Vec<u32> = blobs.iter().copied().filter(|&b| {
                let b = &self.blobs[b as usize];
                b.at.0 < p + h && b.at.1 < q + h && b.at.0 + b.size.0 > p && b.at.1 + b.size.1 > q
            }).collect();
            self.build(e, w, l - 1, 2 * x + a, 2 * y + b, c[i], &near)
        });
        e.node(k, w)
    }

    fn blob_node(&mut self, e: &TileEngine, w: &mut Worker, k: u32, width: i32, l: usize, x: i32, y: i32) -> u32 {
        if l == 1 {
            let (c, r) = (&self.contents[k as usize], 2 * width);
            return e.node([(0, 0), (1, 0), (0, 1), (1, 1)].map(|(a, b)| c[((2 * y + b) * r + 2 * x + a) as usize]), w);
        }
        if let Some(&n) = self.blob_nodes.get(&(k, l as u32, x, y)) {
            return n;
        }
        let h = 1 << (l - 2);
        let c = [(0, 0), (h, 0), (0, h), (h, h)].map(|(a, b)| self.blob_node(e, w, k, width, l - 1, x + a, y + b));
        let n = e.node(c, w);
        if n != 0 {
            self.blob_nodes.insert((k, l as u32, x, y), n);
        }
        n
    }

    /// The content of blob `b` at time `t`, as a number in `contents`.
    fn blob(&mut self, e: &mut TileEngine, b: usize, t: u64) -> Result<u32, Stop> {
        let b = &self.blobs[b];
        let mut story = (b.kind, vec![]);
        for &((_, _, d), n, by) in &b.ins {
            let n = &self.nets[n as usize];
            let to = t as i64 - i64::from(d % 2) - i64::from(by);
            let (k, last) = n.at(to);
            let from = n.changes[..k].partition_point(|&c| (c as i64) <= to - 2 * self.span as i64);
            story.1.push((last ^ ((k - from) % 2 == 1), n.changes[from..k].iter().map(|&c| (to - c as i64) as u32).collect::<Vec<_>>()));
        }
        if story.1.iter().all(|(v, c)| !v && c.is_empty()) {
            return Ok(b.kind);
        }
        if let Some(&k) = self.stories.get(&story) {
            return Ok(k);
        }
        let ports: Vec<Port> = b.ins.iter().map(|&((x, y, d), _, _)| (x - b.at.0, y - b.at.1, d)).collect();
        let size = b.size;
        // First the state before the first change, then what came after.
        let still = story.1.iter().all(|(_, c)| c.is_empty());
        let before = if still { b.kind } else {
            let calm: Story = (story.0, story.1.iter().map(|(v, _)| (*v, vec![])).collect());
            if calm.1.iter().all(|(v, _)| !v) { b.kind } else if let Some(&k) = self.stories.get(&calm) { k } else { self.live(e, calm, b.kind, &ports, size, true)? }
        };
        self.live(e, story, before, &ports, size, still)
    }

    /// Calculates `span` ticks of a blob on its own, with HashLife. Ships that will come in wait in line outside.
    fn live(&mut self, e: &mut TileEngine, story: Story, before: u32, ports: &[Port], (w, h): (i32, i32), still: bool) -> Result<u32, Stop> {
        let mut now = self.contents[before as usize].clone();
        let blank = e.empty[0];
        for _ in 0..if still { 8 } else { 1 } {
            let line = self.span as i32 / 5 + 1;
            let mut l = 4;
            while 1 << (l - 1) < w.max(h) + 2 * line { l += 1; }
            let (ox, oy) = (line, line);
            let mut tiles: Map<(i32, i32), [u32; 4]> = Map::default();
            for y in 0..h {
                for x in 0..w {
                    let c = [(0, 0), (1, 0), (0, 1), (1, 1)].map(|(a, b)| now[((2 * y + b) * 2 * w + 2 * x + a) as usize]);
                    if c != [blank; 4] { tiles.insert((x + ox, y + oy), c); }
                }
            }
            for (&(x, y, d), (first, changes)) in ports.iter().zip(&story.1) {
                // Was a ship due `ago` half ticks before the end?
                let on = |ago: i64| first ^ (changes.iter().filter(|&&c| i64::from(c) >= ago).count() % 2 == 1);
                let (dx, dy) = STEP[usize::from(d)];
                for i in 1..=line {
                    let mut win = 0u64;
                    for j in 0..5 {
                        // The ship j places from the back of the tile reaches the blob 5i - j ticks from the start (half a tick less on level edges).
                        let ago = 2 * (self.span as i64 - i64::from(5 * i - j));
                        if ago >= 0 && on(ago) { win |= 1 << j; }
                    }
                    if win == 0 { continue; }
                    let g = self.lib.len() - 4 + usize::from(d);
                    let key = [g as u64, win, 0, 0];
                    let k = if let Some(&k) = self.known.get(&key) { k } else {
                        self.pictures.push(picture(e, &self.lib[g], &[[win, 0, 0]], self.down));
                        self.known.insert(key, self.pictures.len() as u32 - 1);
                        self.pictures.len() as u32 - 1
                    };
                    let c = &self.pictures[k as usize];
                    let t = tiles.entry((x + ox - i * dx, y + oy - i * dy)).or_insert([blank; 4]);
                    for q in 0..4 {
                        if c[q] != blank {
                            let (a, b) = (e.leaves.at(t[q] & !LEAF).d, &e.leaves.at(c[q] & !LEAF).d);
                            t[q] = e.leaf(&std::array::from_fn(|y| [a[y][0] | b[y][0], a[y][1] | b[y][1]]));
                        }
                    }
                }
            }
            let level_was = e.level;
            e.aside = e.root;
            let mut wk = e.workers.swap_remove(0);
            let mut at: Map<(i32, i32), u32> = tiles.into_iter().map(|(p, c)| (p, e.node(c, &mut wk))).collect();
            for l in 1..l {
                let mut up: Map<(i32, i32), [u32; 4]> = Map::default();
                for ((x, y), n) in at { up.entry((x >> 1, y >> 1)).or_insert([e.empty[l]; 4])[((y & 1) * 2 + (x & 1)) as usize] = n; }
                at = up.into_iter().map(|(p, c)| (p, e.node(c, &mut wk))).collect();
            }
            e.workers.insert(0, wk);
            e.root = at.get(&(0, 0)).copied().unwrap_or(e.empty[l]);
            e.level = l;
            // `span` is a power of two, and a step of 30 * 2^k generations is 2^(k-1) ticks.
            let done = if e.root == 0 { e.halt.store(false, Relaxed); Err(Stop::Full) } else { e.step(self.span.trailing_zeros() + 1) };
            let (root, level) = (e.root, e.level);
            (e.root, e.level) = (std::mem::take(&mut e.aside), level_was);
            if let Err(why) = done {
                return Err(why);
            }
            // Cut the blob out again. Nothing else may be alive.
            let shift = ((1i64 << (level - 1)) - (1i64 << (l - 1))) as i32;
            let (x0, y0) = (2 * ox + shift, 2 * oy + shift);
            let mut new = vec![blank; now.len()];
            let mut todo = vec![(level, root, 0i32, 0i32)];
            while let Some((l, n, x, y)) = todo.pop() {
                if n == e.empty[l] { continue; }
                if l == 0 {
                    let (a, b) = (x - x0, y - y0);
                    if !(0..2 * w).contains(&a) || !(0..2 * h).contains(&b) { return Err(Stop::Unfit); }
                    new[(b * 2 * w + a) as usize] = n;
                    continue;
                }
                for (i, c) in e.parts(n).into_iter().enumerate() { todo.push((l - 1, c, 2 * x + (i as i32 & 1), 2 * y + (i as i32 >> 1))); }
            }
            let same = new == now;
            now = new;
            if same { break; }
        }
        let k = self.contents.len() as u32;
        self.contents.push(now);
        self.stories.insert(story, k);
        if still && k as usize == self.steady { self.steady += 1; }
        Ok(k)
    }

    /// Goes on to `target` half ticks after the start (a whole tick), but no longer than `limit`. Returns where it got.
    pub fn advance(&mut self, e: &mut TileEngine, target: u64, limit: Duration) -> Result<u64, Stop> {
        self.run(e, target + self.start, Some((Instant::now(), limit)));
        if e.token.is_cancelled() { return Err(Stop::Cancelled); }
        Ok(self.now())
    }
    /// Puts the cells of this moment into the engine.
    pub fn show(&mut self, e: &mut TileEngine) -> Result<(), Stop> {
        self.fill(e, self.time)
    }
}

/// Reads a tile that has nothing in it but ships on straight lines: for each direction the last five that came in.
fn only_ships(e: &TileEngine, c: &[u32; 4], down: i32) -> Option<[u8; 4]> {
    let mut f = [[0u64; 3]; 150];
    for (q, &c) in c.iter().enumerate() {
        for (y, r) in e.leaves.at(c & !LEAF).d.iter().enumerate() {
            let v = (u128::from(r[0]) | u128::from(r[1]) << 64) << if q & 1 == 1 { 11 } else { 0 };
            let (o, w) = (&mut f[(q >> 1) * S + y], q & 1);
            o[w] |= v as u64;
            o[w + 1] |= (v >> 64) as u64;
        }
    }
    let mut left: u32 = f.as_flattened().iter().map(|w| w.count_ones()).sum();
    let mut o = [0u8; 4];
    for d in 0..4u8 {
        for i in 0..5 {
            let (x, y) = centre((0, 0, d), false);
            let by = 30 * i + 15 * i32::from(d % 2);
            let (x, y) = (x + by * STEP[usize::from(d)].0, y + by * STEP[usize::from(d)].1);
            let ship = ship_at(d);
            if ship.iter().all(|&(a, b)| { let (x, y) = (x + a, y + b - down); (0..150).contains(&x) && (0..150).contains(&y) && f[y as usize][x as usize / 64] >> (x % 64) & 1 == 1 }) {
                o[usize::from(d)] |= 1 << i;
                left -= 9.min(left);
            }
        }
    }
    (left == 0).then_some(o)
}
/// The ship in the middle of its way at the end of a tick: on an upright edge it is then crossing, on a level one half-way between.
fn ship_at(d: u8) -> Vec<(i32, i32)> {
    if d % 2 == 0 { return SHIP[usize::from(d)].to_vec(); }
    // 30 generations after it crossed the edge, moved back by the 15 cells it flew.
    let mut f = vec![[0u64; 12]; 66];
    let mut g = f.clone();
    for (a, b) in SHIP[usize::from(d)] { f[(b + 32) as usize][1] |= 1 << (a + 32); }
    half_tick(&mut f, &mut g);
    let dy = 15 * STEP[usize::from(d)].1;
    (0..66).flat_map(|y| (0..64).filter(|x| f[y as usize][1] >> x & 1 == 1).map(move |x| (x - 32, y - 32 - dy)).collect::<Vec<_>>()).collect()
}
