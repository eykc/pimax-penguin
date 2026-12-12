// The K11's front pair uses OpenCV camera axes and factory KB4 intrinsics.
use crate::device::slam::calibration::{camera_calibration, camera_pose_in_imu};
use crate::device::tracking::Tracking;
use monado_sys::math::{pose_invert, pose_transform};
use monado_sys::{
    ht_device_create, multi_create_tracking_override, t_camera_distortion_model, t_camera_orientation,
    t_hand_tracking_create_info, t_stereo_camera_calibration_alloc, t_stereo_camera_calibration_reference,
    xrt_device, xrt_device_destroy, xrt_frame_sink, xrt_input_name, xrt_tracking_override_type,
};
use pimax_protocol::calibration::SlamCalibration;
use std::ptr;

// The graph owns the sinks until camera capture has stopped. The system owns the returned device.
pub fn create(
    doc: &SlamCalibration,
    tracking: &Tracking,
    hmd: *mut xrt_device,
) -> Option<(*mut xrt_device, [*mut xrt_frame_sink; 2])> {
    let [left, right, ..] = doc.cameras.as_slice() else { return None };
    for (index, cam) in [left, right].into_iter().enumerate() {
        if cam.id != index as u32 || cam.model != "FISHEYE_4_PARAMETERS" || cam.distortion.len() < 4
            || (cam.width, cam.height) != (640, 480) {
            warn!("unsupported front camera calibration for Mercury");
            return None;
        }
    }

    let left_in_imu = camera_pose_in_imu(doc, 0)?;
    let mut head_in_left = pose_transform(&pose_invert(&left_in_imu), &tracking.display_in_imu());
    let mut stereo = ptr::null_mut();
    let mut sinks = ptr::null_mut();
    let mut device = ptr::null_mut();
    unsafe {
        t_stereo_camera_calibration_alloc(&mut stereo, t_camera_distortion_model::T_DISTORTION_FISHEYE_KB4);
        let calib = stereo.as_mut()?;
        calib.view = [camera_calibration(left), camera_calibration(right)];
        // The XML rig gives cam1_from_cam0 directly.
        calib.camera_rotation = right.rig_rotation;
        calib.camera_translation = right.rig_translation;
        let mut info = t_hand_tracking_create_info::default();
        info.cams_info.views[0].camera_orientation = t_camera_orientation::CAMERA_ORIENTATION_180;
        info.cams_info.views[1].camera_orientation = t_camera_orientation::CAMERA_ORIENTATION_0;
        let status = ht_device_create(tracking.graph.as_ptr(), stereo, info, &mut sinks, &mut device);
        t_stereo_camera_calibration_reference(&mut stereo, ptr::null_mut());
        if status != 0 {
            return None;
        }
        let attached = multi_create_tracking_override(
            xrt_tracking_override_type::XRT_TRACKING_OVERRIDE_ATTACHED, device, hmd,
            xrt_input_name::XRT_INPUT_GENERIC_HEAD_POSE, &mut head_in_left,
        );
        if attached.is_null() {
            xrt_device_destroy(&mut device);
            return None;
        }
        info!("Mercury camera hand tracking uses Dream Air front cameras 0 and 1");
        Some((attached, [(*sinks).cams[0], (*sinks).cams[1]]))
    }
}
