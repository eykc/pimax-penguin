// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "xr-view.h"
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <math.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define CK(expression) view_check((expression), #expression)
#include "passthrough-camera.h"
#include "passthrough-status.h"
#include "passthrough-floor.h"
#include "passthrough-timing.h"

struct options {
    const char *status, *contact;
    bool overlay, controller;
    float grip_height;
};

static struct options arguments(int argc, char **argv)
{
    struct options o = {.overlay = true};
    static const struct option options[] = {
        {"no-overlay", no_argument, NULL, 'n'}, {"status-file", required_argument, NULL, 's'},
        {"floor-sample", required_argument, NULL, 'f'}, {"controller-contact-height", required_argument, NULL, 'c'},
        {"help", no_argument, NULL, 'h'}, {0},
    };
    int opt;
    while ((opt = getopt_long(argc, argv, "", options, NULL)) != -1) {
        switch (opt) {
        case 'n': o.overlay = false; break;
        case 's': o.status = optarg; break;
        case 'f': o.contact = optarg; break;
        case 'c': {
            char *end;
            o.grip_height = strtof(optarg, &end);
            if (end == optarg || *end || !(o.grip_height >= 0 && o.grip_height <= .30f)) {
                fprintf(stderr, "controller contact height must be 0 to 0.30 metres\n");
                exit(2);
            }
            o.controller = true;
            break;
        }
        case 'h':
            puts("Usage: xrpassthrough [--no-overlay] [--status-file PATH]\n"
                 "       [--floor-sample PATH [--controller-contact-height METRES]]");
            exit(0);
        default: exit(2);
        }
    }
    if (optind != argc || (o.contact && !o.status) || (o.controller && !o.contact)) {
        fprintf(stderr, "xrpassthrough: invalid arguments; see --help\n");
        exit(2);
    }
    return o;
}

static bool has_overlay(void)
{
    uint32_t count;
    CK(xrEnumerateInstanceExtensionProperties(NULL, 0, &count, NULL));
    XrExtensionProperties *props = calloc(count, sizeof(*props));
    if (!props) exit(1);
    for (uint32_t i = 0; i < count; i++) props[i].type = XR_TYPE_EXTENSION_PROPERTIES;
    CK(xrEnumerateInstanceExtensionProperties(NULL, count, &count, props));
    bool found = false;
    for (uint32_t i = 0; i < count; i++)
        if (!strcmp(props[i].extensionName, XR_EXTX_OVERLAY_EXTENSION_NAME)) found = true;
    free(props);
    return found;
}

static bool locate_views(XrSession session, XrViewLocateInfo *info, XrView out[NV])
{
    XrViewState state = {XR_TYPE_VIEW_STATE};
    uint32_t count;
    for (int i = 0; i < NV; i++) out[i] = (XrView){XR_TYPE_VIEW};
    CK(xrLocateViews(session, info, &state, NV, &count, out));
    const XrViewStateFlags valid = XR_VIEW_STATE_ORIENTATION_VALID_BIT | XR_VIEW_STATE_POSITION_VALID_BIT;
    return count == NV && (state.viewStateFlags & valid) == valid;
}

struct camera_view {
    struct camera_stream stream;
    bool prepared;
    uint64_t last_frame;
    struct camera_header calibration;
    XrView eyes[NV];
    int32_t lookup[NV][PT_OUT_W * PT_OUT_H];
    uint8_t rgba[PT_OUT_W * PT_OUT_H * 4];
    struct xr_texture textures[NV];
    XrCompositionLayerProjectionView views[NV];
    PFN_xrConvertTimespecTimeToTimeKHR from_clock;
    struct cadence cadence;
};

static bool camera_frame(struct camera_view *cam, struct xr_view *v, const XrFrameState *frame,
                         const XrVector3f marks[2], const int seen[2])
{
    XrViewLocateInfo info = {
        .type = XR_TYPE_VIEW_LOCATE_INFO, .viewConfigurationType = XR_VIEW_CONFIGURATION_TYPE_PRIMARY_STEREO,
        .displayTime = frame->predictedDisplayTime, .space = v->local,
    };
    struct camera_header header;
    uint64_t now = clock_ms(CLOCK_MONOTONIC);
    bool fresh = camera_read(&cam->stream, &header);
    bool uploaded = false, placed = false, rebuild = false;
    if (fresh && header.capture_ns / 1000000 <= now + 100 && now < header.capture_ns / 1000000 + 500) {
        XrView local[NV], eyes[NV];
        placed = locate_exposure(v->instance, cam->from_clock, v->session, info, header.capture_ns, local);
        bool located = placed || locate_views(v->session, &info, local);
        info.space = v->view;
        if (located && locate_views(v->session, &info, eyes)) {
            rebuild = !cam->prepared || cam->calibration.count != header.count ||
                      memcmp(cam->calibration.lenses, header.lenses, sizeof(header.lenses));
            for (int i = 0; i < NV; i++)
                rebuild |= !same_calibration(cam->eyes[i].pose, eyes[i].pose, cam->eyes[i].fov, eyes[i].fov);
            if (rebuild) {
                for (int i = 0; i < NV; i++) make_lookup(cam->lookup[i], &header, &eyes[i]);
                memcpy(cam->eyes, eyes, sizeof(eyes));
                cam->calibration = header;
                cam->prepared = true;
            }
            for (int i = 0; i < NV; i++) {
                render_camera(cam->rgba, cam->lookup[i], cam->stream.pixels);
                for (int hand = 0; hand < 2; hand++)
                    if (seen[hand]) draw_contact(cam->rgba, local[i].pose, local[i].fov, marks[hand]);
                texture_upload(v, &cam->textures[i], cam->rgba);
                cam->views[i] = (XrCompositionLayerProjectionView){
                    .type = XR_TYPE_COMPOSITION_LAYER_PROJECTION_VIEW, .pose = local[i].pose, .fov = local[i].fov,
                    .subImage = {cam->textures[i].swapchain, {{0, 0}, {PT_OUT_W, PT_OUT_H}}, 0},
                };
            }
            uploaded = true;
            cam->last_frame = now;
        }
    }
    report_cadence(&cam->cadence, now, cam->stream.seq, fresh, uploaded, rebuild, placed, frame->predictedDisplayPeriod);
    return cam->last_frame && now - cam->last_frame < 500;
}

int main(int argc, char **argv)
{
    struct options options = arguments(argc, argv);
    int runtime = runtime_directory();
    if (runtime < 0) {
        fprintf(stderr, "xrpassthrough: XDG_RUNTIME_DIR must be your private desktop runtime directory (0700)\n");
        return 1;
    }
    close(runtime);
    const char *extensions[4] = {XR_KHR_CONVERT_TIMESPEC_TIME_EXTENSION_NAME};
    unsigned count = 1;
    if (options.contact && !options.controller) {
        extensions[count++] = XR_EXT_HAND_TRACKING_EXTENSION_NAME;
        extensions[count++] = XR_EXT_HAND_TRACKING_DATA_SOURCE_EXTENSION_NAME;
    }
    if (options.overlay && has_overlay()) extensions[count++] = XR_EXTX_OVERLAY_EXTENSION_NAME;
    struct xr_view v;
    view_open(&v, "Dream Air passthrough", extensions, count);
    struct floor_inputs floor = {0};
    if (options.contact) init_floor(&floor, v.instance, v.system, v.session, options.controller);
    struct camera_view *cam = calloc(1, sizeof(*cam));
    if (!cam) return 1;
    cam->stream.fd = -1;
    CK(xrGetInstanceProcAddr(v.instance, "xrConvertTimespecTimeToTimeKHR", (PFN_xrVoidFunction *)&cam->from_clock));
    for (int i = 0; i < NV; i++) texture_create(&v, &cam->textures[i], PT_OUT_W, PT_OUT_H);

    struct xr_texture caption;
    struct cue_status requested = {STARTING, -1};
    struct cue_bar last_bar = {-1, -1};
    enum cue_phase last = CUE_COUNT;
    static uint8_t caption_rgba[CUE_W * CUE_H * 4];
    if (options.status) texture_create(&v, &caption, CUE_W, CUE_H);

    XrFrameState frame;
    bool stream_lost = false;
    uint64_t first_visible = 0;
    while (view_frame(&v, &frame)) {
        if (!frame.shouldRender) {
            first_visible = cam->last_frame = 0;
            view_submit(&v, &frame, NULL, 0);
            continue;
        }
        XrVector3f marks[2] = {0};
        int seen[2] = {0};
        if (options.status) requested = read_cue(options.status, requested);
        struct cue_status display = requested;
        if (options.contact && (requested.phase == TOUCH || requested.phase == CONTROLLER)) {
            display.phase = floor_frame(&floor, v.session, v.local, v.view, frame.predictedDisplayTime,
                                        requested.phase, options.grip_height, options.contact, marks, seen);
            if (display.phase == HOLD || display.phase == GRIP_HOLD) display.progress = floor.hold_percent / 100.f;
        }
        const XrCompositionLayerBaseHeader *layers[2];
        uint32_t n = 0;
        XrCompositionLayerProjection projection = {
            .type = XR_TYPE_COMPOSITION_LAYER_PROJECTION, .space = v.local, .viewCount = NV, .views = cam->views,
        };
        uint64_t now = clock_ms(CLOCK_MONOTONIC);
        if (!first_visible) first_visible = now;
        if (camera_frame(cam, &v, &frame, marks, seen)) {
            layers[n++] = (const XrCompositionLayerBaseHeader *)&projection;
        } else if ((cam->last_frame && now - cam->last_frame > 3000) ||
                   (!cam->last_frame && now - first_visible > 45000)) {
            fputs("xrpassthrough: lost the tracking camera stream or stereo poses\n", stderr);
            stream_lost = true;
            view_submit(&v, &frame, NULL, 0);
            break;
        }
        XrCompositionLayerQuad quad;
        if (options.status) {
            struct cue_bar bar = cue_bar(display.phase, display.progress, clock_ms(CLOCK_MONOTONIC));
            if (last != display.phase || bar.first != last_bar.first || bar.end != last_bar.end) {
                draw_cue(caption_rgba, display.phase, bar);
                texture_upload(&v, &caption, caption_rgba);
                last = display.phase;
                last_bar = bar;
            }
            quad = cue_layer(v.view, caption.swapchain);
            layers[n++] = (const XrCompositionLayerBaseHeader *)&quad;
        }
        view_submit(&v, &frame, layers, n);
    }
    if (options.status) texture_close(&v, &caption);
    for (int i = 0; i < NV; i++) texture_close(&v, &cam->textures[i]);
    if (cam->stream.fd >= 0) close(cam->stream.fd);
    free(cam);
    close_floor(&floor);
    view_close(&v);
    return stream_lost ? 1 : 0;
}
