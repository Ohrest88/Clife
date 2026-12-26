//! Added for life-multicore: all node storage in one zeroed address range, made of large pages where
//! possible. An `Idx` is then simply a position, with no table of chunks to look through on the way.
//! Memory only becomes real when it is touched.
use crate::platform;
use std::{cell::UnsafeCell, sync::atomic::{AtomicUsize, Ordering::Relaxed}};

pub(super) struct Region<E> {
    ptr: *mut UnsafeCell<E>,
    bytes: usize,
    /// Bytes from the start that may have been written.
    used: AtomicUsize,
}

// SAFETY: plain memory; sharing is governed by the hashtable, exactly as for its former chunks.
unsafe impl<E> Send for Region<E> {}
unsafe impl<E: Sync> Sync for Region<E> {}

impl<E> Region<E> {
    pub(super) fn new(len: usize) -> Self {
        assert!(!std::mem::needs_drop::<E>());
        let bytes = (len * size_of::<E>()).next_multiple_of(2 << 20);
        // Page alignment is enough for every node type.
        let ptr = platform::take(bytes).expect("not enough memory").cast();
        Region { ptr, bytes, used: AtomicUsize::new(0) }
    }

    /// `i` must be below the `len` given to `new`; every `Idx` the table hands out is.
    #[inline(always)]
    pub(super) fn slot(&self, i: u32) -> *mut UnsafeCell<E> {
        debug_assert!((i as usize) < self.bytes / size_of::<E>());
        // SAFETY: see above.
        unsafe { self.ptr.add(i as usize) }
    }

    /// The first `len` slots are about to be used.
    pub(super) fn touch(&self, len: usize) {
        self.used.fetch_max(len * size_of::<E>(), Relaxed);
    }

    /// Asks for a slot's memory without waiting for it.
    #[inline(always)]
    pub(super) fn prefetch(&self, i: u32) {
        prefetch(self.ptr.wrapping_add(i as usize));
    }

    /// Gives all memory back.
    pub(super) fn clear(&mut self) {
        // SAFETY: `&mut self`: nobody else is looking.
        unsafe { platform::wipe(self.ptr.cast(), self.bytes, *self.used.get_mut()) };
        *self.used.get_mut() = 0;
    }
}

#[inline(always)]
pub(in crate::quadtree) fn prefetch<T>(p: *const T) {
    #[cfg(not(target_arch = "x86_64"))]
    let _ = p;
    #[cfg(target_arch = "x86_64")]
    // SAFETY: a prefetch cannot fault.
    unsafe {
        std::arch::x86_64::_mm_prefetch::<{ std::arch::x86_64::_MM_HINT_T0 }>(p.cast());
    }
}

impl<E> Drop for Region<E> {
    fn drop(&mut self) {
        // SAFETY: taken in `new` with this size.
        unsafe { platform::give(self.ptr.cast(), self.bytes, *self.used.get_mut()) };
    }
}
