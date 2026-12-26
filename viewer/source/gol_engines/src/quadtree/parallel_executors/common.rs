//! Shared executor primitives: status state machine, processing data,
//! task types, work-stealing fetcher, and dependency handling.
//!
//! ## Status State Machine
//!
//! Each node carries an `AtomicU8` interpreted as a bit-set (see [`status`]).
//! The bits divide responsibilities so that independent transitions never
//! contend on a single critical section:
//!
//! ```text
//!     NOT_STARTED ─CAS─► PROCESSING ─store─► PENDING ◄──fetch_xor── ACTIVE
//!                        (init barrier:        ▲                      │
//!                         pd not yet           │  CAS preserving      │
//!                         installed)           │  DEPS_LOCK           │
//!                                              └──────────────────────┘
//!                                                      │
//!                                                      │ CAS (DEPS_LOCK==0)
//!                                                      ▼
//!                                                  PROCESSING ─store─► FINISHED
//!                                                  (finish barrier:
//!                                                   pd is being drained,
//!                                                   value is being written)
//! ```
//!
//! Key transitions:
//! - `NOT_STARTED → PROCESSING`: A thread claims the node and is about to
//!   install its [`HashProcessingData`].
//! - `PROCESSING → PENDING`: Init barrier ends; pushers may now register
//!   dependents under `DEPS_LOCK`.
//! - `PENDING → ACTIVE`: A worker dequeues the task and starts computing
//!   (preserving any currently-held `DEPS_LOCK`).
//! - `ACTIVE → PENDING`: Worker is parking the node while waiting for
//!   dependencies (preserves `DEPS_LOCK`).
//! - `ACTIVE → PROCESSING`: Finish barrier; spins until `DEPS_LOCK` is
//!   clear, then no pusher can observe `pd` again.
//! - `PROCESSING → FINISHED`: Result published, dependents drained. A fixed-size
//!   base case can take this transition directly without a pending task.
//!
//! ## Dependents-list synchronization
//!
//! The payload's dependents list is mutated by two parties:
//! - The owner during [`start_processing_node`] (exclusive: status is
//!   `PROCESSING`, pushers spin) and during the finish barrier (exclusive:
//!   status is `PROCESSING`, no `DEPS_LOCK` is held).
//! - Pushers in [`handle_dependency`] under the transient `DEPS_LOCK` bit,
//!   which can coexist with `PENDING` or `ACTIVE` so that the owner is never
//!   blocked from running its computation.
//!
//! ## `waiting_cnt` synchronization
//!
//! The payload's waiting counter is an atomic u16 manipulated lock-free
//! with a bias trick: the owner adds [`WAITING_BIAS`] before scanning its
//! children, increments by one for every dependency it registers, and
//! subtracts the bias after the scan. Notifiers do `fetch_sub(1)`. The bias
//! prevents a notifier from reaching zero while the owner is mid-scan; the
//! thread that observes the counter become zero (either the owner upon
//! `fetch_sub(BIAS)` or the last notifier) re-queues the parent task.

use super::super::{
    LEAF_SIZE, LEAF_SIZE_LOG2, algorithm,
    hashtable::{Idx, NodeAccess},
    node::QuadTreeNode,
    sharded_statistics::{record_last_victim_steal, record_steal, record_status_claim_fail, record_status_claim_success, MetricKind, record_metric},
    spin::Spinner,
    status,
};
use super::processing::{ActiveWork, ProcessingData};
use crossbeam::deque::{Steal, Stealer, Worker};
use smallvec::{SmallVec, smallvec};
use std::{
    mem,
    sync::atomic::{AtomicU8, Ordering},
    thread,
    time::Duration,
};

/// Bias added to `waiting_cnt` while the owner is scanning children. Any
/// value strictly greater than the maximum number of in-flight registrations
/// per scan suffices; we choose a clearly out-of-band value so the counter
/// never collides with a real outstanding-dependency count.
pub const WAITING_BIAS: u16 = 1 << 15;

/// Owner-only intermediate state for a HashLife node. The surrounding payload
/// keeps dependency registration and notification separate from this state.
#[derive(Default)]
pub(super) struct HashWork {
    arr: [Idx; 9],
    mask9_waiting: u32,
    mask4_waiting: u32,
}

impl HashWork {
    pub(super) fn retained_roots(&self, size_log2: u32, roots: &mut Vec<(Idx, u32)>) {
        let (count, waiting) = if self.mask4_waiting != 0 {
            (4, self.mask4_waiting)
        } else if self.mask9_waiting != 0 {
            (9, self.mask9_waiting)
        } else {
            return;
        };
        for (i, &idx) in self.arr[..count].iter().enumerate() {
            if idx != 0 { roots.push((idx, size_log2 - if waiting & (1 << i) != 0 { 1 } else { 2 })); }
        }
    }
}

/// Pure HashLife uses Idx dependents; StreamLife uses its tagged Dependent.
/// The type-erased node cache must use one instantiation throughout a run.
pub(super) type HashProcessingData<Dep> = ProcessingData<HashWork, Dep>;

/// Added for life-multicore. Most of the time goes into waiting for memory, so each thread keeps
/// several tasks in hand and moves them on in turn: every step asks for the memory that the next
/// one reads. A task is only carried out when what it needs has had time to arrive.
/// The steps are hints. They change nothing, and the task itself does not depend on them.
pub(super) struct Prepared {
    pub(super) task: Task,
    stage: u8,
    count: u8,
    hashes: [usize; 5],
}

impl Prepared {
    pub(super) fn new<Meta: Default + Sync>(task: Task, mem: &impl NodeAccess<Meta>) -> Self {
        mem.prefetch(task.idx);
        Self { task, stage: 0, count: 0, hashes: [0; 5] }
    }

    /// For a paused task: its payload is at hand, and its new nodes come next.
    pub(super) fn again<Meta: Default + Sync, Dep>(task: Task, mem: &impl NodeAccess<Meta>) -> Self {
        let mut p = Self { task, stage: 1, count: 0, hashes: [0; 5] };
        p.step::<Meta, Dep>(mem, 0);
        p
    }

    fn look_up<Meta: Default + Sync>(&mut self, parts: &[[Idx; 4]], mem: &impl NodeAccess<Meta>) {
        for (h, &p) in self.hashes.iter_mut().zip(parts) {
            *h = mem.prefetch_bucket(p);
        }
        self.count = parts.len() as u8;
        self.stage = 3;
    }

    /// Takes one step. True when the task should be carried out now.
    pub(super) fn step<Meta: Default + Sync, Dep>(&mut self, mem: &impl NodeAccess<Meta>, generations_log2: u32) -> bool {
        let n = mem.get(self.task.idx);
        match self.stage {
            0 => {
                n.parts().iter().for_each(|&c| mem.prefetch(c));
                // The thread that queued this task may still be letting go of it.
                if n.status.load(Ordering::Acquire) & (status::PENDING | status::ACTIVE) != status::PENDING {
                    return true;
                }
                // SAFETY: a pending node holds a live payload; only the runner of its one task, here, replaces it.
                prefetch_payload(unsafe { n.cache.get_ptr::<HashProcessingData<Dep>>() });
                self.stage = 1;
                false
            }
            1 | 2 => {
                // SAFETY: as above. ACTIVE was clear, so the last owner is done with its work state, and only
                // the holder of this task can become the next one. Others touch just the dependents and counter.
                let work = unsafe { (&*n.cache.get_ptr::<HashProcessingData<Dep>>()).active_work().work };
                let (few, waiting) = if work.mask4_waiting != 0 { (4, work.mask4_waiting) } else { (9, work.mask9_waiting) };
                if waiting == 0 {
                    let [nw, ne, sw, se] = n.parts();
                    if self.task.size_log2 == LEAF_SIZE_LOG2 + 1 || generations_log2 + 2 < self.task.size_log2 {
                        return true;
                    }
                    self.look_up(&algorithm::five_between(mem, nw, ne, sw, se), mem);
                    return false;
                }
                if self.stage == 1 {
                    work.arr[..few].iter().for_each(|&x| mem.prefetch(x));
                    self.stage = 2;
                    return false;
                }
                let mut arr = work.arr;
                for (_, x) in arr[..few].iter_mut().enumerate().filter(|(i, _)| waiting & (1 << i) != 0) {
                    let d = mem.get(*x);
                    if !is_finished(&d.status) {
                        return true;
                    }
                    *x = d.cache.get_value();
                }
                if few == 4 {
                    self.look_up(&[[arr[0], arr[1], arr[2], arr[3]]], mem);
                } else {
                    self.look_up(&[0, 1, 3, 4].map(|i| [arr[i], arr[i + 1], arr[i + 3], arr[i + 4]]), mem);
                }
                false
            }
            3 => {
                self.hashes[..self.count as usize].iter().for_each(|&h| mem.prefetch_head(h));
                self.stage = 4;
                false
            }
            _ => true,
        }
    }
}

fn prefetch_payload<T>(p: *const T) {
    for line in (0..size_of::<T>()).step_by(64) {
        crate::quadtree::hashtable::prefetch(p.cast::<u8>().wrapping_add(line));
    }
}

/// A unit of work representing a node to be processed.
#[derive(Clone, Copy)]
pub struct Task {
    pub idx: Idx,
    pub size_log2: u32,
}

impl super::task_queue::TaskWord for Task {
    fn into_word(self) -> u64 {
        u64::from(self.idx) | (u64::from(self.size_log2) << 32)
    }
    fn from_word(word: u64) -> Self {
        Self::new(word as u32, (word >> 32) as u32)
    }
}

impl Task {
    pub fn new(idx: Idx, size_log2: u32) -> Self {
        Self { idx, size_log2 }
    }
}

pub struct TaskFetcher<'a, T: Send, F: Fn() -> bool, C: Fn() -> bool> {
    thread_idx: usize,
    queue: &'a Worker<T>,
    stealers: &'a [Stealer<T>],
    finish_condition: F,
    cancel_condition: C,
    last_victim: usize,
    rng: rand_chacha::ChaCha8Rng,
}

impl<'a, T: Send, F: Fn() -> bool, C: Fn() -> bool> TaskFetcher<'a, T, F, C> {
    /// Number of tasks to steal at once when work-stealing.
    const STEAL_BATCH_SIZE: usize = 1;
    const IDLE_WAIT_DURATION: Duration = Duration::from_micros(100);

    pub fn new(
        thread_idx: usize,
        queue: &'a Worker<T>,
        stealers: &'a [Stealer<T>],
        finish_condition: F,
        cancel_condition: C,
    ) -> Self {
        Self {
            thread_idx,
            queue,
            stealers,
            finish_condition,
            cancel_condition,
            last_victim: 0,
            rng: <rand_chacha::ChaCha8Rng as rand::SeedableRng>::from_os_rng(),
        }
    }

    /// Fetch a task from local queue or steal from other threads.
    /// Records steal/last-victim stats via thread-local execution statistics.
    pub fn fetch_task(&mut self) -> Option<T> {
        if (self.cancel_condition)() {
            return None;
        }

        // local queue
        if let Some(task) = self.queue.pop() {
            return Some(task);
        }

        if self.stealers.len() <= 1 {
            return None;
        }

        // repeat last successful steal
        let result = self.try_steal(self.last_victim);
        record_last_victim_steal(&result);
        if result.is_some() {
            return result;
        }

        while !(self.finish_condition)() && !(self.cancel_condition)() {
            // power of two choices - choosing a longer queue
            let (i, j) = (self.generate_random_index(), self.generate_random_index());
            let (len_i, len_j) = (self.stealers[i].len(), self.stealers[j].len());
            let (victim_id, victim_len) = if len_i > len_j {
                (i, len_i)
            } else {
                (j, len_j)
            };
            if victim_len > 0
                && let Some(task) = self.try_steal(victim_id)
            {
                self.last_victim = victim_id;
                return Some(task);
            }

            thread::sleep(Self::IDLE_WAIT_DURATION);
        }

        None
    }

    fn generate_random_index(&mut self) -> usize {
        use rand::Rng;
        // don't steal from yourself
        let mut i = self.rng.random_range(0..self.stealers.len() - 1);
        if i >= self.thread_idx {
            i += 1;
        }
        i
    }

    fn try_steal(&mut self, victim_id: usize) -> Option<T> {
        loop {
            let result = self.stealers[victim_id]
                .steal_batch_with_limit_and_pop(self.queue, Self::STEAL_BATCH_SIZE);
            record_steal(&result);
            match result {
                Steal::Success(task) => return Some(task),
                Steal::Empty => return None,
                Steal::Retry => {}
            }
        }
    }
}

/// Check if a status field indicates FINISHED.
pub fn is_finished(status: &AtomicU8) -> bool {
    status.load(Ordering::Acquire) & status::FINISHED != 0
}

/// Initialize a node for processing by transitioning `NOT_STARTED → PROCESSING → PENDING`.
///
/// Returns `true` if this thread successfully claimed the node, `false` if another thread did.
///
/// Steps:
/// 1. CAS `NOT_STARTED → PROCESSING` claims the node and erects an init
///    barrier (pushers spin while `PROCESSING` is observed).
/// 2. Allocate and install [`HashProcessingData`].
/// 3. `fetch_xor` flips `PROCESSING → PENDING`, releasing the barrier with
///    Release semantics so subsequent pushers observe the freshly-installed
///    `ProcessingData`.
pub fn start_processing_node<Meta: Default + Sync, Dep>(
    node: &QuadTreeNode<Meta>,
    dependents: SmallVec<[Dep; 2]>,
) -> bool {
    if node
        .status
        .compare_exchange(
            status::NOT_STARTED,
            status::PROCESSING,
            Ordering::Relaxed,
            Ordering::Relaxed,
        )
        .is_err()
    {
        record_status_claim_fail();
        return false;
    }

    let pd = HashProcessingData::<Dep>::new(dependents);
    node.cache.set_ptr(Box::into_raw(Box::new(pd)));
    // Atomically swap the `PROCESSING` bit for `PENDING` while preserving any
    // other bits (none should be set during init, but `fetch_xor` makes the
    // intent explicit).
    node.status
        .fetch_xor(status::PROCESSING | status::PENDING, Ordering::Release);
    record_status_claim_success();
    true
}

/// How a call of [`update_node_async`] ended.
pub enum Outcome {
    Done(Idx),
    /// Some children are still in flight; whoever finishes the last one queues the task again.
    Waiting,
    /// Nothing is registered and nothing is queued: call again.
    Paused,
}

/// Async work body for a `HashLife` node: drive the node's `ProcessingData`
/// state machine through Stage 1 (9 overlapping children, if `both_stages`)
/// and Stage 2 (4 final children), registering dependencies and pushing
/// child tasks via `enqueue` as needed.
///
/// Returns `Some(result)` if all child results are ready and the node can be
/// finalized; returns `None` when at least one child is still in flight, in
/// which case wake-up duty is transferred via the `waiting_cnt` bias trick
/// (see module docs).
///
/// Generic over `Dep`. Pure `HashLife` runs pass `Dep = Idx` and `dep =
/// task.idx`. `StreamLife` runs that descend through `HashLife` nodes pass
/// `Dep = Dependent` and a tagged-enum value identifying the parent task.
///
/// With `pause` it also stops after creating nodes and before reading them (`Outcome::Paused`), so
/// that their memory can arrive. The caller then still holds the task and calls again.
pub fn update_node_async<Meta, Dep>(
    mem: &impl NodeAccess<Meta>,
    enqueue: impl Fn(Task),
    generations_log2: u32,
    task: &Task,
    parts: [Idx; 4],
    active: ActiveWork<'_, HashWork>,
    dep: Dep,
    pause: bool,
) -> Outcome
where
    Meta: Default + Sync,
    Dep: Copy,
{
    let ActiveWork { work: data, waiting_cnt } = active;
    let both_stages = generations_log2 + 2 >= task.size_log2;
    let [nw, ne, sw, se] = parts;
    if task.size_log2 == LEAF_SIZE_LOG2 + 1 {
        // base case: all four children are leaves
        let steps = if both_stages {
            LEAF_SIZE / 2
        } else {
            1 << generations_log2
        };
        return Outcome::Done(algorithm::update_leaves(mem, nw, ne, sw, se, steps));
    }

    if data.mask4_waiting == 0 {
        // Stage 2 not yet initialized
        if both_stages {
            if data.mask9_waiting == 0 {
                data.arr = algorithm::nine_children_overlapping(mem, nw, ne, sw, se);
                data.mask9_waiting = 0b1_1111_1111;
                if pause {
                    return Outcome::Paused;
                }
            }

            // Bias `waiting_cnt` so concurrent notifiers cannot drive it
            // to zero while we are still scanning.
            waiting_cnt.fetch_add(WAITING_BIAS, Ordering::Relaxed);
            data.arr.iter().for_each(|&x| mem.prefetch(x));
            for (i, x) in data.arr.iter_mut().enumerate() {
                if data.mask9_waiting & (1 << i) == 0 {
                    continue;
                }
                let d = mem.get(*x);
                if task.size_log2 == LEAF_SIZE_LOG2 + 2 {
                    try_complete_base_case(mem, d, generations_log2);
                }
                match handle_dependency(d, dep) {
                    DependencyHandlingResult::Ready => {
                        data.mask9_waiting &= !(1 << i);
                        *x = d.cache.get_value();
                    }
                    DependencyHandlingResult::StartedByThisThread => {
                        waiting_cnt.fetch_add(1, Ordering::Relaxed);
                        d.parts().iter().for_each(|&c| mem.prefetch(c)); // needed when the task starts
enqueue(Task::new(*x, task.size_log2 - 1));
                    }
                    DependencyHandlingResult::StartedByOtherThread => {
                        waiting_cnt.fetch_add(1, Ordering::Relaxed);
                    }
                }
            }
            let prev = waiting_cnt.fetch_sub(WAITING_BIAS, Ordering::AcqRel);

            if data.mask9_waiting != 0 {
                if prev == WAITING_BIAS {
                    // Every dependency we registered already notified
                    // before our `fetch_sub`; re-queue ourselves so the
                    // mask gets re-scanned with their now-`Ready` status.
                    enqueue(Task::new(task.idx, task.size_log2));
                }
                return Outcome::Waiting;
            }
        } else {
            data.arr = algorithm::nine_children_disjoint(mem, nw, ne, sw, se, task.size_log2 - 1);
        }

        let arr4 = algorithm::four_children_overlapping(mem, &data.arr);
        data.arr[..4].copy_from_slice(&arr4);
        data.mask4_waiting = 0b1111;
        if pause {
            return Outcome::Paused;
        }
    }

    waiting_cnt.fetch_add(WAITING_BIAS, Ordering::Relaxed);
    data.arr[..4].iter().for_each(|&x| mem.prefetch(x));
    for (i, x) in data.arr.iter_mut().take(4).enumerate() {
        if data.mask4_waiting & (1 << i) == 0 {
            continue;
        }
        let d = mem.get(*x);
        if task.size_log2 == LEAF_SIZE_LOG2 + 2 {
            try_complete_base_case(mem, d, generations_log2);
        }
        match handle_dependency(d, dep) {
            DependencyHandlingResult::Ready => {
                data.mask4_waiting &= !(1 << i);
                *x = d.cache.get_value();
            }
            DependencyHandlingResult::StartedByThisThread => {
                waiting_cnt.fetch_add(1, Ordering::Relaxed);
                d.parts().iter().for_each(|&c| mem.prefetch(c)); // needed when the task starts
enqueue(Task::new(*x, task.size_log2 - 1));
            }
            DependencyHandlingResult::StartedByOtherThread => {
                waiting_cnt.fetch_add(1, Ordering::Relaxed);
            }
        }
    }
    let prev = waiting_cnt.fetch_sub(WAITING_BIAS, Ordering::AcqRel);

    if data.mask4_waiting != 0 {
        if prev == WAITING_BIAS {
            enqueue(Task::new(task.idx, task.size_log2));
        }
        return Outcome::Waiting;
    }

    Outcome::Done(mem.find_or_create_node(data.arr[0], data.arr[1], data.arr[2], data.arr[3]))
}

// The base case has no child dependencies, so it can finish under the init
// barrier without allocating a task. Other workers observe FINISHED only after
// the result is published; none can register a dependent while PROCESSING is set.
fn try_complete_base_case<Meta: Default + Sync>(
    mem: &impl NodeAccess<Meta>,
    node: &QuadTreeNode<Meta>,
    generations_log2: u32,
) {
    if node.status.load(Ordering::Relaxed) != status::NOT_STARTED {
        return;
    }
    if node
        .status
        .compare_exchange(
            status::NOT_STARTED,
            status::PROCESSING,
            Ordering::Relaxed,
            Ordering::Relaxed,
        )
        .is_err()
    {
        record_status_claim_fail();
        return;
    }
    let [nw, ne, sw, se] = node.parts();
    let steps = 1 << generations_log2.min(LEAF_SIZE_LOG2 - 1);
    let result = algorithm::update_leaves(mem, nw, ne, sw, se, steps);
    node.cache.set_value(result);
    node.status.store(status::FINISHED, Ordering::Release);
    record_status_claim_success();
}

/// RAII guard for the owner-mutex bit (`ACTIVE`).
///
/// `new` transitions `PENDING → ACTIVE` while preserving any currently-held
/// `DEPS_LOCK` overlay bit. If neither `enter_finish_barrier` nor
/// `publish_finished` is called, `Drop` reverts `ACTIVE → PENDING` (again
/// preserving `DEPS_LOCK`).
pub struct ProcessingGuard<'a> {
    status: &'a AtomicU8,
    released: bool,
}

impl<'a> ProcessingGuard<'a> {
    /// Acquire the owner-mutex by transitioning `PENDING → ACTIVE`. Spins
    /// while `PENDING` is not observable (e.g. `PROCESSING` init barrier).
    pub fn new(status: &'a AtomicU8, kind: MetricKind) -> Self {
        let mut spinner = Spinner::new();
        loop {
            let cur = status.load(Ordering::Acquire);
            if cur & status::PENDING != 0 {
                let want = (cur & !status::PENDING) | status::ACTIVE;
                if status
                    .compare_exchange_weak(cur, want, Ordering::AcqRel, Ordering::Relaxed)
                    .is_ok()
                {
                    record_metric(spinner.count(), kind);
                    return Self {
                        status,
                        released: false,
                    };
                }
            }
            spinner.spin();
        }
    }

    /// Cross the finish barrier: `ACTIVE → PROCESSING`, spinning until
    /// `DEPS_LOCK` is clear. After this returns, no pusher can observe the
    /// node as live, so the caller may safely write the result into the
    /// cache slot and drain the dependents list.
    pub fn enter_finish_barrier(&mut self, kind: MetricKind) {
        let mut spinner = Spinner::new();
        while self
            .status
            .compare_exchange_weak(
                status::ACTIVE,
                status::PROCESSING,
                Ordering::AcqRel,
                Ordering::Relaxed,
            )
            .is_err()
        {
            spinner.spin();
        }
        record_metric(spinner.count(), kind);
        // From now on `Drop` must not revert: we have left `ACTIVE` for good.
        self.released = true;
    }

    /// Publish the terminal state: `PROCESSING → FINISHED`. Must be called
    /// after [`Self::enter_finish_barrier`] and after the result has been
    /// written into the cache slot.
    pub fn publish_finished(self) {
        self.status.store(status::FINISHED, Ordering::Release);
        mem::forget(self);
    }
}

impl Drop for ProcessingGuard<'_> {
    fn drop(&mut self) {
        if !self.released {
            // `ACTIVE → PENDING` while preserving `DEPS_LOCK`.
            self.status
                .fetch_xor(status::ACTIVE | status::PENDING, Ordering::Release);
        }
    }
}

/// Result of attempting to handle a dependency.
pub enum DependencyHandlingResult {
    /// Dependency already computed, result available in cache
    Ready,
    /// This thread successfully claimed the dependency for processing
    StartedByThisThread,
    /// Another thread is processing the dependency, we registered as dependent
    StartedByOtherThread,
}

/// Handle a dependency: check if ready, start processing, or register as dependent.
///
/// Registration uses the [`status::DEPS_LOCK`] overlay bit, which can coexist
/// with both `PENDING` and `ACTIVE`. Pushers wait only for initialization,
/// finalization, a fixed-size base case (all encoded as `PROCESSING`),
/// or another concurrent pusher.
///
/// Generic over `Dep`. Pure `HashLife` runs use `Dep = Idx` (registering the
/// parent task's index). `StreamLife` runs that descend through `HashLife` nodes
/// use `Dep = Dependent` (a tagged enum that distinguishes a `HashLife` waiter
/// from a binode waiter). The `HashProcessingData<Dep>` allocated for `n` must
/// be of the same flavor across a single run.
pub fn handle_dependency<Meta: Default + Sync, Dep: Copy>(
    n: &QuadTreeNode<Meta>,
    dep: Dep,
) -> DependencyHandlingResult {
    let mut spinner = Spinner::new();
    loop {
        let cur = n.status.load(Ordering::Acquire);
        if cur & status::FINISHED != 0 {
            record_metric(spinner.count(), MetricKind::HandleDep);
            return DependencyHandlingResult::Ready;
        }
        if cur == status::NOT_STARTED {
            if start_processing_node(n, smallvec![dep]) {
                record_metric(spinner.count(), MetricKind::HandleDep);
                return DependencyHandlingResult::StartedByThisThread;
            }
            // Lost the race; observe the new state on the next iteration.
            continue;
        }
        if cur & status::PROCESSING != 0 {
            // Init, finish, or fixed-size base case; no payload is accessible.
            spinner.spin();
            continue;
        }
        if cur & status::DEPS_LOCK != 0 {
            // Another pusher is mutating the dependents list.
            spinner.spin();
            continue;
        }
        // `cur` has `PENDING` or `ACTIVE` set and no `DEPS_LOCK`. Try to
        // grab the lock without disturbing the work-status bits.
        let want = cur | status::DEPS_LOCK;
        if n.status
            .compare_exchange_weak(cur, want, Ordering::AcqRel, Ordering::Relaxed)
            .is_ok()
        {
            // SAFETY: DEPS_LOCK keeps this published payload alive and protects
            // only its dependents list; an owner may still mutate its work state.
            unsafe { (&*n.cache.get_ptr::<HashProcessingData<Dep>>()).push_dependent(dep) };
            n.status.fetch_and(!status::DEPS_LOCK, Ordering::Release);
            record_metric(spinner.count(), MetricKind::HandleDep);
            return DependencyHandlingResult::StartedByOtherThread;
        }
    }
}
