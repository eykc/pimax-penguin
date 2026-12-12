// SPDX-License-Identifier: MIT
#include "xr-view.h"

#include <fcntl.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(call) view_check((call), #call)

static const double radians = 0.017453292519943295;
static const float distance_m = 2.0f;
static const float field_width_m = 8.0f;
enum { FIELD = 256, TARGETS = 15 };

struct point { double yaw, pitch; };
struct gaze_action { XrActionSet set; XrAction pose; XrSpace space; };

static XrPath path(XrInstance instance, const char *name)
{
    XrPath p;
    CHECK(xrStringToPath(instance, name, &p));
    return p;
}

static struct gaze_action bind_gaze(const struct xr_view *v)
{
    XrSystemEyeGazeInteractionPropertiesEXT eyes = { .type = XR_TYPE_SYSTEM_EYE_GAZE_INTERACTION_PROPERTIES_EXT };
    XrSystemProperties system = { .type = XR_TYPE_SYSTEM_PROPERTIES, .next = &eyes };
    CHECK(xrGetSystemProperties(v->instance, v->system, &system));
    if (!eyes.supportsEyeGazeInteraction) {
        fputs("pimax-eye: the active headset does not support OpenXR gaze\n", stderr);
        exit(EXIT_FAILURE);
    }
    struct gaze_action g = {0};
    XrActionSetCreateInfo set = {
        .type = XR_TYPE_ACTION_SET_CREATE_INFO,
        .actionSetName = "penguin_eyes", .localizedActionSetName = "Penguin eye tracking",
    };
    CHECK(xrCreateActionSet(v->instance, &set, &g.set));
    XrActionCreateInfo action = {
        .type = XR_TYPE_ACTION_CREATE_INFO, .actionType = XR_ACTION_TYPE_POSE_INPUT,
        .actionName = "gaze", .localizedActionName = "Gaze",
    };
    CHECK(xrCreateAction(g.set, &action, &g.pose));
    XrActionSuggestedBinding binding = {g.pose, path(v->instance, "/user/eyes_ext/input/gaze_ext/pose")};
    XrInteractionProfileSuggestedBinding bindings = {
        .type = XR_TYPE_INTERACTION_PROFILE_SUGGESTED_BINDING,
        .interactionProfile = path(v->instance, "/interaction_profiles/ext/eye_gaze_interaction"),
        .countSuggestedBindings = 1, .suggestedBindings = &binding,
    };
    CHECK(xrSuggestInteractionProfileBindings(v->instance, &bindings));
    XrSessionActionSetsAttachInfo attach = {
        .type = XR_TYPE_SESSION_ACTION_SETS_ATTACH_INFO, .countActionSets = 1, .actionSets = &g.set,
    };
    CHECK(xrAttachSessionActionSets(v->session, &attach));
    XrActionSpaceCreateInfo space = {
        .type = XR_TYPE_ACTION_SPACE_CREATE_INFO, .action = g.pose,
        .poseInActionSpace.orientation.w = 1,
    };
    CHECK(xrCreateActionSpace(v->session, &space, &g.space));
    return g;
}

static bool gaze_ray(const struct xr_view *v, const struct gaze_action *g,
                     XrTime when, XrVector3f *ray)
{
    XrActiveActionSet active = { .actionSet = g->set };
    XrActionsSyncInfo sync = {
        .type = XR_TYPE_ACTIONS_SYNC_INFO, .countActiveActionSets = 1, .activeActionSets = &active,
    };
    XrResult result = xrSyncActions(v->session, &sync);
    if (result == XR_SESSION_NOT_FOCUSED) return false;
    view_check(result, "xrSyncActions");
    XrActionStateGetInfo get = { .type = XR_TYPE_ACTION_STATE_GET_INFO, .action = g->pose };
    XrActionStatePose state = { .type = XR_TYPE_ACTION_STATE_POSE };
    CHECK(xrGetActionStatePose(v->session, &get, &state));
    if (!state.isActive) return false;
    XrSpaceLocation loc = { .type = XR_TYPE_SPACE_LOCATION };
    CHECK(xrLocateSpace(g->space, v->view, when, &loc));
    const XrSpaceLocationFlags tracked = XR_SPACE_LOCATION_ORIENTATION_VALID_BIT |
        XR_SPACE_LOCATION_POSITION_VALID_BIT | XR_SPACE_LOCATION_ORIENTATION_TRACKED_BIT |
        XR_SPACE_LOCATION_POSITION_TRACKED_BIT;
    if ((loc.locationFlags & tracked) != tracked) return false;
    // Rotate the action's forward axis (0, 0, -1) into head space.
    XrQuaternionf q = loc.pose.orientation;
    *ray = (XrVector3f){-2 * (q.x * q.z + q.w * q.y), 2 * (q.w * q.x - q.y * q.z),
                         2 * (q.x * q.x + q.y * q.y) - 1};
    return isfinite(ray->x) && isfinite(ray->y) && ray->z < -0.001f;
}

static XrVector3f target_position(struct point p)
{
    double yaw = p.yaw * radians, pitch = p.pitch * radians;
    return (XrVector3f){distance_m * tan(yaw), distance_m * tan(pitch) / cos(yaw), -distance_m};
}

static XrCompositionLayerQuad quad(const struct xr_view *v, const struct xr_texture *t, float size)
{
    return (XrCompositionLayerQuad){
        .type = XR_TYPE_COMPOSITION_LAYER_QUAD, .space = v->view, .eyeVisibility = XR_EYE_VISIBILITY_BOTH,
        .subImage = {.swapchain = t->swapchain, .imageRect.extent = {(int)t->width, (int)t->height}},
        .pose = {.orientation.w = 1, .position.z = -distance_m}, .size = {size, size},
    };
}

static void make_field(struct xr_view *v, struct xr_texture *field, bool guides)
{
    static uint8_t pixels[FIELD][FIELD][4];
    for (int y = 0; y < FIELD; ++y) {
        for (int x = 0; x < FIELD; ++x) {
            memcpy(pixels[y][x], (uint8_t[]){9, 18, 35, 255}, 4);
        }
    }
    if (guides) {
        const struct point points[] = {{0,0}, {-20,0}, {20,0}, {0,-12}, {0,12}};
        for (unsigned i = 0; i < sizeof(points)/sizeof(points[0]); ++i) {
            XrVector3f p = target_position(points[i]);
            int cx = (int)lroundf(FIELD * (0.5f + p.x / field_width_m));
            int cy = (int)lroundf(FIELD * (0.5f - p.y / field_width_m));
            for (int y = cy - 1; y <= cy + 1; ++y)
                for (int x = cx - 1; x <= cx + 1; ++x)
                    memcpy(pixels[y][x], (uint8_t[]){72, 88, 108, 255}, 4);
        }
    }
    texture_create(v, field, FIELD, FIELD);
    texture_upload(v, field, &pixels[0][0][0]);
}

static bool panel_on(const char *filename)
{
    FILE *f = fopen(filename, "r");
    if (!f) return false;
    int state = fgetc(f);
    fclose(f);
    return state == '1';
}

int main(int argc, char **argv)
{
    bool live = argc == 2 && !strcmp(argv[1], "--live");
    if (!live && (argc != TARGETS + 3 || strcmp(argv[1], "--record-fd"))) {
        fputs("Usage: gaze-view --live | --record-fd <fd> <15 yaw,pitch targets>\n", stderr);
        return 2;
    }
    FILE *samples = NULL;
    if (!live) {
        char *end;
        long fd = strtol(argv[2], &end, 10);
        if (*end || fd < 3 || fd > INT_MAX || fcntl((int)fd, F_SETFD, FD_CLOEXEC) == -1 ||
            !(samples = fdopen((int)fd, "w"))) {
            fputs("pimax-eye: invalid capture descriptor\n", stderr);
            return 2;
        }
    }
    struct point targets[TARGETS];
    for (int i = 0; !live && i < TARGETS; ++i) {
        char extra;
        if (sscanf(argv[i+3], "%lf,%lf%c", &targets[i].yaw, &targets[i].pitch, &extra) != 2 ||
            !(fabs(targets[i].yaw) <= 45 && fabs(targets[i].pitch) <= 45)) return 2;
    }
    const char *panel = getenv("PIMAX_PANEL_READY_FILE");
    if (!panel || !*panel) {
        fputs("pimax-eye: launch through pimax-eye to monitor the display bridge\n", stderr);
        return 2;
    }
    struct xr_view v = {0};
    const char *extensions[] = {XR_EXT_EYE_GAZE_INTERACTION_EXTENSION_NAME};
    view_open(&v, "Pimax gaze", extensions, 1);
    struct gaze_action g = bind_gaze(&v);
    struct xr_texture field = {0}, cursor = {0};
    make_field(&v, &field, live);
    texture_create(&v, &cursor, 4, 4);
    uint8_t white[4 * 4 * 4];
    memset(white, 255, sizeof(white));
    texture_upload(&v, &cursor, white);
    XrCompositionLayerQuad background = quad(&v, &field, field_width_m);
    XrCompositionLayerQuad marker = quad(&v, &cursor, 0.045f);
    const XrCompositionLayerBaseHeader *layers[] = {
        (const XrCompositionLayerBaseHeader *)&background, (const XrCompositionLayerBaseHeader *)&marker
    };

    XrTime previous = 0;
    XrDuration elapsed = 0;
    const XrDuration per_target = 2200000000LL;
    const XrDuration total = live ? 12000000000LL : TARGETS * per_target;
    unsigned tracked = 0;
    double min_yaw = INFINITY, max_yaw = -INFINITY, min_pitch = INFINITY, max_pitch = -INFINITY;
    if (samples) fputs("target,target_yaw_deg,target_pitch_deg,gaze_x,gaze_y,gaze_z\n", samples);
    XrFrameState frame;
    while (elapsed < total && view_frame(&v, &frame)) {
        uint32_t count = 0;
        if (frame.shouldRender) {
            count = 1;
            XrTime now = frame.predictedDisplayTime;
            bool visible = v.state == XR_SESSION_STATE_FOCUSED && panel_on(panel);
            if (visible && previous && now > previous) {
                // Credit the preceding presented frame, bounded across runtime stalls.
                elapsed += now - previous < 250000000 ? now - previous : frame.predictedDisplayPeriod;
            }
            previous = visible ? now : 0;
            XrVector3f ray = {0};
            bool valid = visible && gaze_ray(&v, &g, now, &ray);
            if (elapsed < total && live && valid) {
                double yaw = atan2(ray.x, -ray.z) / radians;
                double pitch = atan2(ray.y, hypot(ray.x, ray.z)) / radians;
                min_yaw = fmin(min_yaw, yaw); max_yaw = fmax(max_yaw, yaw);
                min_pitch = fmin(min_pitch, pitch); max_pitch = fmax(max_pitch, pitch);
                ++tracked;
                marker.pose.position = (XrVector3f){-distance_m * ray.x / ray.z, -distance_m * ray.y / ray.z, -distance_m};
                count = 2;
            } else if (elapsed < total && !live) {
                int i = (int)(elapsed / per_target);
                marker.pose.position = target_position(targets[i]);
                count = 2;
                // Samples immediately after a target change still include the saccade.
                if (valid && elapsed % per_target >= 650000000)
                    fprintf(samples, "%d,%.6g,%.6g,%.8g,%.8g,%.8g\n", i, targets[i].yaw,
                            targets[i].pitch, ray.x, ray.y, ray.z);
            }
        } else {
            previous = 0;
        }
        view_submit(&v, &frame, layers, count);
    }
    texture_close(&v, &cursor);
    texture_close(&v, &field);
    CHECK(xrDestroySpace(g.space));
    CHECK(xrDestroyActionSet(g.set));
    view_close(&v);
    if (elapsed < total) {
        fputs("pimax-eye: session ended before the visible test finished\n", stderr);
        return 1;
    }
    if (samples) return fclose(samples) == 0 ? 0 : 1;
    double horizontal = tracked ? max_yaw - min_yaw : 0;
    double vertical = tracked ? max_pitch - min_pitch : 0;
    fprintf(stderr, "Gaze: %u fully tracked frames, %.1f degrees horizontal, %.1f vertical\n",
            tracked, horizontal, vertical);
    return tracked >= 10 && horizontal >= 4 && vertical >= 4 ? 0 : 1;
}
