use std::fs::{self, DirBuilder, OpenOptions};
use std::io::{self, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

pub struct ConfigDir(PathBuf);

pub fn runtime_state() -> io::Result<PathBuf> {
    let dir = crate::runtime_dir::runtime_dir()?.join("pimax-p3c");
    protect_cache(&dir)?;
    Ok(dir)
}

/// Calibration XML and EDID caches from earlier installs may have been created with the process umask.
pub fn protect_cache(dir: &Path) -> io::Result<()> {
    DirBuilder::new().recursive(true).mode(0o700).create(dir)?;
    let entry = fs::symlink_metadata(dir)?;
    if entry.is_symlink() {
        // An intentionally linked cache is usable when its target is already private.
        return crate::runtime_dir::private_directory(&fs::canonicalize(dir)?);
    }
    if !entry.is_dir() {
        return Err(io::Error::other("expected a per-headset cache directory"));
    }
    let folder = fs::File::open(dir)?;
    let meta = folder.metadata()?;
    if meta.uid() != crate::runtime_dir::uid()
        || (entry.dev(), entry.ino()) != (meta.dev(), meta.ino())
    {
        return Err(io::Error::other(
            "per-headset cache directory ownership changed",
        ));
    }
    if meta.mode() & 0o777 != 0o700 {
        folder.set_permissions(fs::Permissions::from_mode(0o700))?;
    }
    Ok(())
}

impl ConfigDir {
    pub fn new(parent: &Path) -> io::Result<Self> {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        loop {
            let id = NEXT.fetch_add(1, Ordering::Relaxed);
            let path = parent.join(format!("pimax-config-{}-{id}", std::process::id()));
            match DirBuilder::new().mode(0o700).create(&path) {
                Ok(()) => return Ok(Self(path)),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e),
            }
        }
    }

    pub fn write(&self, name: &str, contents: impl AsRef<[u8]>) -> io::Result<PathBuf> {
        let path = self.0.join(name);
        let mut file = OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open(&path)?;
        file.write_all(contents.as_ref())?;
        Ok(path)
    }
}

impl Drop for ConfigDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::MetadataExt;

    #[test]
    fn private_calibration_lives_until_its_tracker_has_read_it() {
        let root = ConfigDir::new(&std::env::temp_dir()).unwrap();
        let first = ConfigDir::new(&root.0).unwrap();
        let second = ConfigDir::new(&root.0).unwrap();
        let file = first.write("calibration.json", "{}").unwrap();
        let other = second.write("calibration.json", "[]").unwrap();
        assert_eq!(fs::metadata(&first.0).unwrap().mode() & 0o777, 0o700);
        let meta = fs::metadata(&file).unwrap();
        assert_eq!(meta.mode() & 0o777, 0o600);
        assert_eq!(meta.uid(), fs::metadata(&root.0).unwrap().uid());
        assert!(first.write("calibration.json", "").is_err());
        drop(first);
        assert!(!file.exists());
        assert_eq!(fs::read_to_string(&other).unwrap(), "[]");
        drop(second);
        assert!(!other.exists());
    }

    #[test]
    fn a_legacy_cache_becomes_private_without_changing_its_parent() {
        let root = ConfigDir::new(&std::env::temp_dir()).unwrap();
        let cache = root.0.join("calibration");
        fs::create_dir(&cache).unwrap();
        fs::set_permissions(&cache, fs::Permissions::from_mode(0o755)).unwrap();
        protect_cache(&cache).unwrap();
        assert_eq!(fs::metadata(&cache).unwrap().mode() & 0o777, 0o700);
        let link = root.0.join("alias");
        std::os::unix::fs::symlink(&cache, &link).unwrap();
        assert!(protect_cache(&link).is_ok());
        fs::set_permissions(&cache, fs::Permissions::from_mode(0o755)).unwrap();
        assert!(protect_cache(&link).is_err());
        assert_eq!(fs::metadata(&cache).unwrap().mode() & 0o777, 0o755);
    }
}
