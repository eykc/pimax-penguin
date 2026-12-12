// The camera and head-pose rings come from the same Monado process. Its coordinate
// system restarts with the process, so an offset fitted to an earlier writer is unusable.
use std::fs::File;
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};
use std::time::Duration;

pub const HEAD: u32 = 0x434e4150;
pub const CAMERAS: u32 = 0x33464350;

pub fn path(explicit: Option<PathBuf>, name: &str) -> Result<PathBuf, String> {
    match explicit {
        Some(path) => Ok(path),
        None => crate::runtime_dir::runtime_dir()
            .map(|p| p.join(name))
            .map_err(|e| e.to_string()),
    }
}

fn header(file: &File) -> std::io::Result<[u8; 16]> {
    let mut h = [0; 16];
    file.read_exact_at(&mut h, 0)?;
    Ok(h)
}

pub fn snapshot(path: &Path, magic: u32) -> Result<Vec<u8>, String> {
    let read_error = |e| format!("{}: {e}", path.display());
    for _ in 0..4 {
        let file = File::open(path).map_err(read_error)?;
        let before = header(&file).map_err(read_error)?;
        if before[..4] != magic.to_le_bytes() || before[4..8] != 1u32.to_le_bytes() {
            return Err(format!("{}: invalid ring header", path.display()));
        }
        if before[8] & 1 == 0 {
            let mut dimensions = [0u8; 16];
            let size = match magic {
                HEAD => 16 + 128 * 40,
                CAMERAS => {
                    file.read_exact_at(&mut dimensions, 16)
                        .map_err(read_error)?;
                    let field = |i| u32::from_le_bytes(dimensions[i..i + 4].try_into().unwrap());
                    let (c, w, h, slots) = (field(0), field(4), field(8), field(12));
                    if !(1..=4).contains(&c)
                        || !(1..=640).contains(&w)
                        || !(1..=480).contains(&h)
                        || !(1..=8).contains(&slots)
                    {
                        return Err(format!(
                            "{}: unsupported camera ring dimensions",
                            path.display()
                        ));
                    }
                    (32 + slots * (16 + c * w * h)) as usize
                }
                _ => return Err("unknown ring format".into()),
            };
            let meta = file.metadata().map_err(read_error)?;
            if !meta.is_file() || meta.len() != size as u64 {
                return Err(format!("{}: invalid ring length", path.display()));
            }
            let mut data = vec![0; size];
            file.read_exact_at(&mut data, 0).map_err(read_error)?;
            if data[..16] == before
                && (magic != CAMERAS || data[16..32] == dimensions)
                && header(&file).map_err(read_error)? == before
            {
                return Ok(data);
            }
        }
        std::thread::yield_now();
    }
    Err(format!("{} changed during read", path.display()))
}

pub fn writer(path: &Path, magic: u32) -> Result<u32, String> {
    let read_error = |e| format!("{}: {e}", path.display());
    let file = File::open(path).map_err(read_error)?;
    let h = header(&file).map_err(read_error)?;
    if h[..4] != magic.to_le_bytes() || h[4..8] != 1u32.to_le_bytes() {
        return Err(format!("{}: invalid ring header", path.display()));
    }
    let pid = u32::from_le_bytes(h[12..16].try_into().unwrap());
    // Both producers publish with write(2), including on XDG_RUNTIME_DIR's tmpfs.
    let modified = file
        .metadata()
        .and_then(|m| m.modified())
        .map_err(read_error)?;
    let fresh = modified
        .elapsed()
        .is_ok_and(|age| age <= Duration::from_secs(3));
    if !fresh || pid == 0 || !Path::new(&format!("/proc/{pid}")).is_dir() {
        return Err(format!("{} has no active writer", path.display()));
    }
    Ok(pid)
}

pub struct Session {
    pub pid: u32,
    frames: PathBuf,
    head: PathBuf,
}

impl Session {
    pub fn open(frames: &Path, head: &Path) -> Result<Self, String> {
        let session = Self {
            pid: writer(head, HEAD)?,
            frames: frames.into(),
            head: head.into(),
        };
        session.check(None)?;
        Ok(session)
    }

    pub fn check(&self, expected: Option<u32>) -> Result<(), String> {
        if writer(&self.frames, CAMERAS)? != self.pid
            || writer(&self.head, HEAD)? != self.pid
            || expected.is_some_and(|pid| pid != self.pid)
        {
            return Err(
                "head and camera samples must belong to the same active Monado session".into(),
            );
        }
        Ok(())
    }
}
