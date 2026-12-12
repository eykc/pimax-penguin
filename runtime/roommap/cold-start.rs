// Exercise the live commands with the driver's rings and a scene projected through
// the real fisheye camera model. The writer is this test process, never an HMD.
fn rings(dir: &Path, frames: &Path, poses: &[Pose], dt_ns: i64, blank: bool) {
    let pid = std::process::id();
    let mut camera = vec![0; 32];
    for (i, v) in [0x33464350u32, 1, 2, pid, 4, 640, 480, poses.len() as u32]
        .iter()
        .enumerate()
    {
        camera[4 * i..4 * i + 4].copy_from_slice(&v.to_le_bytes());
    }
    let mut head = vec![0; 16 + 128 * 40];
    for (i, v) in [0x434e4150u32, 1, 2, pid].iter().enumerate() {
        head[4 * i..4 * i + 4].copy_from_slice(&v.to_le_bytes());
    }
    for (i, pose) in poses.iter().enumerate() {
        let ts = 1_000_000_000 + i as i64 * dt_ns;
        camera.extend(ts.to_le_bytes());
        camera.extend(((2 * i + 2) as u32).to_le_bytes());
        camera.extend(0u32.to_le_bytes());
        for c in 0..4 {
            let pgm = std::fs::read(frames.join(format!("{i:06}/cam{c}.pgm"))).unwrap();
            let image = &pgm[pgm.len() - 640 * 480..];
            if blank {
                camera.resize(camera.len() + image.len(), 0);
            } else {
                camera.extend(image);
            }
        }
        let slot = &mut head[16 + i * 40..16 + (i + 1) * 40];
        slot[..8].copy_from_slice(&ts.to_le_bytes());
        for (j, v) in pose
            .t
            .into_iter()
            .chain(p3c_roommap::quat::quat_of(&pose.r))
            .enumerate()
        {
            slot[8 + 4 * j..12 + 4 * j].copy_from_slice(&(v as f32).to_le_bytes());
        }
        slot[36..40].copy_from_slice(&1u32.to_le_bytes());
    }
    std::fs::write(dir.join("pimax-anchor.head"), head).unwrap();
    std::fs::write(dir.join("p3c-cam.frames"), camera).unwrap();
}

#[test]
fn mapped_floor_across_cold_sessions() {
    use p3c_roommap::{geom, map::RoomMap, setup::RoomSetup};
    use std::io::{BufRead, BufReader};
    use std::process::{Command, Stdio};
    let dir = tmp("cold-origin");
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700)).unwrap();
    let map_dir = dir.join("map");
    let offset = dir.join("custom-offset");
    // A stationary, tilted headset sees a textured room. One keyframe must suffice
    // to recognize that view when it is seen later from another tracker origin.
    let tilt: f64 = 0.12;
    let body = Pose {
        r: mat_of([(tilt / 2.0).sin(), 0.0, 0.0, (tilt / 2.0).cos()]),
        t: [0., 1.6, 0.],
    };
    let poses = vec![body; 6];
    let (frames, _) = write_session(&dir, &poses, &poses, &Room::default());
    std::fs::write(dir.join("calib.json"), calib_json()).unwrap();
    let command = |args: &[&str]| {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_p3c-roommap"));
        cmd.args(args)
            .current_dir(&dir)
            .env("XDG_RUNTIME_DIR", &dir)
            .env("PIMAX_ANCHOR_FILE", &offset)
            .env("PIMAX_ROOM_SETUP_GUIDE", "1");
        cmd
    };
    let output = |args: &[&str]| {
        let result = command(args).output().unwrap();
        eprintln!(
            "{}\n{}",
            String::from_utf8_lossy(&result.stdout),
            String::from_utf8_lossy(&result.stderr)
        );
        result
    };
    let run = |args: &[&str]| output(args).status.success();
    let mut first_capture = poses.clone();
    first_capture[0].t[1] += 0.7; // The featureless first frame cannot establish the map origin.
    rings(&dir, &frames, &first_capture, 130_000_000, false);
    let camera = dir.join("p3c-cam.frames");
    let mut input = std::fs::read(&camera).unwrap();
    input[48..48 + 4 * 640 * 480].fill(0);
    std::fs::write(&camera, input).unwrap();
    assert!(run(&[
        "live-build",
        "--out",
        "map",
        "--calib",
        "calib.json",
        "--seconds",
        "0.2",
        "--min-points",
        "30"
    ]));
    let map = RoomMap::load(&map_dir).unwrap();
    assert_eq!(map.keyframes.len(), 1);
    assert!(map.keyframes[0].pose.t[1].abs() < 0.0001);
    assert!((map.keyframes[0].pose.r[1][2] - body.r[1][2]).abs() < 0.0001);
    let mut setup = RoomSetup::new("test", "floor");
    setup.floor_y = -1.6;
    setup.head_m = 1.6;
    setup.save(&map_dir).unwrap();
    // The second SLAM world is rotated and translated: the same head now has
    // a different raw height. The floor in STAGE must still be at zero.
    let map_from_second = Pose {
        r: mat_of(qyaw(0.38)),
        t: [0.32, -0.78, 0.17],
    };
    let map_body = Pose {
        r: body.r,
        t: [0.; 3],
    };
    let raw_head = map_from_second.inverse().compose(&map_body);
    let second = vec![raw_head; poses.len()];
    let apply = [
        "live-apply",
        "--map",
        "map",
        "--calib",
        "calib.json",
        "--seconds",
        "0.01",
        "--min-frames",
        "5",
        "--apply",
    ];
    rings(&dir, &frames, &second, 130_000_000, false);
    assert!(run(&apply));
    let valid = std::fs::read_to_string(&offset).unwrap();
    // The camera ring can be published before the corresponding tracked poses.
    // Only the last image has a partner when the matcher first reads the ring.
    let head_path = dir.join("pimax-anchor.head");
    let full_head = std::fs::read(&head_path).unwrap();
    let mut late = full_head.clone();
    late[16..16 + 5 * 40].fill(0);
    std::fs::write(&head_path, late).unwrap();
    let delayed = [
        "live-apply", "--map", "map", "--calib", "calib.json",
        "--seconds", "2.5", "--min-frames", "5", "--apply",
    ];
    let mut child = command(&delayed)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut paired = false;
    for line in BufReader::new(child.stderr.take().unwrap()).lines() {
        let line = line.unwrap();
        if !paired && line.contains("-> ok, inliers") {
            let next = dir.join("complete-head");
            std::fs::write(&next, &full_head).unwrap();
            std::fs::rename(next, &head_path).unwrap();
            paired = true;
        }
    }
    let result = child.wait_with_output().unwrap();
    assert!(paired, "the first camera frame with a head pose must match");
    assert!(result.status.success(), "retry images after their head poses arrive");
    assert!(String::from_utf8_lossy(&result.stdout).contains("6/6 frames, 6 consistent"));
    let fields: Vec<f64> = valid
        .lines()
        .find_map(|l| l.strip_prefix("pose "))
        .unwrap()
        .split_whitespace()
        .map(|v| v.parse().unwrap())
        .collect();
    let recovered = Pose {
        t: [fields[0], fields[1], fields[2]],
        r: mat_of([fields[3], fields[4], fields[5], fields[6]]),
    };
    let eye = recovered.compose(&raw_head);
    let pos_error = geom::norm(geom::sub(eye.t, [0., 1.6, 0.]));
    let yaw_error = (p3c_roommap::map::yaw_of_mat(&recovered.r) - 0.38)
        .abs()
        .to_degrees();
    eprintln!("cold-start error: {pos_error:.4} m, {yaw_error:.3} degrees");
    assert!(pos_error < 0.05 && yaw_error < 2.0);
    // In the rotated second session a touch identifies a floor 25 cm lower.
    // Correcting only the floor must retain the saved horizontal layout.
    setup.centre = [0.4, -0.2];
    setup.yaw = 0.25;
    setup.play_area = [1.5, 2.5];
    setup.save(&map_dir).unwrap();
    let contact = dir.join("contact.json");
    std::fs::write(&contact, r#"{"monotonic_ns":1260000000,"floor_minus_head_m":-1.85}"#).unwrap();
    let pid = std::process::id().to_string();
    let touch = ["setup", "capture", "--map", "map", "--calib", "calib.json",
        "--seconds", "0.1", "--move-seconds", "0.05", "--stand-seconds", "0", "--min-frames", "5",
        "--pid", &pid, "--contact", "contact.json", "--keep-layout"];
    rings(&dir, &frames, &second, 130_000_000, false);
    let result = output(&touch);
    assert!(result.status.success());
    let log = String::from_utf8_lossy(&result.stderr);
    let stages: Vec<&str> = log.lines().filter_map(|line| line.strip_prefix("guide "))
        .filter_map(|line| line.split_whitespace().next()).collect();
    assert_eq!(stages, ["rise", "recognising", "saving"]);
    let adjusted = RoomSetup::load(&map_dir).unwrap().unwrap();
    assert!((adjusted.floor_y + 1.85).abs() < 0.01);
    assert!((adjusted.head_m - 1.85).abs() < 0.01);
    assert_eq!(adjusted.centre, setup.centre);
    assert!((adjusted.yaw - setup.yaw).abs() < 1e-5);
    assert_eq!(adjusted.play_area, setup.play_area);
    std::fs::write(&contact, r#"{"monotonic_ns":100,"floor_minus_head_m":-1.0}"#).unwrap();
    assert!(!run(&touch));
    assert_eq!(RoomSetup::load(&map_dir).unwrap().unwrap(), adjusted);
    // A map without measured floor metadata may still apply a map-only offset.
    let floor = RoomSetup::path(&map_dir);
    std::fs::remove_file(&floor).unwrap();
    assert!(run(&apply));
    let map_only = std::fs::read_to_string(&offset).unwrap();
    assert_ne!(map_only, valid);
    for broken in [
        "floor_y = broken",
        "centre = [0, ignore, 0]\nyaw_deg = 0\nfloor_y = 0",
        "centre = [0, 0]\nyaw_deg = 0\nfloor_y = 0\nfloor_y = 1",
    ] {
        std::fs::write(&floor, broken).unwrap();
        std::fs::write(&offset, &valid).unwrap();
        let result = output(&apply);
        assert!(!result.status.success(), "a corrupt saved setup must fail");
        assert!(String::from_utf8_lossy(&result.stderr).contains("room-setup.toml"));
        assert_eq!(std::fs::read_to_string(&offset).unwrap(), valid);
    }
    std::fs::remove_file(&floor).unwrap();
    std::os::unix::fs::symlink("missing-target", &floor).unwrap();
    assert!(!run(&apply), "a dangling setup link is not a map-only room");
    assert_eq!(std::fs::read_to_string(&offset).unwrap(), valid);
    std::fs::remove_file(&floor).unwrap();
    setup.save(&map_dir).unwrap();
    rings(&dir, &frames, &second, 10_000_000, false);
    assert!(
        !run(&apply),
        "support shorter than half a second must fail, including at timeout"
    );
    rings(&dir, &frames, &second, 130_000_000, true);
    assert!(!run(&apply), "a blank camera image has no room fix");
    rings(&dir, &frames, &second, 130_000_000, false);
    let mut wrong_pid = apply.to_vec();
    wrong_pid.extend(["--pid", "1"]);
    assert!(!run(&wrong_pid));
    let path = dir.join("pimax-anchor.head");
    let mut dead = std::fs::read(&path).unwrap();
    dead[12..16].copy_from_slice(&u32::MAX.to_le_bytes());
    std::fs::write(path, dead).unwrap();
    assert!(!run(&apply));
    assert_eq!(std::fs::read_to_string(&offset).unwrap(), valid);
    assert!(!dir.join("pimax-anchor.offset").exists());
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn regular_ring_writes_refresh_mtime_and_publish_complete_snapshots() {
    use p3c_roommap::session;
    use std::os::unix::fs::FileExt;
    use std::time::{Duration, SystemTime};

    let dir = tmp("ring-writer");
    let path = dir.join("head");
    let mut bytes = Vec::new();
    let pid = std::process::id();
    for value in [session::HEAD, 1, 2, pid] {
        bytes.extend(value.to_le_bytes());
    }
    bytes.extend(b"old pose");
    bytes.resize(16 + 128 * 40, 0);
    std::fs::write(&path, &bytes).unwrap();
    let file = std::fs::File::options().write(true).open(&path).unwrap();
    file.set_modified(SystemTime::now() - Duration::from_secs(20))
        .unwrap();
    assert!(session::writer(&path, session::HEAD).is_err());
    file.write_all_at(&3u32.to_le_bytes(), 8).unwrap();
    file.write_all_at(b"new pose", 16).unwrap();
    assert!(session::snapshot(&path, session::HEAD).is_err(), "unpublished payload");
    file.write_all_at(&4u32.to_le_bytes(), 8).unwrap();
    assert_eq!(session::writer(&path, session::HEAD).unwrap(), pid);
    assert_eq!(&session::snapshot(&path, session::HEAD).unwrap()[16..24], b"new pose");
    file.set_len(bytes.len() as u64 + 1).unwrap();
    assert!(session::snapshot(&path, session::HEAD).is_err());
    let mut camera: Vec<u8> = [session::CAMERAS, 1, 2, pid, 1, 2, 2, 1]
        .into_iter().flat_map(u32::to_le_bytes).collect();
    camera.resize(32 + 16 + 4, 0);
    std::fs::write(&path, &camera).unwrap();
    assert_eq!(session::snapshot(&path, session::CAMERAS).unwrap(), camera);
    camera[20..24].copy_from_slice(&641u32.to_le_bytes());
    std::fs::write(&path, &camera).unwrap();
    assert!(session::snapshot(&path, session::CAMERAS).is_err());
    std::fs::remove_dir_all(dir).unwrap();
}

#[test]
fn use_only_private_default_paths_for_stage_bounds() {
    use std::os::unix::fs::PermissionsExt;
    use std::process::Command;
    let dir = tmp("stage-dir");
    let mut command = Command::new(env!("CARGO_BIN_EXE_p3c-roommap"));
    command.args(["stage-bounds", "--width", "2", "--depth", "2", "--pid", "1"]);
    command.env_remove("XDG_RUNTIME_DIR");
    assert!(!command.output().unwrap().status.success());
    command.env("XDG_RUNTIME_DIR", &dir);
    std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o755)).unwrap();
    assert!(!command.output().unwrap().status.success());
    assert!(!dir.join("pimax-stage-bounds").exists());
    std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700)).unwrap();
    assert!(command.output().unwrap().status.success());
    assert!(dir.join("pimax-stage-bounds").is_file());
    std::fs::remove_dir_all(dir).unwrap();
}

#[test]
fn ordinary_pgm_images_are_not_live_rings() {
    let dir = tmp("pgm");
    let frame = dir.join("000000");
    std::fs::create_dir(&frame).unwrap();
    std::fs::write(frame.join("cam0.pgm"), b"P5\n2 2\n255\nABCD").unwrap();
    let decoded = p3c_roommap::frames::load(&dir, 1).unwrap();
    assert_eq!(decoded[0].images[0].data, b"ABCD");
    std::fs::remove_dir_all(dir).unwrap();
}
