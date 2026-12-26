#![warn(clippy::all)]
#![warn(clippy::pedantic)]

mod cancellation;
mod pattern;
pub mod platform;
mod quadtree;
mod simd;
mod topology;
mod traits;

#[cfg(not(any(miri, target_arch = "wasm32")))]
#[global_allocator]
static GLOBAL: mimalloc::MiMalloc = mimalloc::MiMalloc;

pub use cancellation::{CancellationToken, UpdateCancelled};
pub use num_bigint::BigInt;
pub use pattern::{Pattern, PatternFormat, PatternNode};
pub use topology::Topology;
pub use traits::GoLEngine;

pub use quadtree::{HashLifeEngine, Picture, StreamLifeEngine, ViewCache};
pub use simd::SIMDEngine;

pub type DefaultEngine = HashLifeEngine;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");
