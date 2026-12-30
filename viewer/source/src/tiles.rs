//! HashLife on a grid of 75 x 75 blocks instead of powers of two.
//!
//! HashLife is fast when it meets the same block again. Other programs cut the field into squares of
//! 8, 16, 32 ... cells. A circuit built from 150 x 150 tiles never lines up with that, so the same tile looks
//! different at nearly every place. Here two blocks make one tile, and the smallest step is 30 generations,
//! half the period of the signals. The rules are ordinary B3/S23 and the result is the same, cell for cell.
//!
//! Every thread walks the whole calculation in its own order and shares all results, so they rarely do the
//! same work twice and never wait for each other.
use gol_engines::{CancellationToken, Pattern, PatternNode, Picture, platform};
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicUsize, Ordering::{Acquire, Relaxed, Release}};

#[path = "signals.rs"]
pub mod signals;

const S: usize = 75;
/// Generations of the smallest full step.
const T: u32 = 30;
/// Set in the number of a block, to tell it from the number of a node.
const LEAF: u32 = 1 << 31;
const CHUNK: u32 = 4096;
const TOP: usize = 60;
/// The low byte of a tag says which step size a result is for.
const ANY: u32 = 255;
const BUSY: u32 = 254;

#[repr(C, align(32))]
struct Node {
    c: [AtomicU32; 4],
    next: AtomicU32,
    /// The middle half, later. A square of 2 x 2 blocks has two middles because 75 is odd.
    res: AtomicU32,
    res2: AtomicU32,
    /// When it was last used << 8 | step size of `res`; 0 is no result.
    tag: AtomicU32,
}
#[repr(C)]
struct Leaf {
    d: Cells,
    hash: u64,
    next: AtomicU32,
}
type Cells = [[u64; 2]; S];

/// Zeroed memory that only becomes real when it is touched.
struct Region<V> {
    p: *mut V,
    n: usize,
    /// How many of them may have been written.
    used: AtomicUsize,
}
// SAFETY: a region is plain memory; what is shared in it is atomic or written before it is published.
unsafe impl<V> Send for Region<V> {}
unsafe impl<V> Sync for Region<V> {}
impl<V> Region<V> {
    fn new(n: usize) -> Self {
        // All types used here are valid when zero.
        Region { p: platform::take(n * size_of::<V>()).expect("not enough memory").cast(), n, used: AtomicUsize::new(n) }
    }
    #[inline(always)]
    fn at(&self, i: u32) -> &V {
        debug_assert!((i as usize) < self.n);
        // SAFETY: only numbers handed out by the allocators below are used.
        unsafe { &*self.p.add(i as usize) }
    }
    #[inline(always)]
    fn fetch(&self, i: u32) {
        #[cfg(target_arch = "x86_64")]
        // SAFETY: a prefetch cannot fault.
        unsafe {
            std::arch::x86_64::_mm_prefetch::<{ std::arch::x86_64::_MM_HINT_T0 }>(self.p.wrapping_add(i as usize).cast());
        }
        #[cfg(not(target_arch = "x86_64"))]
        let _ = i;
    }
    fn zero(&self) {
        // SAFETY: only called when nothing else is running.
        unsafe { platform::wipe(self.p.cast(), self.n * size_of::<V>(), self.used.load(Relaxed) * size_of::<V>()) };
    }
}
impl<V> Drop for Region<V> {
    fn drop(&mut self) {
        // SAFETY: taken in `new` with this size.
        unsafe { platform::give(self.p.cast(), self.n * size_of::<V>(), self.used.load(Relaxed) * size_of::<V>()) };
    }
}

fn mix(mut h: u64) -> u64 {
    h ^= h >> 32;
    h = h.wrapping_mul(0xd6e8_feb8_6659_fd93);
    h ^= h >> 32;
    h = h.wrapping_mul(0xd6e8_feb8_6659_fd93);
    h ^ h >> 32
}
fn node_hash(c: &[u32; 4]) -> u64 {
    mix((u64::from(c[0]) << 32 | u64::from(c[1])).wrapping_mul(0x9E37_79B9_7F4A_7C15) ^ mix(u64::from(c[2]) << 32 | u64::from(c[3])))
}

// ---- the rule itself: 150 x 150 cells as 3 columns of 64-bit words, many rows at once ----
const ROWS: usize = 2 * S + 2;
type Field = [[u64; ROWS]; 5];

#[inline(always)]
fn generation(a: &Field, b: &mut Field, y0: usize, y1: usize) {
    for w in 1..4 {
        let (l, c, r) = (&a[w - 1], &a[w], &a[w + 1]);
        let n = y1 - y0;
        let row = |v: &'_ [u64; ROWS], d: usize| -> *const u64 { v[y0 + d - 1..][..n].as_ptr() };
        let (l0, l1, l2, c0, c1, c2, r0, r1, r2) = (row(l, 0), row(l, 1), row(l, 2), row(c, 0), row(c, 1), row(c, 2), row(r, 0), row(r, 1), row(r, 2));
        let o = b[w][y0..y1].as_mut_ptr();
        for i in 0..n {
            // SAFETY: all ten slices were checked to hold n words.
            unsafe {
                let (u, m, d) = (*c0.add(i), *c1.add(i), *c2.add(i));
                let (ul, ur) = (u << 1 | *l0.add(i) >> 63, u >> 1 | *r0.add(i) << 63);
                let (ml, mr) = (m << 1 | *l1.add(i) >> 63, m >> 1 | *r1.add(i) << 63);
                let (dl, dr) = (d << 1 | *l2.add(i) >> 63, d >> 1 | *r2.add(i) << 63);
                let (s1, k1) = (ul ^ u ^ ur, (ul & u) | (ur & (ul | u)));
                let (s2, k2) = (dl ^ d ^ dr, (dl & d) | (dr & (dl | d)));
                let (s3, k3) = (ml ^ mr, ml & mr);
                let (s, k4) = (s1 ^ s2 ^ s3, (s1 & s2) | (s3 & (s1 | s2)));
                let twos = k1 ^ k2 ^ k3 ^ k4;
                let four = ((k1 | k2) & (k3 | k4)) | (k1 & k2) | (k3 & k4);
                *o.add(i) = twos & !four & (s | m);
            }
        }
    }
}
#[inline(always)]
fn run_with(f: &mut [Field; 2], t: usize) {
    let (a, b) = f.split_at_mut(1);
    for g in 0..t {
        // Every generation, one more ring of cells stops mattering.
        let (from, to) = if g & 1 == 0 { (&a[0], &mut b[0]) } else { (&b[0], &mut a[0]) };
        generation(from, to, 2 + g, 2 * S - g);
    }
}
#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
unsafe fn run_avx2(f: &mut [Field; 2], t: usize) {
    run_with(f, t);
}
fn run(f: &mut [Field; 2], t: usize) {
    #[cfg(target_arch = "x86_64")]
    if std::is_x86_feature_detected!("avx2") {
        // SAFETY: just checked.
        return unsafe { run_avx2(f, t) };
    }
    run_with(f, t);
}

/// What one thread keeps for itself.
struct Worker {
    id: u32,
    /// Unused node numbers.
    free: std::ops::Range<u32>,
    f: Box<[Field; 2]>,
}

/// Why a step did not finish.
pub enum Stop {
    Cancelled,
    /// Too much of the pattern is irregular for this grid.
    Unfit,
    Full,
}

pub struct TileEngine {
    nodes: Region<Node>,
    heads: Region<AtomicU32>,
    leaves: Region<Leaf>,
    leaf_heads: Region<AtomicU32>,
    used: AtomicU32,
    /// The highest `used` before a clean-up.
    most: u32,
    leaves_used: AtomicU32,
    /// Counts up as nodes are made; tells old results from new ones.
    clock: AtomicU32,
    halt: AtomicBool,
    full: AtomicBool,
    unfit: AtomicBool,
    token: CancellationToken,
    /// A full step is 30 * 2^k generations.
    k: u32,
    empty: Vec<u32>,
    root: u32,
    /// Another field that must survive a clean-up; 0 is none.
    aside: u32,
    level: usize,
    workers: Vec<Worker>,
    epoch: u64,
    /// Live cells per node, for drawing.
    pops: HashMap<u32, f64>,
    pops_epoch: u64,
}

impl Drop for TileEngine {
    fn drop(&mut self) {
        // The numbers only ever grow between two clean-ups, and `most` remembers the highest.
        let n = self.most.max(self.used.load(Relaxed)) as usize;
        self.nodes.used.store((n + 1).min(self.nodes.n), Relaxed);
        self.leaves.used.store((self.leaves_used.load(Relaxed) as usize + 1).min(self.leaves.n), Relaxed);
    }
}

impl TileEngine {
    fn new(mem_mib: u32, cores: usize, token: CancellationToken) -> Self {
        let bytes = u64::from(mem_mib) << 20;
        // One leaf table (an eighth of the memory at most), 32 bytes per node and 4 per list head.
        let nleaf = (bytes / 8 / size_of::<Leaf>() as u64).clamp(1 << 14, 1 << 22) as usize;
        let nnode = ((bytes - bytes / 8) / 38).clamp(1 << 20, 2_000_000_000) as usize;
        let e = TileEngine {
            nodes: Region::new(nnode),
            heads: Region::new((nnode as u64 + 1).next_power_of_two() as usize / if nnode.next_power_of_two() > nnode * 3 / 2 { 2 } else { 1 }),
            leaves: Region::new(nleaf),
            leaf_heads: Region::new(nleaf.next_power_of_two()),
            used: AtomicU32::new(1),
            most: 0,
            leaves_used: AtomicU32::new(1),
            clock: AtomicU32::new(1),
            halt: AtomicBool::new(false),
            full: AtomicBool::new(false),
            unfit: AtomicBool::new(false),
            token,
            k: 0,
            empty: vec![],
            root: 0,
            aside: 0,
            level: 0,
            workers: (0..cores as u32).map(|id| Worker { id, free: 0..0, f: Box::new([[[0; ROWS]; 5]; 2]) }).collect(),
            epoch: 0,
            pops: HashMap::new(),
            pops_epoch: 0,
        };
        e.with_empties()
    }

    fn with_empties(mut self) -> Self {
        let mut w = self.workers.swap_remove(0);
        self.empty.push(self.leaf(&[[0; 2]; S]));
        for l in 0..TOP {
            self.empty.push(self.node([self.empty[l]; 4], &mut w));
        }
        self.workers.insert(0, w);
        self
    }

    // ---- the shared tables ----
    fn leaf(&self, d: &Cells) -> u32 {
        let mut h = 0u64;
        for w in d.as_flattened() {
            h = (h ^ w).wrapping_mul(0x9E37_79B9_7F4A_7C15);
            h ^= h >> 29;
        }
        h = mix(h);
        let head = self.leaf_heads.at((h & (self.leaf_heads.n as u64 - 1)) as u32);
        let find = |mut i: u32, end: u32| {
            while i != end {
                let q = self.leaves.at(i);
                if q.hash == h && q.d == *d {
                    return i;
                }
                i = q.next.load(Relaxed);
            }
            0
        };
        let mut first = head.load(Acquire);
        let i = find(first, 0);
        if i != 0 {
            return i | LEAF;
        }
        let i = self.leaves_used.fetch_add(1, Relaxed);
        if i as usize >= self.leaves.n {
            self.leaves_used.store(self.leaves.n as u32, Relaxed);
            self.unfit.store(true, Relaxed);
            self.halt.store(true, Relaxed);
            return 0;
        }
        // SAFETY: slot `i` belongs to this thread until the exchange below publishes it.
        unsafe {
            let q = self.leaves.p.add(i as usize);
            (*q).d = *d;
            (*q).hash = h;
        }
        loop {
            self.leaves.at(i).next.store(first, Relaxed);
            match head.compare_exchange(first, i, Release, Acquire) {
                Ok(_) => return i | LEAF,
                Err(now) => {
                    let j = find(now, first);
                    if j != 0 {
                        return j | LEAF;
                    }
                    first = now;
                }
            }
        }
    }

    #[inline(always)]
    fn head(&self, h: u64) -> u32 {
        (h & (self.heads.n as u64 - 1)) as u32
    }

    fn node(&self, c: [u32; 4], w: &mut Worker) -> u32 {
        self.node_at(c, self.head(node_hash(&c)), w)
    }

    fn node_at(&self, c: [u32; 4], bucket: u32, w: &mut Worker) -> u32 {
        if c[0] == 0 || c[1] == 0 || c[2] == 0 || c[3] == 0 {
            return 0; // a part of it was not finished
        }
        let head = self.heads.at(bucket);
        let find = |mut i: u32, end: u32| {
            while i != end {
                let q = self.nodes.at(i);
                if (0..4).all(|j| q.c[j].load(Relaxed) == c[j]) {
                    return i;
                }
                i = q.next.load(Relaxed);
            }
            0
        };
        let mut first = head.load(Acquire);
        let i = find(first, 0);
        if i != 0 {
            return i;
        }
        if w.free.is_empty() {
            let a = self.used.fetch_add(CHUNK, Relaxed);
            if a as usize + CHUNK as usize > self.nodes.n {
                self.used.fetch_sub(CHUNK, Relaxed);
                self.full.store(true, Relaxed);
                self.halt.store(true, Relaxed);
                return 0;
            }
            if a / CHUNK % 64 == 0 {
                self.clock.fetch_add(1, Relaxed);
            }
            w.free = a..a + CHUNK;
        }
        let i = w.free.start;
        let q = self.nodes.at(i);
        for j in 0..4 {
            q.c[j].store(c[j], Relaxed);
        }
        q.tag.store(self.clock.load(Relaxed) << 8, Relaxed);
        loop {
            q.next.store(first, Relaxed);
            match head.compare_exchange(first, i, Release, Acquire) {
                Ok(_) => {
                    w.free.start += 1;
                    return i;
                }
                Err(now) => {
                    let j = find(now, first);
                    if j != 0 {
                        q.c[0].store(0, Relaxed);
                        return j;
                    }
                    first = now;
                }
            }
        }
    }

    /// Several nodes at once, so that the memory for all of them is on its way before the first is needed.
    fn node_group<const N: usize>(&self, c: &[[u32; 4]; N], w: &mut Worker) -> [u32; N] {
        let h = c.map(|c| self.head(node_hash(&c)));
        h.iter().for_each(|&h| self.heads.fetch(h));
        h.iter().for_each(|&h| self.nodes.fetch(self.heads.at(h).load(Relaxed)));
        std::array::from_fn(|i| self.node_at(c[i], h[i], w))
    }

    #[inline(always)]
    fn parts(&self, x: u32) -> [u32; 4] {
        let q = self.nodes.at(x);
        std::array::from_fn(|i| q.c[i].load(Relaxed))
    }

    // ---- time ----
    /// Runs 2 x 2 blocks for `t` generations.
    fn run_blocks(&self, c: [u32; 4], t: u32, f: &mut [Field; 2]) {
        for (h, half) in [[c[0], c[1]], [c[2], c[3]]].iter().enumerate() {
            let (p, r) = (&self.leaves.at(half[0] & !LEAF).d, &self.leaves.at(half[1] & !LEAF).d);
            for y in 0..S {
                let o = 1 + h * S + y;
                f[0][1][o] = p[y][0];
                f[0][2][o] = p[y][1] | r[y][0] << 11;
                f[0][3][o] = r[y][0] >> 53 | r[y][1] << 11;
            }
        }
        run(f, t as usize);
    }
    fn cut(&self, f: &Field, m: usize) -> u32 {
        let d = std::array::from_fn(|y| {
            let y = 1 + m + y;
            [f[1][y] >> m | f[2][y] << (64 - m), (f[2][y] >> m | f[3][y] << (64 - m)) & ((1 << 11) - 1)]
        });
        self.leaf(&d)
    }

    /// The middle of a node, not moved in time. Only for l >= 2.
    fn middle(&self, x: u32, w: &mut Worker) -> u32 {
        if x == 0 {
            return 0;
        }
        let c = self.parts(x);
        let k = std::array::from_fn(|i| self.nodes.at(c[i]).c[3 - i].load(Relaxed));
        self.node(k, w)
    }

    #[inline(always)]
    fn known(&self, l: usize, x: u32) -> Result<u32, u32> {
        if x == self.empty[l] {
            return Ok(self.empty[l - 1]);
        }
        let q = self.nodes.at(x);
        let t = q.tag.load(Acquire);
        let want = if l as u32 - 1 <= self.k { ANY } else { self.k };
        if t & 255 != want {
            return Err(t & 255);
        }
        let now = self.clock.load(Relaxed);
        if t >> 8 != now {
            q.tag.store(now << 8 | want, Release);
        }
        Ok(q.res.load(Relaxed))
    }

    /// The middle half of node x, min(2^(l-1), 2^k) small steps later. 0 when stopped.
    fn result(&self, l: usize, x: u32, w: &mut Worker) -> u32 {
        if x == 0 {
            return 0;
        }
        if let Ok(r) = self.known(l, x) {
            return r;
        }
        if self.halt.load(Relaxed) {
            return 0;
        }
        if l > 5 && self.token.is_cancelled() {
            self.halt.store(true, Relaxed);
            return 0;
        }
        let q = self.nodes.at(x);
        let c = self.parts(x);
        let want = if l as u32 - 1 <= self.k { ANY } else { self.k };
        if l == 1 {
            self.run_blocks(c, T, &mut w.f);
            let (a, b) = (self.cut(&w.f[0], 37), self.cut(&w.f[0], 38));
            if a == 0 || b == 0 {
                return 0;
            }
            q.res.store(a, Relaxed);
            q.res2.store(b, Relaxed);
            q.tag.store(self.clock.load(Relaxed) << 8 | want, Release);
            return a;
        }
        q.tag.store(self.clock.load(Relaxed) << 8 | BUSY, Release);
        c.iter().for_each(|&i| self.nodes.fetch(i));
        let k = c.map(|i| self.parts(i));
        // The 4 x 4 grandchildren, row by row.
        let g = |y: usize, x: usize| k[(y >> 1) * 2 + (x >> 1)][(y & 1) * 2 + (x & 1)];
        let nine: [[u32; 4]; 9] = std::array::from_fn(|i| {
            let (y, x) = (i / 3, i % 3);
            [g(y, x), g(y, x + 1), g(y + 1, x), g(y + 1, x + 1)]
        });
        let n = self.node_group(&nine, w);
        let h = if l as u32 - 1 <= self.k { self.results(l - 1, n, w) } else { std::array::from_fn(|i| self.middle(n[i], w)) };
        let four: [[u32; 4]; 4] = std::array::from_fn(|i| {
            let a = (i >> 1) * 3 + (i & 1);
            [h[a], h[a + 1], h[a + 3], h[a + 4]]
        });
        let n = self.node_group(&four, w);
        let mut r = self.results(l - 1, n, w);
        if r.contains(&0) {
            return 0;
        }
        if l == 2 {
            // The first half step kept cells 37.., this one keeps 38.., together exactly 75.
            for i in 0..4 {
                if n[i] != self.empty[1] {
                    r[i] = self.nodes.at(n[i]).res2.load(Relaxed);
                }
            }
        }
        let o = self.node(r, w);
        if o != 0 {
            q.res.store(o, Relaxed);
            q.tag.store(self.clock.load(Relaxed) << 8 | want, Release);
        }
        o
    }

    /// Results of several nodes: first those nobody is working on, then help with the others.
    fn results<const N: usize>(&self, l: usize, n: [u32; N], w: &mut Worker) -> [u32; N] {
        let mut r = [0; N];
        n.iter().for_each(|&i| if i != 0 { self.nodes.fetch(i) });
        let mut later = [0usize; N];
        let mut m = 0;
        let (from, by) = if w.id == 0 { (0, 1) } else { ((w.id as usize * 7 + l * 5) % N, if w.id & 1 == 1 { N - 1 } else { 1 }) };
        for i in (0..N).map(|i| (from + i * by) % N) {
            if n[i] == 0 {
                return [0; N];
            }
            match self.known(l, n[i]) {
                Ok(x) => r[i] = x,
                Err(BUSY) => {
                    later[m] = i;
                    m += 1;
                }
                Err(_) => {
                    r[i] = self.result(l, n[i], w);
                    if r[i] == 0 {
                        return [0; N];
                    }
                }
            }
        }
        for &i in &later[..m] {
            r[i] = self.result(l, n[i], w);
            if r[i] == 0 {
                return [0; N];
            }
        }
        r
    }

    /// The middle half of node x, `t` <= 30 generations later.
    fn small(&self, l: usize, x: u32, t: u32, w: &mut Worker, memo: &mut HashMap<u32, u32>, crop: &mut HashMap<u32, u32>) -> u32 {
        if x == self.empty[l] {
            return self.empty[l - 1];
        }
        if let Some(&r) = memo.get(&x) {
            return r;
        }
        if self.halt.load(Relaxed) || self.token.is_cancelled() {
            return 0;
        }
        let k = self.parts(x).map(|i| self.parts(i));
        let g = |y: usize, x: usize| k[(y >> 1) * 2 + (x >> 1)][(y & 1) * 2 + (x & 1)];
        let mut h = [0; 9];
        for (i, h) in h.iter_mut().enumerate() {
            let (y, x) = (i / 3, i % 3);
            let q = [g(y, x), g(y, x + 1), g(y + 1, x), g(y + 1, x + 1)];
            let n = self.node(q, w);
            *h = if l > 2 {
                self.middle(n, w)
            } else if n == 0 {
                0
            } else {
                *crop.entry(n).or_insert_with(|| {
                    self.run_blocks(q, 0, &mut w.f);
                    self.cut(&w.f[0], 37)
                })
            };
        }
        let mut r = [0; 4];
        for (i, r) in r.iter_mut().enumerate() {
            let a = (i >> 1) * 3 + (i & 1);
            let q = [h[a], h[a + 1], h[a + 3], h[a + 4]];
            let n = self.node(q, w);
            if n == 0 {
                return 0;
            }
            *r = if l > 2 {
                self.small(l - 1, n, t, w, memo, crop)
            } else {
                // Not in `memo` at this level: 2 x 2 blocks rarely come back within one short step.
                self.run_blocks(q, t, &mut w.f);
                self.cut(&w.f[t as usize & 1], 38)
            };
        }
        let o = self.node(r, w);
        if o != 0 {
            memo.insert(x, o);
        }
        o
    }

    /// Adds an empty border as wide as the field.
    fn grow(&self, l: usize, x: u32, w: &mut Worker) -> u32 {
        let (e, c) = (self.empty[l - 1], self.parts(x));
        let q = std::array::from_fn(|i| {
            let mut k = [e; 4];
            k[3 - i] = c[i];
            self.node(k, w)
        });
        self.node(q, w)
    }

    /// Takes the border off again where it is still empty.
    fn trim(&self, mut l: usize, mut x: u32, down_to: usize, w: &mut Worker) -> (usize, u32) {
        while l > down_to {
            let c = self.parts(x);
            let bare = (0..4).all(|i| (0..4).all(|j| j == 3 - i || self.nodes.at(c[i]).c[j].load(Relaxed) == self.empty[l - 2]));
            if !bare {
                break;
            }
            let m = self.middle(x, w);
            if m == 0 {
                break;
            }
            (l, x) = (l - 1, m);
        }
        (l, x)
    }

    fn try_step(&mut self, k: Option<u32>, t: u32) -> Result<(), Stop> {
        self.halt.store(false, Relaxed);
        self.full.store(false, Relaxed);
        let mut workers = std::mem::take(&mut self.workers);
        let w = &mut workers[0];
        let (low, mut l, mut x) = (self.level, self.level, self.root);
        while x != 0 && (l < low + 2 || k.is_some_and(|k| (l as u32) < k + 1)) {
            x = self.grow(l, x, w);
            l += 1;
        }
        let mut done = 0;
        if x != 0 {
            if let Some(k) = k {
                self.k = k;
                let (me, out) = (&*self, AtomicU32::new(0));
                let go = |w: &mut Worker| {
                    let r = me.result(l, x, w);
                    if r != 0 {
                        out.store(r, Relaxed);
                        me.halt.store(true, Relaxed); // the others can go home
                    }
                };
                if let [w] = &mut workers[..] {
                    go(w);
                } else {
                    let go = &go;
                    std::thread::scope(|s| {
                        // Every thread is joined, never let go. Dropping a handle detaches the thread, and glibc then
                        // still looks at it once; if it has just ended, its memory may be gone and the program crashes.
                        let (me, others) = workers.split_first_mut().unwrap();
                        let all: Vec<_> = others.iter_mut().filter_map(|w| std::thread::Builder::new().stack_size(8 << 20).spawn_scoped(s, move || go(w)).ok()).collect();
                        go(me);
                        all.into_iter().for_each(|t| t.join().unwrap());
                    });
                }
                done = out.load(Relaxed);
            } else {
                done = self.small(l, x, t, w, &mut HashMap::new(), &mut HashMap::new());
            }
        }
        self.halt.store(false, Relaxed);
        if done != 0 {
            (self.level, self.root) = self.trim(l - 1, done, low, &mut workers[0]);
        }
        self.workers = workers;
        if done != 0 {
            Ok(())
        } else if self.unfit.load(Relaxed) {
            Err(Stop::Unfit)
        } else if self.full.load(Relaxed) {
            Err(Stop::Full)
        } else {
            Err(Stop::Cancelled)
        }
    }

    /// One step of 30 * 2^k generations.
    pub fn step(&mut self, k: u32) -> Result<(), Stop> {
        if k == 0 { self.advance(None, T) } else { self.advance(Some(k), 0) }
    }
    /// One step of up to 30 generations.
    pub fn short_step(&mut self, t: u32) -> Result<(), Stop> {
        self.advance(None, t.min(T))
    }
    fn advance(&mut self, k: Option<u32>, t: u32) -> Result<(), Stop> {
        for keep in [0.4, 0.] {
            match self.try_step(k, t) {
                Err(Stop::Full) => self.collect(keep),
                r => return r,
            }
        }
        self.try_step(k, t)
    }

    /// Frees nodes: keeps the field and the results used last, up to about `keep` of the table.
    fn collect(&mut self, keep: f64) {
        let n = self.used.load(Relaxed).min(self.nodes.n as u32);
        // `next` is rebuilt below, so until then it holds the marks and then the new numbers.
        let mut ages: HashMap<u32, usize> = HashMap::new();
        for i in 1..n {
            let q = self.nodes.at(i);
            q.next.store(0, Relaxed);
            *ages.entry(q.tag.load(Relaxed) >> 8).or_default() += 1;
        }
        let mut order: Vec<_> = ages.into_iter().collect();
        order.sort_unstable_by(|a, b| b.cmp(a));
        let (mut sum, mut oldest) = (0, u32::MAX);
        for (age, count) in order {
            sum += count;
            if sum as f64 > keep * self.nodes.n as f64 {
                break;
            }
            oldest = age;
        }
        let mut todo = self.empty[1..].to_vec();
        todo.push(self.root);
        if self.aside != 0 {
            todo.push(self.aside);
        }
        let mark = |todo: &mut Vec<u32>| {
            while let Some(x) = todo.pop() {
                if x & LEAF == 0 && self.nodes.at(x).next.swap(1, Relaxed) == 0 {
                    todo.extend(self.parts(x));
                }
            }
        };
        mark(&mut todo);
        for i in 1..n {
            let q = self.nodes.at(i);
            let t = q.tag.load(Relaxed);
            if t >> 8 >= oldest && q.c[0].load(Relaxed) != 0 {
                todo.push(i);
                if t & 255 != 0 && t & 255 != BUSY {
                    todo.push(q.res.load(Relaxed));
                }
                mark(&mut todo);
            }
        }
        let mut new = 1;
        for i in 1..n {
            let q = self.nodes.at(i);
            if q.next.load(Relaxed) != 0 {
                q.next.store(new, Relaxed);
                new += 1;
            }
        }
        let at = |x: u32| if x & LEAF != 0 { x } else { self.nodes.at(x).next.load(Relaxed) };
        for i in 1..n {
            let q = self.nodes.at(i);
            if q.next.load(Relaxed) != 0 {
                let t = q.tag.load(Relaxed);
                let r = if t & 255 == 0 || t & 255 == BUSY { 0 } else { at(q.res.load(Relaxed)) };
                q.res.store(r, Relaxed);
                if r == 0 {
                    q.tag.store(t & !255, Relaxed);
                }
                for c in &q.c {
                    c.store(at(c.load(Relaxed)), Relaxed);
                }
            }
        }
        let empty = self.empty.iter().map(|&e| at(e)).collect();
        let root = at(self.root);
        let aside = if self.aside == 0 { 0 } else { at(self.aside) };
        self.heads.zero();
        for i in 1..n {
            let q = self.nodes.at(i);
            let j = q.next.swap(0, Relaxed);
            if j == 0 {
                continue;
            }
            let (c, to) = (self.parts(i), self.nodes.at(j)); // j <= i, so nothing unread is overwritten
            for k in 0..4 {
                to.c[k].store(c[k], Relaxed);
            }
            to.res.store(q.res.load(Relaxed), Relaxed);
            to.res2.store(q.res2.load(Relaxed), Relaxed);
            to.tag.store(q.tag.load(Relaxed), Relaxed);
            let head = self.heads.at(self.head(node_hash(&c)));
            to.next.store(head.load(Relaxed), Relaxed);
            head.store(j, Relaxed);
        }
        for i in new..n {
            let q = self.nodes.at(i);
            q.next.store(0, Relaxed);
            q.c[0].store(0, Relaxed);
            q.tag.store(0, Relaxed);
        }
        self.empty = empty;
        self.root = root;
        self.aside = aside;
        self.most = self.most.max(n);
        self.used.store(new, Relaxed);
        self.workers.iter_mut().for_each(|w| w.free = 0..0);
        self.epoch += 1;
    }

    /// Share of the node table in use, 0 to 1.
    pub fn fill(&self) -> f64 {
        f64::from(self.used.load(Relaxed)) / self.nodes.n as f64
    }

    // ---- patterns in and out ----
    /// Takes the pattern if it is built from repeating 150 x 150 tiles, as seen from the origin.
    pub fn load(p: &Pattern, mem_mib: u32, cores: usize, token: &CancellationToken) -> Option<Self> {
        let size = p.get_size_log2();
        if !(11..=40).contains(&size) {
            return None;
        }
        let mut r = Reader { p, live: HashMap::default(), seen: 0 };
        let all = [(p.get_root(), size, -(1i64 << (size - 1)), -(1i64 << (size - 1)))];
        let mut l = 1;
        while (S as i64) << l < 1 << size {
            l += 1;
        }
        let corner = -((S as i64) << (l - 1));
        let mut e = TileEngine::new(mem_mib, cores, token.clone());
        let mut w = e.workers.swap_remove(0);
        e.root = r.build(&all, &e, l, corner, corner, &mut w);
        e.level = l;
        if r.seen < 1000 || r.strange(&e) {
            return None;
        }
        e.workers.insert(0, w);
        (e.root != 0).then_some(e)
    }

    pub fn pattern(&mut self) -> Pattern {
        let half = (S as i64) << (self.level - 1);
        let mut size = 7;
        while 1i64 << (size - 1) < half {
            size += 1;
        }
        self.pop(self.level, self.root);
        let mut p = Pattern::new(Some(size));
        let mut blank = vec![0; size as usize + 1];
        blank[3] = p.find_or_create_node(PatternNode::Leaf(0));
        for l in 4..=size as usize {
            let b = blank[l - 1];
            blank[l] = p.find_or_create_node(PatternNode::Node { nw: b, ne: b, sw: b, se: b });
        }
        let h = 1i64 << (size - 1);
        let root = self.write(&mut p, &blank, size, -h, -h);
        // SAFETY: `root` was just created in `p` and is `size` levels tall.
        unsafe { p.change_root(root, size) };
        p
    }

    fn write(&self, p: &mut Pattern, blank: &[u32], size: u32, x: i64, y: i64) -> u32 {
        let s = 1i64 << size;
        if size > 6 {
            if !self.any(self.level, self.root, [x, y, x + s, y + s].map(|v| v + ((S as i64) << (self.level - 1)))) {
                return blank[size as usize];
            }
            let [nw, ne, sw, se] = [(0, 0), (1, 0), (0, 1), (1, 1)].map(|(i, j)| self.write(p, blank, size - 1, x + i * s / 2, y + j * s / 2));
            return p.find_or_create_node(PatternNode::Node { nw, ne, sw, se });
        }
        // 64 x 64 cells, from at most four blocks.
        let mut b = [0u64; 64];
        let half = (S as i64) << (self.level - 1);
        let t = S as i64;
        let (x, y) = (x + half, y + half);
        for by in y.div_euclid(t)..=(y + 63).div_euclid(t) {
            for bx in x.div_euclid(t)..=(x + 63).div_euclid(t) {
                let Some(d) = self.block(bx, by) else { continue };
                for (j, row) in b.iter_mut().enumerate() {
                    let v = y + j as i64 - by * t;
                    if (0..t).contains(&v) {
                        let bits = u128::from(d[v as usize][0]) | u128::from(d[v as usize][1]) << 64;
                        let s = x - bx * t;
                        *row |= if s >= 0 { bits >> s } else { bits << -s } as u64;
                    }
                }
            }
        }
        let mut level: Vec<u32> = (0..64).map(|i| {
            let (x, y) = (i % 8, i / 8);
            p.find_or_create_node(PatternNode::Leaf((0..8).map(|j| (b[y * 8 + j] >> (x * 8) & 255) << (8 * j)).sum()))
        }).collect();
        for w in [4, 2, 1] {
            level = (0..w * w).map(|i| {
                let a = (i / w) * 4 * w + (i % w) * 2;
                p.find_or_create_node(PatternNode::Node { nw: level[a], ne: level[a + 1], sw: level[a + 2 * w], se: level[a + 2 * w + 1] })
            }).collect();
        }
        level[0]
    }

    fn block(&self, x: i64, y: i64) -> Option<&Cells> {
        if x < 0 || y < 0 || x >> self.level != 0 || y >> self.level != 0 {
            return None;
        }
        let mut n = self.root;
        for l in (0..self.level).rev() {
            if n == self.empty[l + 1] {
                return None;
            }
            n = self.nodes.at(n).c[((y >> l & 1) * 2 + (x >> l & 1)) as usize].load(Relaxed);
        }
        Some(&self.leaves.at(n & !LEAF).d)
    }

    /// Is anything alive in the blocks that touch this rectangle (cells from the node's corner)?
    fn any(&self, l: usize, n: u32, r: [i64; 4]) -> bool {
        let s = (S as i64) << l;
        if r[0] >= s || r[1] >= s || r[2] <= 0 || r[3] <= 0 || n == self.empty[l] {
            return false;
        }
        if l == 0 || r[0] <= 0 && r[1] <= 0 && r[2] >= s && r[3] >= s {
            return true;
        }
        let k = self.parts(n);
        (0..4).any(|i| {
            let (dx, dy) = ((i & 1) as i64 * s / 2, (i >> 1) as i64 * s / 2);
            self.any(l - 1, k[i], [r[0] - dx, r[1] - dy, r[2] - dx, r[3] - dy])
        })
    }

    // ---- looking at it ----
    fn pop(&mut self, l: usize, n: u32) -> f64 {
        if self.pops_epoch != self.epoch || self.pops.len() > 20_000_000 {
            self.pops.clear();
            self.pops_epoch = self.epoch;
        }
        if n == self.empty[l] {
            return 0.;
        }
        if let Some(&p) = self.pops.get(&n) {
            return p;
        }
        let p = if l == 0 {
            f64::from(self.leaves.at(n & !LEAF).d.as_flattened().iter().map(|w| w.count_ones()).sum::<u32>())
        } else {
            self.parts(n).iter().map(|&c| self.pop(l - 1, c)).sum()
        };
        self.pops.insert(n, p);
        p
    }
    pub fn live_cells(&mut self) -> f64 {
        self.pop(self.level, self.root)
    }

    fn half(&self) -> i64 {
        (S as i64) << (self.level - 1)
    }

    /// The same picture as `HashLifeEngine::draw`: `pic.x` and `pic.y` are the top-left corner in units of 2^z cells.
    pub fn draw(&mut self, pic: &mut Picture) {
        let mut sum = vec![0f64; pic.w * pic.h];
        // Cells between the field's corner and the picture's.
        let u = 2f64.powi(pic.z);
        let (x, y) = (-self.half() as f64 - pic.x * u, -self.half() as f64 - pic.y * u);
        self.live_cells();
        self.draw_node(self.level, self.root, x, y, u, pic.w, pic.h, &mut sum);
        for (i, &n) in sum.iter().enumerate().filter(|(_, n)| **n > 0.) {
            let d = n / (u * u);
            if pic.share.is_empty() {
                pic.px[i] = (d.sqrt() * 255.).clamp(90., 255.) as u8;
            } else {
                pic.share[i] = d as f32;
            }
        }
    }

    fn draw_node(&mut self, l: usize, n: u32, x: f64, y: f64, u: f64, w: usize, h: usize, sum: &mut [f64]) {
        let s = (S as f64) * 2f64.powi(l as i32);
        if n == self.empty[l] || x >= w as f64 * u || y >= h as f64 * u || x + s <= 0. || y + s <= 0. {
            return;
        }
        let (px, py) = ((x / u).floor(), (y / u).floor());
        if ((x + s - 1.) / u).floor() == px && ((y + s - 1.) / u).floor() == py {
            sum[py as usize * w + px as usize] += self.pop(l, n);
            return;
        }
        if l > 0 {
            for (i, c) in self.parts(n).into_iter().enumerate() {
                self.draw_node(l - 1, c, x + (i & 1) as f64 * s / 2., y + (i >> 1) as f64 * s / 2., u, w, h, sum);
            }
            return;
        }
        let d = &self.leaves.at(n & !LEAF).d;
        // The columns of cells that fall into each pixel, as masks.
        let mut cols: Vec<(usize, u128)> = vec![];
        let mut a = 0;
        while a < S {
            let p = ((x + a as f64) / u).floor();
            let b = (((p + 1.) * u - x) as usize).clamp(a + 1, S);
            if p >= 0. && p < w as f64 {
                cols.push((p as usize, ((1u128 << b) - 1) & !((1u128 << a) - 1)));
            }
            a = b;
        }
        for (j, r) in d.iter().enumerate() {
            let p = ((y + j as f64) / u).floor();
            let bits = u128::from(r[0]) | u128::from(r[1]) << 64;
            if bits != 0 && p >= 0. && p < h as f64 {
                for &(c, m) in &cols {
                    sum[p as usize * w + c] += f64::from((bits & m).count_ones());
                }
            }
        }
    }

    /// Live cells in the rectangle x0 <= x < x1, y0 <= y < y1 (cells, field centred on the origin).
    pub fn live_in(&mut self, x0: f64, y0: f64, x1: f64, y1: f64) -> f64 {
        let h = self.half() as f64;
        self.count_in(self.level, self.root, [x0 + h, y0 + h, x1 + h, y1 + h])
    }
    fn count_in(&mut self, l: usize, n: u32, r: [f64; 4]) -> f64 {
        let s = (S as f64) * 2f64.powi(l as i32);
        if r[0] >= s || r[1] >= s || r[2] <= 0. || r[3] <= 0. || n == self.empty[l] {
            return 0.;
        }
        if r[0] <= 0. && r[1] <= 0. && r[2] >= s && r[3] >= s {
            return self.pop(l, n);
        }
        if l == 0 {
            let d = &self.leaves.at(n & !LEAF).d;
            let [a, b, c, e] = r.map(|v| v.ceil().clamp(0., S as f64) as usize);
            let m = ((1u128 << c) - 1) & !((1u128 << a) - 1);
            return f64::from((b..e).map(|y| ((u128::from(d[y][0]) | u128::from(d[y][1]) << 64) & m).count_ones()).sum::<u32>());
        }
        let k = self.parts(n);
        (0..4).map(|i| {
            let (dx, dy) = ((i & 1) as f64 * s / 2., (i >> 1) as f64 * s / 2.);
            self.count_in(l - 1, k[i], [r[0] - dx, r[1] - dy, r[2] - dx, r[3] - dy])
        }).sum()
    }

    /// Distance from the origin to the left, right, top and bottom edge of the live cells, to the next block.
    pub fn extent(&self) -> [f64; 4] {
        if self.root == self.empty[self.level] {
            return [0.; 4];
        }
        let mut memo = HashMap::new();
        let b = self.bounds(self.level, self.root, &mut memo);
        let h = self.half() as f64;
        let s = S as f64;
        [h - b[0] as f64 * s, b[2] as f64 * s - h, h - b[1] as f64 * s, b[3] as f64 * s - h]
    }
    /// Left, top, right and bottom of what is alive, in blocks from the node's corner.
    fn bounds(&self, l: usize, n: u32, memo: &mut HashMap<u32, [i64; 4]>) -> [i64; 4] {
        if n == self.empty[l] {
            return [i64::MAX / 4, i64::MAX / 4, i64::MIN / 4, i64::MIN / 4];
        }
        if l == 0 {
            return [0, 0, 1, 1];
        }
        if let Some(&b) = memo.get(&n) {
            return b;
        }
        let mut b = [i64::MAX / 4, i64::MAX / 4, i64::MIN / 4, i64::MIN / 4];
        for (i, c) in self.parts(n).into_iter().enumerate() {
            let k = self.bounds(l - 1, c, memo);
            let (dx, dy) = ((i as i64 & 1) << (l - 1), (i as i64 >> 1) << (l - 1));
            b = [b[0].min(k[0] + dx), b[1].min(k[1] + dy), b[2].max(k[2] + dx), b[3].max(k[3] + dy)];
        }
        memo.insert(n, b);
        b
    }
}

/// A node of the quadtree that reaches into the area being looked at: number, size as a power of two, and corner.
type Piece = (u32, u32, i64, i64);

/// Cuts an ordinary quadtree into 75 x 75 blocks.
struct Reader<'a> {
    p: &'a Pattern,
    live: HashMap<u32, bool, std::hash::BuildHasherDefault<signals::Fx>>,
    seen: usize,
}
impl Reader<'_> {
    fn alive(&mut self, n: u32) -> bool {
        match *self.p.get_node(n) {
            PatternNode::Leaf(v) => v != 0,
            PatternNode::Node { nw, ne, sw, se } => {
                if let Some(&a) = self.live.get(&n) {
                    return a;
                }
                let a = self.alive(nw) || self.alive(ne) || self.alive(sw) || self.alive(se);
                self.live.insert(n, a);
                a
            }
        }
    }
    /// The living pieces that touch the square of 2^l blocks at (x, y), none of them much larger than it.
    fn near(&mut self, from: &[Piece], l: usize, x: i64, y: i64) -> Vec<Piece> {
        let z = (S as i64) << l;
        let mut out = vec![];
        let mut todo = from.to_vec();
        while let Some((n, k, a, b)) = todo.pop() {
            let s = 1i64 << k;
            if a >= x + z || b >= y + z || a + s <= x || b + s <= y || !self.alive(n) {
                continue;
            }
            match *self.p.get_node(n) {
                PatternNode::Node { nw, ne, sw, se } if s > z => {
                    let h = s / 2;
                    todo.extend([(nw, k - 1, a, b), (ne, k - 1, a + h, b), (sw, k - 1, a, b + h), (se, k - 1, a + h, b + h)]);
                }
                _ => out.push((n, k, a, b)),
            }
        }
        out
    }
    fn get(&mut self, (n, k, a, b): Piece, x: i64, y: i64, o: &mut Cells) {
        let (s, z) = (1i64 << k, S as i64);
        if a >= x + z || b >= y + z || a + s <= x || b + s <= y || !self.alive(n) {
            return;
        }
        match *self.p.get_node(n) {
            PatternNode::Leaf(v) => {
                for j in 0..8 {
                    let row = v >> (8 * j) & 255;
                    let (a, b) = (a - x, b + j - y);
                    if row != 0 && (0..z).contains(&b) {
                        let m = if a >= 0 { u128::from(row) << a } else { u128::from(row) >> -a } & ((1u128 << S) - 1);
                        o[b as usize][0] |= m as u64;
                        o[b as usize][1] |= (m >> 64) as u64;
                    }
                }
            }
            PatternNode::Node { nw, ne, sw, se } => {
                let h = s / 2;
                self.get((nw, k - 1, a, b), x, y, o);
                self.get((ne, k - 1, a + h, b), x, y, o);
                self.get((sw, k - 1, a, b + h), x, y, o);
                self.get((se, k - 1, a + h, b + h), x, y, o);
            }
        }
    }
    /// The block at (x, y); None if it is empty.
    fn cells(&mut self, near: &[Piece], x: i64, y: i64) -> Option<Cells> {
        let mut o = [[0; 2]; S];
        near.iter().for_each(|&n| self.get(n, x, y, &mut o));
        o.as_flattened().iter().any(|&w| w != 0).then_some(o)
    }
    /// Too many different blocks: this is not made of repeating tiles.
    fn strange(&self, e: &TileEngine) -> bool {
        self.seen >= 3000 && e.leaves_used.load(Relaxed) as usize * 8 >= self.seen || self.seen > 4_000_000 * 4
    }
    /// Puts the blocks into the engine. 0 as soon as it is clear that they do not repeat.
    fn build(&mut self, from: &[Piece], e: &TileEngine, l: usize, x: i64, y: i64, w: &mut Worker) -> u32 {
        let near = self.near(from, l, x, y);
        if near.is_empty() {
            return e.empty[l];
        }
        if l == 0 {
            let Some(c) = self.cells(&near, x, y) else { return e.empty[0] };
            self.seen += 1;
            return if self.strange(e) { 0 } else { e.leaf(&c) };
        }
        let h = (S as i64) << (l - 1);
        let mut c = [0; 4];
        for (i, c) in c.iter_mut().enumerate() {
            *c = self.build(&near, e, l - 1, x + (i as i64 & 1) * h, y + (i as i64 >> 1) * h, w);
            if *c == 0 {
                return 0;
            }
        }
        e.node(c, w)
    }
}
