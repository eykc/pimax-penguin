// Read the newest completed raw pose from the driver's head ring. An Editor can
// create the device well before it starts requesting tracked poses in VR Preview.
use std::fs::File;
use std::os::unix::fs::FileExt;
use std::path::Path;

const HEADER: u64 = 16;
const SLOT: u64 = 40;
const SLOTS: u32 = 128;
const MAX_AGE_NS: i64 = 500_000_000;

#[derive(Clone, Copy)]
pub struct Viewpoint {
    position: [f32; 3],
    orientation: [f32; 4],
}

impl Viewpoint {
    fn changed(self, other: Self) -> bool {
        let distance_sq: f32 = self
            .position
            .iter()
            .zip(other.position)
            .map(|(x, y)| (x - y) * (x - y))
            .sum();
        let dot: f32 = self
            .orientation
            .iter()
            .zip(other.orientation)
            .map(|(x, y)| x * y)
            .sum();
        distance_sq >= 0.15 * 0.15 || dot.abs() <= (15f32.to_radians() / 2.).cos()
    }
}

pub fn read(path: &Path, now: i64) -> Option<Viewpoint> {
    let file = File::open(path).ok()?;
    let mut header = [0; HEADER as usize];
    file.read_exact_at(&mut header, 0).ok()?;
    let seq = u32::from_le_bytes(header[8..12].try_into().ok()?);
    if header[..4] != 0x434e4150u32.to_le_bytes()
        || header[4..8] != 1u32.to_le_bytes()
        || header[12..] != std::process::id().to_le_bytes()
        || seq < 2
        || seq % 2 == 1
    {
        return None;
    }
    // The writer selects a slot using its odd sequence, then publishes odd + 1.
    let index = ((seq - 1) / 2) % SLOTS;
    let mut slot = [0; SLOT as usize];
    file.read_exact_at(&mut slot, HEADER + u64::from(index) * SLOT)
        .ok()?;
    let mut after = [0; HEADER as usize];
    file.read_exact_at(&mut after, 0).ok()?;
    let ts = i64::from_le_bytes(slot[..8].try_into().ok()?);
    if after != header || ts <= 0 || ts.abs_diff(now) > MAX_AGE_NS as u64 || slot[36] & 1 == 0 {
        return None;
    }
    let float = |i: usize| f32::from_le_bytes(slot[i..i + 4].try_into().unwrap());
    let position = [float(8), float(12), float(16)];
    let mut orientation = [float(20), float(24), float(28), float(32)];
    let norm = orientation.iter().map(|v| v * v).sum::<f32>().sqrt();
    if !position.iter().all(|v| v.is_finite()) || !(0.99..=1.01).contains(&norm) {
        return None;
    }
    orientation.iter_mut().for_each(|v| *v /= norm);
    Some(Viewpoint {
        position,
        orientation,
    })
}

#[derive(Default)]
pub struct SearchGate {
    last_attempt: Option<Viewpoint>,
    last_tracked_ns: i64,
    next_probe_ns: i64,
}

impl SearchGate {
    pub fn pause(&mut self, now: i64, tracked: bool) {
        if !tracked {
            self.last_attempt = None;
        }
        self.last_tracked_ns = now;
        self.next_probe_ns = now + MAX_AGE_NS;
    }

    pub fn ready(&mut self, now: i64, sample: impl FnOnce() -> Option<Viewpoint>) -> bool {
        if now < self.next_probe_ns {
            return false;
        }
        self.next_probe_ns = now + MAX_AGE_NS;
        let Some(view) = sample() else { return false };
        let resumed = now - self.last_tracked_ns > 3_000_000_000;
        self.last_tracked_ns = now;
        if resumed || self.last_attempt.is_none_or(|old| old.changed(view)) {
            // Movement at the very end of a failed attempt also deserves a full search.
            self.last_attempt = Some(view);
            return true;
        }
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    #[test]
    fn fresh_valid_pose_from_same_writer_required() {
        let time = 33_000_000_000i64;
        let path =
            std::env::temp_dir().join(format!("pimax-room-view-test-{}", std::process::id()));
        let mut f = File::create(&path).unwrap();
        for n in [0x434e4150, 1, 4, std::process::id()] {
            f.write_all(&n.to_le_bytes()).unwrap();
        }
        let mut image = [0; SLOT as usize * 2];
        let slot = &mut image[SLOT as usize..];
        slot[..8].copy_from_slice(&time.to_le_bytes());
        slot[32..36].copy_from_slice(&1f32.to_le_bytes());
        f.write_all(&image).unwrap();
        assert!(read(&path, time).is_none(), "orientation-only startup");
        f.write_all_at(&[1], HEADER + SLOT + 36).unwrap();
        assert!(read(&path, time).is_some());
        assert!(read(&path, time + 4_000_000_000).is_none(), "idle Editor");
        f.write_all_at(&5u32.to_le_bytes(), 8).unwrap();
        assert!(read(&path, time).is_none(), "partially published pose");
        f.write_all_at(&4u32.to_le_bytes(), 8).unwrap();
        f.write_all_at(&u32::MAX.to_le_bytes(), 12).unwrap();
        assert!(read(&path, time).is_none(), "previous process");
        std::fs::remove_file(path).unwrap();
    }

    #[test]
    fn retry_on_pickup_or_resumed_tracking() {
        let mut gate = SearchGate::default();
        let view = Viewpoint {
            position: [0.; 3],
            orientation: [0., 0., 0., 1.],
        };
        assert!(!gate.ready(0, || None));
        assert!(gate.ready(MAX_AGE_NS, || Some(view)));
        gate.pause(MAX_AGE_NS, true);
        for t in 2..=10 {
            assert!(!gate.ready(t * MAX_AGE_NS, || Some(view)));
        }
        let mut turn = view;
        turn.orientation = [0., 0.5, 0., 0.8660254];
        assert!(gate.ready(11 * MAX_AGE_NS, || Some(turn)));
        gate.pause(11 * MAX_AGE_NS, true);
        for t in 12..=20 {
            assert!(!gate.ready(t * MAX_AGE_NS, || None));
        }
        assert!(
            gate.ready(21 * MAX_AGE_NS, || Some(turn)),
            "same pose after Editor resumes"
        );
        let mut move_up = turn;
        move_up.position[1] += 0.2;
        // Wearer moved just before the previous matcher reached its deadline.
        gate.pause(22 * MAX_AGE_NS, true);
        assert!(gate.ready(23 * MAX_AGE_NS, || Some(move_up)));
        gate.pause(24 * MAX_AGE_NS, false);
        assert!(
            gate.ready(25 * MAX_AGE_NS, || Some(move_up)),
            "fresh view after a stale writer"
        );
    }
}
