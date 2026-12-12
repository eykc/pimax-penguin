use crate::{headring, session};
use serde_json::Value;
use std::path::Path;
use std::time::{Duration, Instant};

// The viewer measures a vertical separation in OpenXR LOCAL. The head ring
// supplies the matching head position in raw SLAM coordinates before room recall.
pub fn measure(path: &Path, ring: &Path, pid: u32) -> Result<f64, String> {
    let contact: Value = serde_json::from_slice(&std::fs::read(path).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let ts = contact["monotonic_ns"].as_i64().filter(|t| *t > 0)
        .ok_or("missing floor contact timestamp")?;
    let dy = contact["floor_minus_head_m"].as_f64().filter(|d| d.is_finite() && *d < 0.0)
        .ok_or("floor contact must be below the tracked head")?;
    let deadline = Instant::now() + Duration::from_millis(150);
    loop {
        if session::writer(ring, session::HEAD)? != pid {
            return Err("floor contact belongs to a different headset session".into());
        }
        if let Ok(samples) = headring::load(ring) {
            if let Some(y) = raw_floor(&samples, ts, dy) {
                return Ok(y);
            }
        }
        if Instant::now() >= deadline {
            return Err("no tracked head pose at the floor contact time; try touching again".into());
        }
        std::thread::sleep(Duration::from_millis(3));
    }
}

fn raw_floor(samples: &[headring::Sample], time: i64, delta_y: f64) -> Option<f64> {
    let sample = headring::nearest(samples, time, 35_000_000)?;
    let y = sample.pose.t[1] + delta_y;
    (sample.valid && y.is_finite()).then_some(y)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::geom::Pose;

    #[test]
    fn touch_uses_the_head_height_at_contact_even_after_the_wearer_stands() {
        let mut kneeling = headring::Sample { ts_ns: 1_000_000_000, pose: Pose::IDENTITY, valid: true };
        kneeling.pose.t[1] = -0.8;
        let standing = headring::Sample { ts_ns: 1_500_000_000, pose: Pose::IDENTITY, valid: true };
        assert_eq!(raw_floor(&[kneeling.clone(), standing], 1_001_000_000, -0.7), Some(-1.5));
        assert_eq!(raw_floor(&[kneeling.clone()], 1_300_000_000, -0.7), None);
        kneeling.valid = false;
        assert_eq!(raw_floor(&[kneeling], 1_001_000_000, -0.7), None);
    }
}
