// Replay a real stereo pair, followed by black frames. There is no OpenXR
// instance, compositor, USB enumeration, or connection to a physical headset.
#include "hg_interface.h"
#include "xrt/xrt_frame.h"

#include <opencv2/imgcodecs.hpp>
#include <cmath>
#include <cstdio>

static bool
valid_skeleton(const xrt_hand_joint_set &hand)
{
    if (!hand.is_active) return false;
    constexpr int required = XRT_SPACE_RELATION_POSITION_VALID_BIT | XRT_SPACE_RELATION_POSITION_TRACKED_BIT |
                             XRT_SPACE_RELATION_ORIENTATION_VALID_BIT | XRT_SPACE_RELATION_ORIENTATION_TRACKED_BIT;
    for (const auto &joint : hand.values.hand_joint_set_default) {
        const auto &pose = joint.relation.pose;
        const auto &p = pose.position;
        const auto &q = pose.orientation;
        if ((joint.relation.relation_flags & required) != required ||
            !std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(p.z) ||
            !std::isfinite(q.x) || !std::isfinite(q.y) || !std::isfinite(q.z) || !std::isfinite(q.w) ||
            !std::isfinite(joint.radius) || joint.radius <= 0) return false;
    }
    return true;
}

int
main(int argc, char **argv)
{
    if (argc != 4) return 2;
    t_stereo_camera_calibration *calibration = nullptr;
    if (!t_stereo_camera_calibration_load(argv[1], &calibration)) return 1;
    const auto size = calibration->view[0].image_size_pixels;
    cv::Mat image = cv::imread(argv[2], cv::IMREAD_GRAYSCALE);
    if (image.rows != size.h || image.cols != size.w * 2) return 1;

    t_hand_tracking_create_info config{};
    t_hand_tracking_sync *tracker = t_hand_tracking_sync_mercury_create(calibration, config, argv[3]);
    t_stereo_camera_calibration_reference(&calibration, nullptr);
    if (tracker == nullptr) return 1;

    xrt_frame frames[2]{};
    for (int i = 0; i < 2; ++i) {
        auto &f = frames[i];
        f.width = size.w;
        f.height = size.h;
        f.stride = image.step;
        f.format = XRT_FORMAT_L8;
        f.data = image.data + i * size.w;
    }

    constexpr int samples = 30;
    int tracked = 0;
    int left = 0;
    int right = 0;
    int both = 0;
    bool lost = false;
    for (int i = 0; i < samples * 2; ++i) {
        if (i == samples) image.setTo(0);
        const int64_t timestamp = 1000000000LL + i * 40000000LL;
        for (auto &f : frames) f.timestamp = f.source_timestamp = timestamp;
        xrt_hand_joint_set hands[2]{};
        int64_t output_time = 0;
        t_ht_sync_process(tracker, &frames[0], &frames[1], &hands[0], &hands[1], &output_time);
        if (i < samples && output_time == timestamp) {
            const bool left_valid = valid_skeleton(hands[0]);
            const bool right_valid = valid_skeleton(hands[1]);
            left += left_valid;
            right += right_valid;
            both += left_valid && right_valid;
            tracked += left_valid || right_valid;
        }
        if (i == samples * 2 - 1) lost = !hands[0].is_active && !hands[1].is_active;
    }
    t_ht_sync_destroy(&tracker);
    std::printf("Stereo replay: left %d, right %d, both %d. %d/%d frames with %d valid joints. Lost on black: %s\n",
                left, right, both, tracked, samples, XRT_HAND_JOINT_COUNT, lost ? "yes" : "no");
    return both >= samples / 2 && lost ? 0 : 1;
}
