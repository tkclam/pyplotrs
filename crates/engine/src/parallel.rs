//! Parallel loops on threads that live only as long as the loop.
//!
//! A pool that outlives the call would not survive `fork`: the child gets the
//! pool without its threads and waits for them forever, which is what a
//! `multiprocessing` pool ran into after its parent had saved a figure. Starting
//! a thread takes some ten microseconds, so callers ask for as many as the work
//! is worth ([`threads_for`]). No result depends on how many there are.

use std::cell::Cell;
use std::sync::Mutex;
use std::sync::atomic::{AtomicUsize, Ordering};

thread_local! {
    /// How many threads a loop started on this thread may use; 0 = all cores.
    static LIMIT: Cell<usize> = const { Cell::new(0) };
}

fn max_threads() -> usize {
    // Not a `OnceLock`: a fork could catch it locked.
    static CORES: AtomicUsize = AtomicUsize::new(0);
    let known = match LIMIT.get() {
        0 => CORES.load(Ordering::Relaxed),
        n => n,
    };
    if known > 0 {
        return known;
    }
    let n = std::thread::available_parallelism().map_or(1, usize::from);
    CORES.store(n, Ordering::Relaxed);
    n
}

/// Run `f` with its loops limited to `n` threads.
pub fn with_threads<R>(n: usize, f: impl FnOnce() -> R) -> R {
    struct Restore(usize);
    impl Drop for Restore {
        fn drop(&mut self) {
            LIMIT.set(self.0);
        }
    }
    let _restore = Restore(LIMIT.replace(n));
    f()
}

/// The threads worth using for `work` units when one should get at least
/// `grain` of them.
pub fn threads_for(work: usize, grain: usize) -> usize {
    (work / grain).clamp(1, max_threads())
}

/// `items.map(f).collect()` on up to `threads` threads, in order. Each thread
/// passes its own `init()`, such as a scratch buffer, to its calls.
pub fn map<I, S, T>(
    items: I,
    threads: usize,
    init: impl Fn() -> S + Sync,
    f: impl Fn(&mut S, I::Item) -> T + Sync,
) -> Vec<T>
where
    I: ExactSizeIterator + Send,
    T: Send,
{
    let cores = max_threads();
    let threads = threads.min(items.len()).clamp(1, cores);
    if threads == 1 {
        let mut state = init();
        return items.map(|item| f(&mut state, item)).collect();
    }
    let queue = Mutex::new(items.enumerate());
    let work = || {
        // Loops inside `f` share the cores.
        with_threads((cores / threads).max(1), || {
            let (mut state, mut done) = (init(), Vec::new());
            loop {
                let next = queue.lock().unwrap().next();
                let Some((i, item)) = next else { return done };
                done.push((i, f(&mut state, item)));
            }
        })
    };
    let mut done = std::thread::scope(|scope| {
        // If the system grants fewer threads, the rest do the work.
        let others: Vec<_> = (1..threads)
            .map_while(|_| std::thread::Builder::new().spawn_scoped(scope, work).ok())
            .collect();
        let mut done = work();
        for other in others {
            done.extend(
                other
                    .join()
                    .unwrap_or_else(|panic| std::panic::resume_unwind(panic)),
            );
        }
        done
    });
    done.sort_unstable_by_key(|(i, _)| *i);
    done.into_iter().map(|(_, value)| value).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn results_come_in_order_at_any_thread_count() {
        let want: Vec<usize> = (0..1000).map(|i| i * i).collect();
        for n in [1, 2, 3, 16] {
            let got = with_threads(n, || map(0..1000usize, 64, || (), |(), i| i * i));
            assert_eq!(got, want);
        }
        assert!(map(0..0usize, 8, || (), |(), i| i).is_empty());
    }

    #[test]
    fn nested_loops_share_the_cores() {
        let inside = with_threads(8, || map(0..2usize, 8, || (), |(), _| max_threads()));
        assert_eq!(inside, [4, 4]);
        assert_eq!(with_threads(3, || threads_for(100, 10)), 3);
        assert_eq!(with_threads(3, || threads_for(19, 10)), 1);
    }

    #[test]
    fn a_panic_reaches_the_caller() {
        let loop_ = || with_threads(4, || map(0..99usize, 4, || (), |(), i| assert!(i < 50)));
        assert!(std::panic::catch_unwind(loop_).is_err());
    }
}
