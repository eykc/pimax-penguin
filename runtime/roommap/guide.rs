use crate::{geom, headring, map};
use headring::Sample;
use std::path::Path;
use std::time::{Duration, Instant};

pub fn progress(step: &str, fraction: Option<f64>) {
    if std::env::var_os("PIMAX_ROOM_SETUP_GUIDE").is_some() {
        match fraction {
            Some(value) => eprintln!("guide {step} {:.3}", value.clamp(0.0, 1.0)),
            None => eprintln!("guide {step}"),
        }
    }
}

pub fn move_to_position(seconds: f64, keep_layout: bool) {
    let start = Instant::now();
    let step = if keep_layout { "rise" } else { "move" };
    while start.elapsed().as_secs_f64() < seconds {
        progress(step, Some(start.elapsed().as_secs_f64() / seconds));
        std::thread::sleep(Duration::from_millis(100));
    }
}

// Advance only on fresh tracking. Walking, changing forward or losing the
// headset pose starts a new hold at the next usable position.
#[derive(Default)]
struct Hold {
    origin: Option<Sample>,
    last_ns: i64,
}

impl Hold {
    fn elapsed(&mut self, sample: &Sample) -> f64 {
        if !sample.valid {
            self.origin = None;
            return 0.0;
        }
        let continuous = (0..=350_000_000).contains(&(sample.ts_ns - self.last_ns));
        self.last_ns = sample.ts_ns;
        if let Some(ref start) = self.origin {
            let angle = map::yaw_of_mat(&sample.pose.r) - map::yaw_of_mat(&start.pose.r);
            if continuous
                && geom::norm(geom::sub(sample.pose.t, start.pose.t)) <= 0.06
                && angle.cos() >= 7.0_f64.to_radians().cos()
            {
                return (sample.ts_ns - start.ts_ns) as f64 * 1e-9;
            }
        }
        self.origin = Some(sample.clone());
        0.0
    }
}

pub fn standing_pose(ring: &Path, seconds: f64) -> Result<Sample, String> {
    let deadline = Instant::now() + Duration::from_secs_f64(seconds + 12.0);
    let mut hold = Hold::default();
    while Instant::now() < deadline {
        // A concurrent ring write can invalidate an individual snapshot.
        // The next poll can recover; only a steady stream completes the hold.
        if let Some(sample) = headring::load(ring)
            .ok()
            .and_then(|mut samples| samples.pop())
        {
            let elapsed = hold.elapsed(&sample);
            if sample.valid && elapsed >= seconds {
                return Ok(sample);
            }
            if seconds > 0.0 {
                progress("aligning", Some(elapsed / seconds));
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    Err("no steady tracked head pose at the centre of the room".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_continuous_steady_tracking_advances_the_hold() {
        let mut sample = Sample {
            pose: geom::Pose::IDENTITY,
            ts_ns: 100_000_000,
            valid: true,
        };
        let mut hold = Hold::default();
        assert_eq!(hold.elapsed(&sample), 0.0);
        sample.ts_ns += 200_000_000;
        assert!(hold.elapsed(&sample) > 0.19);
        sample.pose.t[0] = 0.10;
        assert_eq!(hold.elapsed(&sample), 0.0);
        sample.ts_ns += 100_000_000;
        sample.pose.r = crate::quat::mat_of(crate::quat::qyaw(0.3));
        assert_eq!(hold.elapsed(&sample), 0.0);
        sample.ts_ns += 500_000_000;
        assert_eq!(hold.elapsed(&sample), 0.0);
        sample.ts_ns += 100_000_000;
        sample.valid = false;
        assert_eq!(hold.elapsed(&sample), 0.0);
        sample.valid = true;
        assert_eq!(hold.elapsed(&sample), 0.0);
    }
}
