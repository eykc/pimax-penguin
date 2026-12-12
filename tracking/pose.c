#define _POSIX_C_SOURCE 200809L
#define XR_USE_TIMESPEC
#include <time.h>
#include <openxr/openxr.h>
#include <openxr/openxr_platform.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static XrInstance instance;

static int check(XrResult result, const char *call)
{
    if (result == XR_SUCCESS)
        return 1;
    char detail[XR_MAX_RESULT_STRING_SIZE] = "";
    if (instance)
        xrResultToString(instance, result, detail);
    fprintf(stderr, "%s returned %d %s\n", call, (int)result, detail);
    return 0;
}

#define REQUIRE(call) do { if (!check((call), #call)) goto cleanup; } while (0)

static int64_t monotonic(struct timespec *time)
{
    clock_gettime(CLOCK_MONOTONIC, time);
    return (int64_t)time->tv_sec * 1000000000 + time->tv_nsec;
}

struct counts {
    int polls, orientation_valid, orientation_tracked, position_valid, position_tracked, fully_tracked;
    int changes;
    int64_t last_tracked;
    XrVector3f first, previous;
    double excursion;
};

static void count_location(struct counts *c, const XrSpaceLocation *location, int64_t time)
{
    XrSpaceLocationFlags flags = location->locationFlags;
    int ov = !!(flags & XR_SPACE_LOCATION_ORIENTATION_VALID_BIT);
    int ot = !!(flags & XR_SPACE_LOCATION_ORIENTATION_TRACKED_BIT);
    int pv = !!(flags & XR_SPACE_LOCATION_POSITION_VALID_BIT);
    int pt = !!(flags & XR_SPACE_LOCATION_POSITION_TRACKED_BIT);
    c->polls++;
    c->orientation_valid += ov;
    c->orientation_tracked += ot;
    c->position_valid += pv;
    c->position_tracked += pt;
    if (!(ov && ot && pv && pt))
        return;
    XrVector3f p = location->pose.position;
    XrQuaternionf q = location->pose.orientation;
    if (!isfinite(p.x) || !isfinite(p.y) || !isfinite(p.z) ||
        !isfinite(q.x) || !isfinite(q.y) || !isfinite(q.z) || !isfinite(q.w))
        return;
    if (c->fully_tracked == 0) {
        c->first = p;
    } else if (p.x != c->previous.x || p.y != c->previous.y || p.z != c->previous.z) {
        c->changes++;
    }
    c->fully_tracked++;
    c->last_tracked = time;
    c->previous = p;
    c->excursion = fmax(c->excursion, hypot(hypot(p.x - c->first.x, p.y - c->first.y), p.z - c->first.z));
}

int main(int argc, char **argv)
{
    int seconds = argc == 3 ? atoi(argv[1]) : 0;
    if (seconds < 1 || seconds > 60)
        return 2;
    int status = 1;
    const char *extensions[] = {XR_MND_HEADLESS_EXTENSION_NAME, XR_KHR_CONVERT_TIMESPEC_TIME_EXTENSION_NAME};
    XrInstanceCreateInfo create = {
        .type = XR_TYPE_INSTANCE_CREATE_INFO,
        .applicationInfo = {.applicationName = "pimax-track", .apiVersion = XR_MAKE_VERSION(1, 0, 0)},
        .enabledExtensionCount = 2, .enabledExtensionNames = extensions
    };
    REQUIRE(xrCreateInstance(&create, &instance));
    XrInstanceProperties runtime = {.type = XR_TYPE_INSTANCE_PROPERTIES};
    REQUIRE(xrGetInstanceProperties(instance, &runtime));
    fprintf(stderr, "Runtime: %s %u.%u.%u\n", runtime.runtimeName,
            XR_VERSION_MAJOR(runtime.runtimeVersion), XR_VERSION_MINOR(runtime.runtimeVersion),
            XR_VERSION_PATCH(runtime.runtimeVersion));
    XrSystemGetInfo info = {.type = XR_TYPE_SYSTEM_GET_INFO, .formFactor = XR_FORM_FACTOR_HEAD_MOUNTED_DISPLAY};
    XrSystemId system;
    REQUIRE(xrGetSystem(instance, &info, &system));
    XrSystemProperties properties = {.type = XR_TYPE_SYSTEM_PROPERTIES};
    REQUIRE(xrGetSystemProperties(instance, system, &properties));
    fprintf(stderr, "System: %s\n", properties.systemName);
    if (strcmp(properties.systemName, "Monado: Pimax Dream Air") != 0) {
        fprintf(stderr, "The selected runtime must report the full Pimax Dream Air.\n");
        goto cleanup;
    }

    PFN_xrVoidFunction proc = NULL;
    REQUIRE(xrGetInstanceProcAddr(instance, "xrConvertTimespecTimeToTimeKHR", &proc));
    PFN_xrConvertTimespecTimeToTimeKHR convert_time = (PFN_xrConvertTimespecTimeToTimeKHR)proc;
    XrSessionCreateInfo sci = {.type = XR_TYPE_SESSION_CREATE_INFO, .systemId = system};
    XrSession session;
    REQUIRE(xrCreateSession(instance, &sci, &session));
    XrReferenceSpaceCreateInfo rci = {
        .type = XR_TYPE_REFERENCE_SPACE_CREATE_INFO, .referenceSpaceType = XR_REFERENCE_SPACE_TYPE_LOCAL,
        .poseInReferenceSpace.orientation.w = 1.f
    };
    XrSpace local, view;
    REQUIRE(xrCreateReferenceSpace(session, &rci, &local));
    rci.referenceSpaceType = XR_REFERENCE_SPACE_TYPE_VIEW;
    REQUIRE(xrCreateReferenceSpace(session, &rci, &view));

    struct timespec now;
    int64_t start = 0, end = 0, ready_deadline = monotonic(&now) + 10000000000;
    XrSessionState state = XR_SESSION_STATE_UNKNOWN;
    struct counts counts = {0};
    for (;;) {
        XrEventDataBuffer event = {.type = XR_TYPE_EVENT_DATA_BUFFER};
        XrResult result = xrPollEvent(instance, &event);
        if (result == XR_SUCCESS) {
            if (event.type == XR_TYPE_EVENT_DATA_INSTANCE_LOSS_PENDING)
                goto cleanup;
            if (event.type == XR_TYPE_EVENT_DATA_SESSION_STATE_CHANGED) {
                state = ((XrEventDataSessionStateChanged *)&event)->state;
                if (state == XR_SESSION_STATE_READY) {
                    XrSessionBeginInfo begin = {.type = XR_TYPE_SESSION_BEGIN_INFO,
                        .primaryViewConfigurationType = XR_VIEW_CONFIGURATION_TYPE_PRIMARY_STEREO};
                    REQUIRE(xrBeginSession(session, &begin));
                }
                if (state == XR_SESSION_STATE_STOPPING || state == XR_SESSION_STATE_LOSS_PENDING ||
                    state == XR_SESSION_STATE_EXITING) {
                    fprintf(stderr, "Session ended before the observation window completed (state %d).\n", state);
                    goto cleanup;
                }
            }
            continue;
        }
        if (result != XR_EVENT_UNAVAILABLE && !check(result, "xrPollEvent"))
            goto cleanup;
        end = monotonic(&now);
        if (state >= XR_SESSION_STATE_SYNCHRONIZED && state <= XR_SESSION_STATE_FOCUSED) {
            if (start == 0)
                start = end;
            if (end - start >= (int64_t)seconds * 1000000000)
                break;
            XrTime sample_time;
            REQUIRE(convert_time(instance, &now, &sample_time));
            XrSpaceLocation location = {.type = XR_TYPE_SPACE_LOCATION};
            REQUIRE(xrLocateSpace(view, local, sample_time, &location));
            count_location(&counts, &location, end);
        } else if (end > ready_deadline) {
            fprintf(stderr, "Timed out waiting for the headless session (state %d).\n", state);
            goto cleanup;
        }
        nanosleep(&(struct timespec){.tv_nsec = 20000000}, NULL);
    }
    FILE *out = fopen(argv[2], "wx");
    if (out == NULL) {
        perror("creating sample summary");
        goto cleanup;
    }
    fprintf(out, "{\"start_ns\":%" PRId64 ",\"end_ns\":%" PRId64 ",\"last_tracked_ns\":%" PRId64 ",\"pose_polls\":%d,"
           "\"orientation_valid\":%d,\"orientation_tracked\":%d,\"position_valid\":%d,\"position_tracked\":%d,"
           "\"fully_tracked\":%d,\"position_changes\":%d,\"max_displacement_m\":%.8f,"
           "\"position_delta_m\":[%.8f,%.8f,%.8f]}\n",
           start, end, counts.last_tracked, counts.polls, counts.orientation_valid, counts.orientation_tracked,
           counts.position_valid, counts.position_tracked, counts.fully_tracked, counts.changes, counts.excursion,
           counts.previous.x - counts.first.x, counts.previous.y - counts.first.y, counts.previous.z - counts.first.z);
    status = fclose(out) == 0 ? 0 : 1;
cleanup:
    if (instance)
        xrDestroyInstance(instance);
    return status;
}
