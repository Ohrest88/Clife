//! Added for life-multicore: what differs between a computer and a web page. In a page (wasm32) there is one
//! thread, no clock of its own, and memory that can only grow, so freed blocks are kept here and used again.
#[cfg(not(target_arch = "wasm32"))]
pub use std::{thread::scope, time::Instant};

#[cfg(target_arch = "wasm32")]
pub use web::{Instant, scope};

/// Zeroed memory that only becomes real when it is touched. `None` if there is not enough.
#[cfg(not(target_arch = "wasm32"))]
pub fn take(bytes: usize) -> Option<*mut u8> {
    // SAFETY: a fresh anonymous mapping.
    unsafe {
        let flags = libc::MAP_PRIVATE | libc::MAP_ANONYMOUS | libc::MAP_NORESERVE;
        let p = libc::mmap(std::ptr::null_mut(), bytes, libc::PROT_READ | libc::PROT_WRITE, flags, -1, 0);
        if p == libc::MAP_FAILED {
            return None;
        }
        libc::madvise(p, bytes, libc::MADV_HUGEPAGE);
        Some(p.cast())
    }
}
/// Makes the memory zero again. Only the first `used` bytes were ever written.
///
/// # Safety
/// `p` and `bytes` are from `take`, and nothing refers to the memory.
#[cfg(not(target_arch = "wasm32"))]
pub unsafe fn wipe(p: *mut u8, bytes: usize, _used: usize) {
    // SAFETY: private anonymous memory reads as zero again after MADV_DONTNEED.
    unsafe { libc::madvise(p.cast(), bytes, libc::MADV_DONTNEED) };
}
/// Gives the memory back. Only the first `used` bytes were ever written.
///
/// # Safety
/// `p` and `bytes` are from `take`, and nothing uses the memory any more.
#[cfg(not(target_arch = "wasm32"))]
pub unsafe fn give(p: *mut u8, bytes: usize, _used: usize) {
    // SAFETY: see above.
    unsafe { libc::munmap(p.cast(), bytes) };
}

#[cfg(target_arch = "wasm32")]
pub use web::{give, take, wipe};

#[cfg(target_arch = "wasm32")]
mod web {
    use std::{marker::PhantomData, sync::Mutex, time::Duration};

    #[link(wasm_import_module = "env")]
    unsafe extern "C" {
        safe fn now() -> f64;
    }

    #[derive(Clone, Copy)]
    pub struct Instant(f64);
    impl Instant {
        pub fn now() -> Self {
            Instant(now())
        }
        pub fn elapsed(&self) -> Duration {
            Duration::from_secs_f64((now() - self.0).max(0.) / 1000.)
        }
    }

    /// Like `std::thread::scope`, but everything runs at once, one after the other.
    pub struct Scope<'a>(PhantomData<&'a ()>);
    pub struct Done<T>(T);
    pub fn scope<'a, T>(f: impl FnOnce(&Scope<'a>) -> T) -> T {
        f(&Scope(PhantomData))
    }
    impl<'a> Scope<'a> {
        pub fn spawn<T>(&self, f: impl FnOnce() -> T + 'a) -> Done<T> {
            Done(f())
        }
    }
    impl<T> Done<T> {
        pub fn join(self) -> Result<T, ()> {
            Ok(self.0)
        }
    }

    const PAGE: usize = 65536;
    /// Free blocks as (start, length), by address. All of them are zero.
    static FREE: Mutex<Vec<(usize, usize)>> = Mutex::new(Vec::new());

    pub fn take(bytes: usize) -> Option<*mut u8> {
        let bytes = bytes.next_multiple_of(PAGE);
        let mut free = FREE.lock().unwrap();
        if let Some(i) = free.iter().position(|f| f.1 >= bytes) {
            let at = free[i].0;
            free[i] = (at + bytes, free[i].1 - bytes);
            if free[i].1 == 0 {
                free.remove(i);
            }
            return Some(at as *mut u8);
        }
        let p = core::arch::wasm32::memory_grow::<0>(bytes / PAGE);
        (p != usize::MAX).then_some((p * PAGE) as *mut u8)
    }
    pub unsafe fn wipe(p: *mut u8, bytes: usize, used: usize) {
        // SAFETY: the caller owns these bytes.
        unsafe { p.write_bytes(0, used.min(bytes)) };
    }
    pub unsafe fn give(p: *mut u8, bytes: usize, used: usize) {
        // SAFETY: the caller owns these bytes.
        unsafe { wipe(p, bytes, used) };
        let (at, bytes) = (p as usize, bytes.next_multiple_of(PAGE));
        let mut free = FREE.lock().unwrap();
        let i = free.partition_point(|f| f.0 < at);
        free.insert(i, (at, bytes));
        if i + 1 < free.len() && at + bytes == free[i + 1].0 {
            free[i].1 += free.remove(i + 1).1;
        }
        if i > 0 && free[i - 1].0 + free[i - 1].1 == at {
            free[i - 1].1 += free.remove(i).1;
        }
    }
}
