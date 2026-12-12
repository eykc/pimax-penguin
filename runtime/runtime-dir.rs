use std::fs;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

unsafe extern "C" {
    fn geteuid() -> u32;
}

pub fn uid() -> u32 {
    // POSIX geteuid takes no arguments and cannot fail.
    unsafe { geteuid() }
}

pub fn private_directory(path: &Path) -> io::Result<()> {
    let meta = fs::symlink_metadata(path)?;
    if !meta.is_dir() || meta.uid() != uid() || meta.mode() & 0o777 != 0o700 {
        return Err(io::Error::other(format!(
            "{} must be owned by the session user with mode 0700",
            path.display()
        )));
    }
    Ok(())
}

pub fn runtime_dir() -> io::Result<PathBuf> {
    let path = std::env::var_os("XDG_RUNTIME_DIR")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .ok_or_else(|| io::Error::other("XDG_RUNTIME_DIR must name an absolute directory"))?;
    private_directory(&path)?;
    Ok(path)
}

pub fn private_file(path: PathBuf) -> io::Result<PathBuf> {
    let path = std::path::absolute(path)?;
    let parent = path
        .parent()
        .ok_or_else(|| io::Error::other("expected a filename"))?;
    private_directory(parent)?;
    Ok(path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{DirBuilderExt, PermissionsExt};

    #[test]
    fn require_a_private_user_directory() {
        let dir = std::env::temp_dir().join(format!("pimax-dir-test-{}", std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        assert!(private_directory(&dir).is_ok());
        assert_eq!(fs::metadata(&dir).unwrap().uid(), uid());
        assert!(private_file(dir.join("ring")).is_ok());
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o755)).unwrap();
        assert!(private_directory(&dir).is_err());
        assert!(private_file(dir.join("ring")).is_err());
        fs::remove_dir(dir).unwrap();
    }
}
