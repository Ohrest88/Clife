//! The viewer inside a web page. The page's worker puts a request into memory, calls `call`, and takes the answer
//! from where `out` points: the same requests that the program answers over its local address.
#[path = "../../src/load.rs"]
mod load;
#[path = "../../src/record.rs"]
mod record;
#[path = "../../src/sim.rs"]
mod sim;
#[path = "../../src/squint.rs"]
mod squint;
#[path = "../../src/tiles.rs"]
mod tiles;

use std::{cell::RefCell, sync::Arc};

#[link(wasm_import_module = "env")]
unsafe extern "C" {
    fn random(p: *mut u8, n: usize);
    fn report(p: *const u8, n: usize);
}

/// Where the random numbers come from.
#[unsafe(no_mangle)]
unsafe extern "Rust" fn __getrandom_v03_custom(p: *mut u8, n: usize) -> Result<(), getrandom::Error> {
    // SAFETY: the caller gives `n` bytes at `p`.
    unsafe { random(p, n) };
    Ok(())
}

struct Viewer {
    sim: sim::Sim,
    film: record::Recorder,
    /// The request, then the answer.
    data: Vec<u8>,
}
thread_local!(static VIEWER: RefCell<Option<Viewer>> = const { RefCell::new(None) });

fn with<T>(f: impl FnOnce(&mut Viewer) -> T) -> T {
    VIEWER.with_borrow_mut(|v| f(v.as_mut().expect("start comes first")))
}

/// First of all: how much memory the engine may use, in MB.
#[unsafe(no_mangle)]
extern "C" fn start(mem_mib: u32) {
    std::panic::set_hook(Box::new(|p| {
        let text = p.to_string();
        // SAFETY: the text outlives the call.
        unsafe { report(text.as_ptr(), text.len()) };
    }));
    let sim = sim::Sim::new(1, mem_mib, false, false, Arc::default());
    VIEWER.set(Some(Viewer { sim, film: record::Recorder::default(), data: vec![] }));
}

/// Makes room for a request of `n` bytes and says where.
#[unsafe(no_mangle)]
extern "C" fn room(n: usize) -> *mut u8 {
    with(|v| {
        v.data = vec![0; n];
        v.data.as_mut_ptr()
    })
}

/// Answers the request: the first `path` bytes are like "frame?x=1", the rest is its data. 1 is good, 0 an error text.
#[unsafe(no_mangle)]
extern "C" fn call(path: usize) -> u32 {
    with(|v| {
        let all = std::mem::take(&mut v.data);
        let (path, body) = all.split_at(path);
        let path = String::from_utf8_lossy(path);
        let (path, query) = path.split_once('?').unwrap_or((&path, ""));
        let query = sim::query(query);
        let r = match path.strip_prefix("film-") {
            Some(what) => v.film.run(what, &query, body),
            None => v.sim.run(path, &query, body),
        };
        let ok = r.is_ok();
        v.data = r.unwrap_or_else(String::into_bytes);
        ok.into()
    })
}
#[unsafe(no_mangle)]
extern "C" fn out() -> *const u8 {
    with(|v| v.data.as_ptr())
}
#[unsafe(no_mangle)]
extern "C" fn out_len() -> usize {
    with(|v| v.data.len())
}
