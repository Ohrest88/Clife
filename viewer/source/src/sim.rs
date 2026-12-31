//! The pattern that is open, and everything the page can ask about it. The same for the program and for the web page.
use crate::{load, squint, tiles};
use gol_engines::{BigInt, CancellationToken, GoLEngine, HashLifeEngine, Pattern, Picture, Topology, UpdateCancelled, ViewCache, platform::Instant};
use rand::{Rng, SeedableRng, rngs::StdRng};
use std::{
    collections::HashMap,
    sync::{Arc, Mutex, atomic::{AtomicUsize, Ordering::SeqCst}},
    time::Duration,
};

const WEB: bool = cfg!(target_arch = "wasm32");
const MAX_PIXELS: usize = 40_000_000;
/// How long to calculate before reporting progress, when a picture takes many steps.
const REPORT: Duration = Duration::from_millis(300);

pub type Answer = Result<Vec<u8>, String>;

/// Lets a request stop a step that is still being calculated.
#[derive(Default)]
pub struct Interrupt {
    pub waiting: AtomicUsize,
    token: Mutex<Option<CancellationToken>>,
}
impl Interrupt {
    #[cfg(not(target_arch = "wasm32"))] // a page starts a new engine instead
    pub fn cancel(&self) {
        if let Some(t) = &*self.token.lock().unwrap() {
            t.cancel();
        }
    }
}

/// Two ways to calculate the same Life: gol_engines for any pattern, and tiles.rs for circuits made of 150 x 150 tiles.
enum Engine {
    Any(HashLifeEngine, ViewCache),
    Tiles(tiles::TileEngine),
}
impl Engine {
    fn extent(&mut self) -> [f64; 4] {
        match self {
            Engine::Any(e, c) => e.extent(c),
            Engine::Tiles(e) => e.extent(),
        }
    }
    fn live_cells(&mut self) -> f64 {
        match self {
            Engine::Any(e, c) => e.live_cells(c),
            Engine::Tiles(e) => e.live_cells(),
        }
    }
    fn live_in(&mut self, [x0, y0, x1, y1]: [f64; 4]) -> f64 {
        match self {
            Engine::Any(e, c) => e.live_in(x0, y0, x1, y1, c),
            Engine::Tiles(e) => e.live_in(x0, y0, x1, y1),
        }
    }
    fn draw(&mut self, p: &mut Picture) {
        match self {
            Engine::Any(e, c) => e.draw(p, c),
            Engine::Tiles(e) => e.draw(p),
        }
    }
    fn fill(&self) -> f64 {
        match self {
            Engine::Any(e, _) => e.fill(),
            Engine::Tiles(e) => e.fill(),
        }
    }
    fn state(&mut self) -> Pattern {
        match self {
            Engine::Any(e, _) => e.current_state(),
            Engine::Tiles(e) => e.pattern(),
        }
    }
}

pub struct Sim {
    engine: Engine,
    /// The fast way through a circuit of known tiles, if the pattern is one.
    signals: Option<tiles::signals::Signals>,
    /// `signals` is ahead of the cells in `engine`.
    ahead: bool,
    /// Generations since the pattern was put in.
    since: u64,
    /// `since` when the cells were last filled in.
    shown: u64,
    token: CancellationToken,
    /// Never use tiles.rs (--no-tiles).
    plain: bool,
    /// Calculate every step with HashLife (--only-hashlife).
    hashlife: bool,
    cores: usize,
    mem_mib: u32,
    start: load::Loaded,
    screen: Option<load::Screen>,
    generation: BigInt,
    name: String,
    stop: Arc<Interrupt>,
}

impl Sim {
    pub fn new(cores: usize, mem_mib: u32, plain: bool, hashlife: bool, stop: Arc<Interrupt>) -> Self {
        let blank = load::from_leaves(HashMap::new());
        let engine = Engine::Any(HashLifeEngine::new(16, 1), ViewCache::default());
        Sim { engine, signals: None, ahead: false, since: 0, shown: 0, token: CancellationToken::default(), plain, hashlife, cores, mem_mib, start: (blank, BigInt::default(), None), screen: None, generation: BigInt::default(), name: "No pattern open".into(), stop }
    }

    fn put(&mut self, p: &Pattern) -> Result<(), String> {
        // A pixel with its edges, which are a little wider than the part that is looked at.
        let pixels: Vec<[f64; 4]> = self.screen.iter().filter(|s| !s.tiles).flat_map(|s| (0..s.cols * s.rows).map(|i| {
            let (x, y) = (s.at[0] + (i % s.cols) as f64 * s.at[2], s.at[1] + (i / s.cols) as f64 * s.at[3]);
            // Three rings of tiles around it, and 200 cells of its edge that are not looked at.
            let w = 150. * (((s.size + 400.) / 30.).ceil() * 30. / 150.).ceil();
            [x - 500., y - 500., x - 200. + w + 300., y - 200. + w + 300.]
        })).collect();
        // Free the old table before making a new one.
        self.engine = Engine::Any(HashLifeEngine::new(16, 1), ViewCache::default());
        self.token = CancellationToken::default();
        (self.signals, self.ahead, self.since, self.shown) = (None, false, 0, 0);
        let tiles = if self.plain { None } else { tiles::TileEngine::load(p, self.mem_mib, self.cores, &self.token) };
        if let Some(mut e) = tiles {
            if !self.hashlife {
                self.signals = tiles::signals::Signals::read(&mut e, &pixels);
            }
            self.engine = Engine::Tiles(e);
        } else {
            self.put_any(p)?;
        }
        *self.stop.token.lock().unwrap() = Some(self.token.clone());
        Ok(())
    }

    fn put_any(&mut self, p: &Pattern) -> Result<(), String> {
        let mut e = HashLifeEngine::new(self.mem_mib, self.cores);
        self.token = e.cancellation_token().unwrap_or_default();
        *self.stop.token.lock().unwrap() = Some(self.token.clone());
        let r = e.load_pattern(p, Topology::Unbounded).map_err(|e| e.to_string());
        self.engine = Engine::Any(e, ViewCache::default());
        r
    }

    pub fn open(&mut self, (p, generation, screen): load::Loaded, name: &str) -> Answer {
        self.screen = screen.clone();
        self.put(&p)?;
        self.generation = generation.clone();
        self.start = (p, generation, screen);
        self.name = name.into();
        self.about()
    }

    fn about(&mut self) -> Answer {
        let e = self.engine.extent();
        let tiles = matches!(self.engine, Engine::Tiles(_)) as u8;
        let s = self.screen.as_ref().map_or(String::new(), |s| format!("{} {}", s.cols, s.rows));
        Ok(format!("{}\n{} {} {} {} {tiles}\n{s}\n{}", self.cores, e[0], e[1], e[2], e[3], self.name).into_bytes())
    }

    /// One step of the size that the buttons show. Returns "ok", "cancelled", or a message for the person.
    fn step(&mut self, k: u32) -> String {
        let n = if matches!(self.engine, Engine::Tiles(_)) { if k == 0 { 1 } else { 15 << (k - 1).min(50) } } else { 1 << k };
        self.step_by(n, 60)
    }

    /// One step towards `n` generations from now, as long as both engine and step size allow. Adds to the generation.
    fn step_by(&mut self, n: u64, most: u32) -> String {
        self.token.reset();
        if self.stop.waiting.load(SeqCst) > 0 {
            return "cancelled".into();
        }
        let full = if WEB { "Out of memory at this step size. Choose more memory below, or lower the speed with −." } else { "Out of memory at this step size. Restart with a larger --memory, or lower the speed with −." };
        let to = self.since + n;
        if let (Engine::Tiles(e), Some(s)) = (&mut self.engine, &mut self.signals)
            && to % 60 == 0 && n >= 60 * 128 && to / 30 >= s.now()
        {
            match s.advance(e, to / 30, REPORT) {
                Ok(at) => {
                    self.generation += at * 30 - self.since;
                    (self.since, self.ahead) = (at * 30, true);
                    return "ok".into();
                }
                Err(_) => {
                    // Stopped on the way: this moment is as good as any other.
                    let at = s.now();
                    self.generation += at * 30 - self.since;
                    (self.since, self.ahead) = (at * 30, true);
                    return "cancelled".into();
                }
            }
        }
        self.fresh();
        if let Engine::Tiles(e) = &mut self.engine {
            // Full steps are 30 * 2^k generations; whatever does not fit is done first, in one short step.
            let (r, k) = (n % 30, (n / 30).trailing_zeros().min(most.saturating_sub(2)));
            let (done, by) = if r != 0 { (e.short_step(r as u32), r) } else { (e.step(k), 30 << k) };
            match done {
                Ok(()) => {
                    self.since += by;
                    self.shown = self.since;
                    self.generation += by;
                    return "ok".into();
                }
                Err(tiles::Stop::Cancelled) => return "cancelled".into(),
                Err(tiles::Stop::Full) => return full.into(),
                Err(tiles::Stop::Unfit) => {
                    let p = e.pattern(); // too irregular after all: go on with the other engine
                    if let Err(e) = self.put_any(&p) {
                        return e;
                    }
                }
            }
        }
        let Engine::Any(e, _) = &mut self.engine else { unreachable!() };
        let k = n.trailing_zeros().min(most);
        match e.update(k) {
            Ok(_) => {
                self.generation += BigInt::from(1) << k;
                "ok".into()
            }
            Err(e) if e.is::<UpdateCancelled>() => "cancelled".into(),
            Err(_) => full.into(),
        }
    }

    /// Fills in the cells if only the signals were worked out so far.
    fn fresh(&mut self) {
        if !std::mem::take(&mut self.ahead) {
            return;
        }
        let (Engine::Tiles(e), Some(s)) = (&mut self.engine, &mut self.signals) else { return };
        if s.show(e).is_err() {
            // Not a circuit as we know them after all: go back to the last cells, and on from there the ordinary way.
            self.signals = None;
            self.generation -= self.since - self.shown;
            self.since = self.shown;
        }
        self.shown = self.since;
    }

    /// Run towards the next generation that is a multiple of `every`, in steps of at most 2^k.
    /// All steps are the same size, because changing it throws away HashLife's stored results.
    /// Returns the generations still missing, so that the page can show progress.
    fn advance(&mut self, every: u64, k: u32) -> (u64, String) {
        let left = |g: &BigInt| {
            let r = ((g % every) + every) % every;
            every - r.to_string().parse::<u64>().unwrap_or(0)
        };
        let mut todo = left(&self.generation);
        let begun = Instant::now();
        loop {
            // Off the usual grid, for example after a file saved half-way: smaller steps lead back to it.
            let status = self.step_by(todo, k);
            if status != "ok" {
                return (todo, status);
            }
            let next = left(&self.generation);
            if next == every {
                return (0, status);
            }
            todo = next;
            if begun.elapsed() > REPORT || self.stop.waiting.load(SeqCst) > 0 {
                return (todo, status);
            }
        }
    }

    /// One byte per screen pixel: the share of its cells that are alive, as a grey level.
    fn screen(&mut self) -> Vec<u8> {
        let Some(s) = &self.screen else { return vec![] };
        let mut out = Vec::with_capacity(s.cols * s.rows);
        for j in 0..s.rows {
            for i in 0..s.cols {
                let (x, y) = (s.at[0] + i as f64 * s.at[2], s.at[1] + j as f64 * s.at[3]);
                let part = (self.engine.live_in([x, y, x + s.size, y + s.size]) / s.full).min(1.);
                // Light adds up linearly, monitors do not: 1/2.2 is the usual correction.
                out.push(if part < 0.02 { 0 } else { (part.powf(1. / 2.2) * 255.).round() as u8 });
            }
        }
        out
    }

    /// The share of live cells under each pixel of a part of the field.
    fn share(&mut self, at: [f64; 2], z: i32, w: usize, h: usize) -> Vec<f32> {
        let mut pic = Picture { x: at[0], y: at[1], z, w, h, px: vec![], share: vec![0.; w * h] };
        self.engine.draw(&mut pic);
        pic.share
    }

    /// Every pixel is the share of live cells in a box of `b` cells around it.
    fn squint(&mut self, at: [f64; 2], z: i32, w: usize, h: usize, b: [f64; 2]) -> Result<Vec<f32>, String> {
        let b = b.map(|b| (b / 2f64.powi(z)).max(1.));
        let pad = b.map(|b| (b / 2.).ceil() as usize + 1);
        let (pw, ph) = (w.saturating_add(2 * pad[0]), h.saturating_add(2 * pad[1]));
        if pw.saturating_mul(ph) > MAX_PIXELS {
            return Err("The blur is too large for this view.".into());
        }
        let px = self.share([at[0] - pad[0] as f64, at[1] - pad[1] as f64], z, pw, ph);
        Ok(squint::blur(&px, pw, ph, b[0], b[1], pad))
    }

    /// Looks at a part of the field and answers "width height dark": how far apart things
    /// repeat, in cells (0 if they do not), and the level of the field between lit areas.
    fn grid(&mut self, q: &HashMap<String, String>) -> Answer {
        let num = |k: &str| q.get(k).and_then(|v| v.parse::<f64>().ok()).filter(|v| v.is_finite()).ok_or(format!("Bad value for {k}"));
        let (x0, y0, x1, y1) = (num("x0")?, num("y0")?, num("x1")?, num("y1")?);
        let z = (((x1 - x0).max(y1 - y0) / 4096.).log2().ceil().max(0.)) as i32;
        let u = 2f64.powi(z);
        let at = [(x0 / u).floor(), (y0 / u).floor()];
        let (w, h) = (((x1 - x0) / u) as usize + 1, ((y1 - y0) / u) as usize + 1);
        let px = self.share(at, z, w, h);
        let cols: Vec<f64> = (0..w).map(|x| (0..h).map(|y| f64::from(px[y * w + x])).sum()).collect();
        let rows: Vec<f64> = px.chunks(w).map(|r| r.iter().map(|&v| f64::from(v)).sum()).collect();
        let (Some(bx), Some(by)) = (squint::repeat(&cols), squint::repeat(&rows)) else { return Ok(b"0 0 0".to_vec()) };
        let dark = squint::dark(&self.squint(at, z, w, h, [bx * u, by * u])?);
        Ok(format!("{} {} {dark}", (bx * u).round(), (by * u).round()).into_bytes())
    }

    fn frame(&mut self, q: &HashMap<String, String>) -> Answer {
        let num = |k: &str| q.get(k).and_then(|v| v.parse::<f64>().ok()).filter(|v| v.is_finite()).ok_or(format!("Bad value for {k}"));
        let (w, h) = (num("w")? as usize, num("h")? as usize);
        let z = num("z")? as i32;
        if w == 0 || h == 0 || w.saturating_mul(h) > MAX_PIXELS || !(0..=1000).contains(&z) {
            return Err("Bad view".into());
        }
        let every: u64 = q.get("n").map_or(Ok(0), |v| v.parse()).map_err(|_| "Bad number of generations")?;
        let (t, k) = (Instant::now(), (num("k")? as u32).min(60));
        let (left, status) = match (num("step")? > 0., every) {
            (false, _) => (0, "ok".into()),
            (true, 0) => (0, self.step(k)),
            (true, n) => self.advance(n, k),
        };
        if left == 0 || status != "ok" {
            self.fresh();
        }
        let ms = t.elapsed().as_secs_f64() * 1000.;
        let pop = self.engine.live_cells();
        let mut out = format!("{} {pop} {} {ms:.1} {left} {status}\n", self.generation, self.engine.fill()).into_bytes();
        if left == 0 || status != "ok" {
            if num("screen")? > 0. {
                out.append(&mut self.screen());
            } else if q.contains_key("bx") {
                let px = self.squint([num("x")?, num("y")?], z, w, h, [num("bx")?, num("by")?])?;
                out.extend(px.iter().flat_map(|v| v.to_le_bytes()));
            } else {
                let mut pic = Picture { x: num("x")?, y: num("y")?, z, w, h, px: vec![0; w * h], share: vec![] };
                self.engine.draw(&mut pic);
                out.append(&mut pic.px);
            }
        }
        Ok(out)
    }

    /// Answers one request of the page.
    pub fn run(&mut self, path: &str, query: &HashMap<String, String>, body: &[u8]) -> Answer {
        if path != "frame" {
            self.fresh();
        }
        match path {
            "frame" => self.frame(query),
            "about" => self.about(),
            "grid" => self.grid(query),
            "open" => {
                let loaded = load::parse(body)?;
                self.open(loaded, query.get("name").map_or("Pattern", |s| s))
            }
            "reset" => {
                let (p, g, s) = self.start.clone();
                self.screen = s;
                self.put(&p)?;
                self.generation = g;
                self.about()
            }
            "clear" => self.open((load::from_leaves(HashMap::new()), BigInt::default(), None), "Drawing"),
            "random" => {
                let leaves = (-64..64).flat_map(|y| (-64..64).map(move |x| (x, y)));
                // The page can give a seed, to make the same field again.
                let mut r = StdRng::seed_from_u64(query.get("seed").and_then(|v| v.parse().ok()).unwrap_or_else(rand::random));
                let leaves = leaves.map(|k| (k, r.random::<u64>() & (r.random::<u64>() | r.random::<u64>()))).collect();
                self.open((load::from_leaves(leaves), BigInt::default(), None), "Random")
            }
            "cells" => {
                let text = String::from_utf8_lossy(body);
                let n: Vec<i64> = text.split_whitespace().filter_map(|s| s.parse().ok()).collect();
                let cells: Vec<_> = n.chunks_exact(2).map(|c| (c[0], c[1])).collect();
                let mut p = self.engine.state();
                load::set_cells(&mut p, &cells, query.get("on").is_some_and(|v| v == "1"));
                self.put(&p)?;
                self.about()
            }
            #[cfg(not(target_arch = "wasm32"))]
            "cores" => {
                let n = query.get("n").and_then(|v| v.parse::<usize>().ok()).ok_or("Bad number of cores")?;
                self.cores = n.clamp(1, num_cpus::get());
                let p = self.engine.state();
                self.put(&p)?;
                self.about()
            }
            "save" => load::save(&self.engine.state(), &self.generation, self.screen.as_ref()),
            _ => Err("Unknown request".into()),
        }
    }
}

fn unescape(s: &str) -> String {
    let b = s.as_bytes();
    let (mut out, mut i) = (Vec::new(), 0);
    while i < b.len() {
        let hex = (b[i] == b'%').then(|| b.get(i + 1..i + 3)).flatten().and_then(|h| u8::from_str_radix(std::str::from_utf8(h).ok()?, 16).ok());
        out.push(hex.unwrap_or(b[i]));
        i += if hex.is_some() { 3 } else { 1 };
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// "a=1&b=2" as a table.
pub fn query(q: &str) -> HashMap<String, String> {
    q.split('&').filter_map(|p| p.split_once('=')).map(|(k, v)| (k.into(), unescape(v))).collect()
}
