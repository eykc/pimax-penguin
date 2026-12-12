//! Motion changes a K11 panel-power request; it does not establish wearer presence.

const SECOND: i64 = 1_000_000_000;
const WINDOW: i64 = SECOND / 10;
const RETRY: i64 = 3 * SECOND;
pub(crate) const DEFAULT_SECONDS: u32 = 180;

#[derive(Default)]
struct Motion {
    last_sample: Option<i64>,
    start: i64,
    count: u32,
    gyro_sum: [f32; 3],
    accel_sum: [f32; 3],
    gravity: Option<[f32; 3]>,
    consecutive: u8,
}

fn norm_squared(vector: [f32; 3]) -> f32 {
    vector.into_iter().map(|v| v * v).sum()
}

impl Motion {
    fn observe(&mut self, at: i64, gyro_dps: [f32; 3], accel_g: [f32; 3]) -> bool {
        // Empty IMU reports and clock jumps supply no evidence of movement.
        if !gyro_dps.iter().chain(&accel_g).all(|x| x.is_finite())
            || accel_g == [0.; 3]
            || self.last_sample.is_some_and(|last| at <= last)
        {
            return false;
        }
        if self.last_sample.is_none_or(|last| at - last > WINDOW) {
            *self = Self {
                start: at,
                ..Self::default()
            };
        }
        self.last_sample = Some(at);
        for i in 0..3 {
            self.gyro_sum[i] += gyro_dps[i];
            self.accel_sum[i] += accel_g[i];
        }
        self.count += 1;
        if at - self.start < WINDOW {
            return false;
        }

        // Signed averages reject alternating desk vibration. Comparing acceleration
        // to a slowly following gravity vector works in any resting orientation.
        let n = self.count as f32;
        let gyro = self.gyro_sum.map(|v| v / n);
        let accel = self.accel_sum.map(|v| v / n);
        let gravity = self.gravity.unwrap_or(accel);
        let change: [f32; 3] = std::array::from_fn(|i| accel[i] - gravity[i]);
        self.gravity = Some(std::array::from_fn(|i| gravity[i] + 0.2 * change[i]));
        let moving = self.consecutive >= 2;
        let gyro_limit: f32 = if moving { 1.2 } else { 1.8 }; // degrees/s
        let accel_limit: f32 = if moving { 0.018 } else { 0.035 }; // g
        if self.count >= 4
            && (norm_squared(gyro) >= gyro_limit.powi(2)
                || norm_squared(change) >= accel_limit.powi(2))
        {
            self.consecutive = (self.consecutive + 1).min(2);
        } else {
            self.consecutive = 0;
        }
        self.start = at;
        self.count = 0;
        self.gyro_sum = [0.; 3];
        self.accel_sum = [0.; 3];
        self.consecutive >= 2
    }
}

pub(crate) struct PanelSleep {
    timeout: i64,
    startup: i64,
    armed: bool,
    last_motion: i64,
    motion: Motion,
    target_on: bool,
    pending: bool,
    last_attempt: Option<i64>,
}

impl PanelSleep {
    pub(crate) fn new(seconds: u32, now: i64) -> Self {
        Self {
            timeout: i64::from(seconds) * SECOND,
            startup: now,
            armed: false,
            last_motion: now,
            motion: Motion::default(),
            target_on: true,
            pending: false,
            last_attempt: None,
        }
    }

    pub(crate) fn observe(&mut self, at: i64, gyro_dps: [f32; 3], accel_g: [f32; 3]) {
        if self.motion.observe(at, gyro_dps, accel_g) {
            self.last_motion = at;
        }
    }

    /// Returns a request to send. Only the USB command thread calls this method.
    pub(crate) fn request(&mut self, now: i64, stopping: bool, bridge_on: bool) -> Option<bool> {
        if stopping || self.timeout == 0 {
            return None;
        }
        if !self.armed {
            // Start the idle clock once video actually reaches the panels. A missing
            // bridge log must still allow an unattended headset to go dark.
            if !bridge_on && now - self.startup < 20 * SECOND {
                return None;
            }
            self.last_motion = now;
            self.armed = true;
        }
        let on = now - self.last_motion < self.timeout;
        if on != self.target_on {
            self.target_on = on;
            self.pending = true;
            self.last_attempt = None;
        }
        if !self.pending || self.last_attempt.is_some_and(|last| now - last < RETRY) {
            return None;
        }
        self.last_attempt = Some(now);
        Some(on)
    }

    pub(crate) fn acknowledged(&mut self) {
        self.pending = false;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    const MS: i64 = SECOND / 1000;
    const REST: [f32; 3] = [0., 1., 0.];

    fn awake(timeout: u32) -> PanelSleep {
        let mut p = PanelSleep::new(timeout, 0);
        assert_eq!(p.request(0, false, true), None);
        p
    }

    #[test]
    fn timer_starts_when_bridge_lights_with_bounded_fallback() {
        for (bridge, at) in [(true, 7 * SECOND), (false, 20 * SECOND)] {
            let mut p = PanelSleep::new(3, 0);
            assert_eq!(p.request(at - 1, false, false), None);
            assert_eq!(p.request(at, false, bridge), None);
            assert_eq!(p.request(at + 3 * SECOND - 1, false, bridge), None);
            assert_eq!(p.request(at + 3 * SECOND, false, bridge), Some(false));
        }
        assert_eq!(DEFAULT_SECONDS, 180);
        let mut disabled = awake(0);
        assert_eq!(disabled.request(1000 * SECOND, false, true), None);
    }

    #[test]
    fn stationary_and_vibrating_headsets_sleep_even_with_one_bump() {
        let mut p = awake(1);
        for t in 0..=1000 {
            let vibration = if t % 2 == 0 { 1. } else { -1. };
            let bump = if t == 633 { 160. } else { 0. };
            p.observe(
                t * MS,
                [4. * vibration + 0.16 + bump, 0., 0.],
                [0., 1., 0.05 * vibration],
            );
        }
        assert_eq!(p.request(SECOND, false, true), Some(false));
        p.acknowledged();
        assert_eq!(p.request(7 * SECOND, false, false), None);
    }

    #[test]
    fn sustained_rotation_or_pickup_wakes_without_restarting_session() {
        for use_gyro in [false, true] {
            let mut p = awake(1);
            assert_eq!(p.request(SECOND, false, true), Some(false));
            p.acknowledged();
            for t in 1000..=1500 {
                let (g, a) = if t < 1200 {
                    (0., REST)
                } else if use_gyro {
                    (3., REST)
                } else {
                    (0., [0.15, 1., 0.])
                };
                p.observe(t * MS, [g, 0., 0.], a);
                if t <= 1300 {
                    assert_eq!(p.request(t * MS, false, false), None);
                }
            }
            assert_eq!(p.request(1500 * MS, false, false), Some(true));
            p.acknowledged();
            // Missing IMU samples cannot extend a session's panel timer.
            assert_eq!(p.request(2500 * MS, false, true), Some(false));
        }
    }

    #[test]
    fn lost_ack_retries_and_movement_supersedes_an_unacknowledged_off() {
        let mut p = awake(1);
        assert_eq!(p.request(SECOND, false, true), Some(false));
        assert_eq!(p.request(SECOND + RETRY - 1, false, true), None);
        assert_eq!(p.request(SECOND + RETRY, false, true), Some(false));
        for t in 4100..=4500 {
            p.observe(t * MS, [6., 0., 0.], REST);
        }
        assert_eq!(p.request(4500 * MS, true, false), None);
        assert_eq!(p.request(4500 * MS, false, false), Some(true));
        p.acknowledged();
        assert_eq!(p.request(4501 * MS, false, true), None);
    }

    #[test]
    fn gaps_and_stale_or_invalid_measurements_do_not_wake() {
        let mut p = awake(1);
        assert_eq!(p.request(SECOND, false, true), Some(false));
        p.acknowledged();
        for t in 1100..=1200 {
            p.observe(t * MS, [8., 0., 0.], REST);
        }
        for t in 1700..=1800 {
            p.observe(t * MS, [8., 0., 0.], REST);
        }
        for t in 1801..=2100 {
            p.observe(1750 * MS, [8., 0., 0.], REST);
            p.observe(t * MS, [f32::NAN, 0., 0.], REST);
            p.observe(t * MS, [8., 0., 0.], [0.; 3]);
        }
        assert_eq!(p.request(2100 * MS, false, false), None);
    }

    #[test]
    fn stationary_gyro_bias_after_the_headset_is_put_down_allows_sleep() {
        let mut p = awake(1);
        for t in 0..=2000 {
            let gyro = if t < 500 {
                [0., 9., 0.]
            } else {
                [0.20, 0.72, 0.36]
            };
            p.observe(t * MS, gyro, REST);
        }
        assert_eq!(p.request(2000 * MS, false, true), Some(false));
    }
}
