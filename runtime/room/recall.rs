// Saved maps are in the OpenXR head frame used by the raw pose ring.
// A short-lived matcher reads from the camera tap only while it needs images.
use crate::config;
use crate::device::slam::calibration::camera_in_imu;
use crate::util::{env_flag_enabled, runtime_dir};
use monado_sys::math::{pose_invert, pose_transform};
use monado_sys::xrt_pose;
use pimax_protocol::calibration::SlamCalibration;
use serde_json::json;
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::{fs, io};

pub fn saved_room() -> Option<PathBuf> {
    if !env_flag_enabled("PIMAX_ANCHOR", "PIMAX_ROOMMAP", true)
        || !env_flag_enabled("PIMAX_ROOMMAP", "PIMAX_ROOMMAP", true)
        || ["X", "Y", "Z"].iter().any(|axis| {
            std::env::var(format!("XRT_TRACKING_ORIGIN_OFFSET_{axis}"))
                .ok()
                .and_then(|v| v.parse::<f32>().ok())
                .unwrap_or(0.0)
                != 0.0
        })
    {
        return None;
    }
    let room = config::path("room").ok()?.canonicalize().ok()?;
    (room.join("map.bin").is_file() && room.join("room-setup.toml").is_file()).then_some(room)
}

pub fn write_rig(doc: &SlamCalibration, display_in_imu: xrt_pose) -> io::Result<PathBuf> {
    let head_from_imu = pose_invert(&display_in_imu);
    let cams: Vec<_> = doc
        .cameras
        .iter()
        .map(|cam| {
            let pose = pose_transform(&head_from_imu, &camera_in_imu(doc, cam));
            let (t, q) = (pose.position, pose.orientation);
            json!({"id":cam.id, "width":cam.width, "height":cam.height,
            "fx":cam.focal_length[0], "fy":cam.focal_length[1],
            "cx":cam.principal_point[0], "cy":cam.principal_point[1], "k":cam.distortion,
            "body_from_cam":{"t":[t.x,t.y,t.z], "q":[q.x,q.y,q.z,q.w]}})
        })
        .collect();
    let dir = crate::private_config::runtime_state()?;
    let path = dir.join(format!("room-rig-{}.json", std::process::id()));
    fs::write(&path, serde_json::to_vec(&json!({"cams":cams}))?)?;
    Ok(path)
}

fn head_ring() -> io::Result<PathBuf> {
    let dir = runtime_dir()?;
    Ok(std::env::var_os("PIMAX_ANCHOR_HEAD_FILE")
        .filter(|name| !name.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| dir.join("pimax-anchor.head")))
}

pub fn tracked_head(now: i64) -> Option<super::viewpoint::Viewpoint> {
    super::viewpoint::read(&head_ring().ok()?, now)
}

pub fn restore(room: &Path, rig: &Path, frames: &Path) -> io::Result<Child> {
    Command::new(env!("PIMAX_ROOM_MATCHER"))
        .arg("live-apply")
        .arg("--map")
        .arg(room)
        .arg("--calib")
        .arg(rig)
        .arg("--frames")
        .arg(frames)
        .arg("--ring")
        .arg(head_ring()?)
        .args([
            "--pid",
            &std::process::id().to_string(),
            "--min-frames",
            "5",
            "--seconds",
            "45",
            "--apply",
        ])
        .spawn()
}
