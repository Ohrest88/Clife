//! Added for life-multicore: draw part of the field without copying it out first.
use super::{LEAF_SIZE_LOG2, hashlife::HashLifeEngine, hashtable::Idx};
use ahash::AHashMap as HashMap;

/// Live-cell counts per node, kept between frames until the engine recycles nodes.
#[derive(Default)]
pub struct ViewCache {
    epoch: u64,
    pop: HashMap<Idx, f64>,
}

/// One byte per pixel: 0 is empty, higher is denser. A pixel covers 2^z x 2^z cells.
pub struct Picture {
    pub x: f64,
    pub y: f64,
    pub z: i32,
    pub w: usize,
    pub h: usize,
    pub px: Vec<u8>,
    /// If not empty, gets the exact share of live cells under each pixel instead of `px`.
    pub share: Vec<f32>,
}

fn p2(e: i32) -> f64 {
    2f64.powi(e)
}

impl HashLifeEngine<()> {
    pub fn size_log2(&self) -> u32 {
        self.size_log2
    }

    /// Share of the node table in use, 0 to 1.
    pub fn fill(&self) -> f64 {
        self.mem.len() as f64 / self.mem.capacity() as f64
    }

    pub fn live_cells(&self, c: &mut ViewCache) -> f64 {
        if c.epoch != self.epoch || c.pop.len() > 20_000_000 {
            c.pop.clear();
            c.epoch = self.epoch;
        }
        self.count(self.root, self.size_log2, c)
    }

    fn count(&self, n: Idx, l: u32, c: &mut ViewCache) -> f64 {
        let node = self.mem.get(n);
        if l == LEAF_SIZE_LOG2 {
            return f64::from(node.nw.count_ones() + node.ne.count_ones());
        }
        if let Some(&p) = c.pop.get(&n) {
            return p;
        }
        let p = node.parts().iter().map(|&x| self.count(x, l - 1, c)).sum();
        c.pop.insert(n, p);
        p
    }

    /// Fill `pic`. The field is centred on the origin; `pic.x` and `pic.y` are the
    /// top-left corner in units of 2^z cells.
    pub fn draw(&self, pic: &mut Picture, c: &mut ViewCache) {
        self.live_cells(c);
        let s = p2(self.size_log2 as i32 - 1 - pic.z);
        let (x, y) = (-s - pic.x, -s - pic.y);
        self.draw_node(self.root, self.size_log2, x, y, pic, c);
    }

    fn draw_node(&self, n: Idx, l: u32, x: f64, y: f64, pic: &mut Picture, c: &mut ViewCache) {
        let s = p2(l as i32 - pic.z);
        if x >= pic.w as f64 || y >= pic.h as f64 || x + s <= 0. || y + s <= 0. {
            return;
        }
        let pop = self.count(n, l, c);
        if pop == 0. {
            return;
        }
        if l as i32 <= pic.z {
            put(pic, x.floor(), y.floor(), pop / p2(2 * pic.z));
            return;
        }
        let node = self.mem.get(n);
        if l == LEAF_SIZE_LOG2 {
            let v = u64::from(node.nw) | u64::from(node.ne) << 32;
            let side = 1usize << pic.z;
            let mask = [1u64, 0x303, 0x0F0F_0F0F][pic.z as usize];
            for j in 0..8 / side {
                for i in 0..8 / side {
                    let q = (v >> (j * side * 8 + i * side) & mask).count_ones();
                    if q > 0 {
                        put(pic, x + i as f64, y + j as f64, f64::from(q) / (side * side) as f64);
                    }
                }
            }
            return;
        }
        let [nw, ne, sw, se] = node.parts();
        let h = s / 2.;
        self.draw_node(nw, l - 1, x, y, pic, c);
        self.draw_node(ne, l - 1, x + h, y, pic, c);
        self.draw_node(sw, l - 1, x, y + h, pic, c);
        self.draw_node(se, l - 1, x + h, y + h, pic, c);
    }

    /// Live cells in the rectangle x0 <= x < x1, y0 <= y < y1 (cells, field centred on the origin).
    pub fn live_in(&self, x0: f64, y0: f64, x1: f64, y1: f64, c: &mut ViewCache) -> f64 {
        self.live_cells(c);
        let h = p2(self.size_log2 as i32 - 1);
        self.count_in(self.root, self.size_log2, [x0 + h, y0 + h, x1 + h, y1 + h], c)
    }

    /// `r` is relative to the node's top-left corner.
    fn count_in(&self, n: Idx, l: u32, r: [f64; 4], c: &mut ViewCache) -> f64 {
        let s = p2(l as i32);
        if r[0] >= s || r[1] >= s || r[2] <= 0. || r[3] <= 0. || self.count(n, l, c) == 0. {
            return 0.;
        }
        if r[0] <= 0. && r[1] <= 0. && r[2] >= s && r[3] >= s {
            return self.count(n, l, c);
        }
        let node = self.mem.get(n);
        if l == LEAF_SIZE_LOG2 {
            let v = u64::from(node.nw) | u64::from(node.ne) << 32;
            let inside = |i: usize| (i % 8) as f64 >= r[0] && ((i % 8) as f64) < r[2] && (i / 8) as f64 >= r[1] && ((i / 8) as f64) < r[3];
            return (0..64).filter(|&i| v >> i & 1 == 1 && inside(i)).count() as f64;
        }
        let h = s / 2.;
        let k = node.parts();
        (0..4).map(|i| {
            let (dx, dy) = (if i & 1 == 1 { h } else { 0. }, if i & 2 == 2 { h } else { 0. });
            self.count_in(k[i], l - 1, [r[0] - dx, r[1] - dy, r[2] - dx, r[3] - dy], c)
        }).sum()
    }

    /// Distance from the origin to the left, right, top and bottom edge of the live
    /// cells, rounded outwards to 1/2048 of the field size.
    pub fn extent(&self, c: &mut ViewCache) -> [f64; 4] {
        if self.live_cells(c) == 0. {
            return [0.; 4];
        }
        let half = p2(self.size_log2 as i32 - 1);
        [0, 1, 2, 3].map(|side| self.reach(self.root, self.size_log2, 11, side, c) - half)
    }

    fn reach(&self, n: Idx, l: u32, depth: u32, side: usize, c: &mut ViewCache) -> f64 {
        if self.count(n, l, c) == 0. {
            return f64::NEG_INFINITY;
        }
        if l == LEAF_SIZE_LOG2 || depth == 0 {
            return p2(l as i32);
        }
        let k = self.mem.get(n).parts();
        let [f1, f2, g1, g2] = [[0, 2, 1, 3], [1, 3, 0, 2], [0, 1, 2, 3], [2, 3, 0, 1]][side].map(|i| k[i]);
        let mut far = |a, b| self.reach(a, l - 1, depth - 1, side, c).max(self.reach(b, l - 1, depth - 1, side, c));
        let m = far(f1, f2);
        if m > 0. { m + p2(l as i32 - 1) } else { far(g1, g2) }
    }
}

fn put(pic: &mut Picture, x: f64, y: f64, density: f64) {
    if x >= 0. && y >= 0. && x < pic.w as f64 && y < pic.h as f64 {
        let i = y as usize * pic.w + x as usize;
        if pic.share.is_empty() {
            pic.px[i] = (density.sqrt() * 255.).clamp(90., 255.) as u8;
        } else {
            pic.share[i] = density as f32;
        }
    }
}
