//! Radio presence is independent of optical tracking and IMU warm-up.
use std::sync::atomic::{AtomicI64, AtomicU64, Ordering::Relaxed};

const TIMEOUT_NS: i64 = 2_000_000_000;

#[derive(Default)]
pub struct ControllerLink {
    tick_us: AtomicU64,
    seen_ns: AtomicI64,
}

impl ControllerLink {
    // Only the HID reader writes. Ignore repeated packets, but allow a clock
    // reset on power-up. Use host receipt time for expiry on every thread.
    pub fn report(&self, tick_us: u64, now_ns: i64) {
        if tick_us != 0 && self.tick_us.swap(tick_us, Relaxed) != tick_us {
            self.seen_ns.store(now_ns, Relaxed);
        }
    }

    pub fn connected(&self, now_ns: i64) -> bool {
        let seen = self.seen_ns.load(Relaxed);
        seen != 0 && now_ns - seen < TIMEOUT_NS
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hands_wake_and_expire_independently() {
        let [left, right] = [ControllerLink::default(), ControllerLink::default()];
        let states = |now| [left.connected(now), right.connected(now)];
        let t = 1;
        assert_eq!(states(t), [false, false]);
        left.report(100, t);
        assert_eq!(states(t), [true, false]);
        right.report(200, t + 1);
        assert_eq!(states(t + 1), [true, true]);
        assert_eq!(states(t + TIMEOUT_NS), [false, true]);
        assert_eq!(states(t + TIMEOUT_NS + 1), [false, false]);
        right.report(1, t + TIMEOUT_NS + 2);
        assert_eq!(states(t + TIMEOUT_NS + 2), [false, true]);
    }

    #[test]
    fn a_frozen_or_bad_device_clock_cannot_keep_a_search_alive() {
        let link = ControllerLink::default();
        link.report(0, 1);
        assert!(!link.connected(1));
        link.report(u64::MAX, 2);
        link.report(u64::MAX, TIMEOUT_NS);
        assert!(link.connected(TIMEOUT_NS + 1));
        assert!(!link.connected(TIMEOUT_NS + 2));
    }
}
