// Exercise the room caption texture, camera timing and floor inputs.
#define main xrpassthrough_main
#define xrLocateSpace fixtureLocateSpace
#define xrSyncActions fixtureSyncActions
#define xrGetActionStateFloat fixtureActionStateFloat
#define xrLocateViews fixtureLocateViews
#include "xrpassthrough.c"
#undef main
#include <assert.h>

static const XrSpaceLocationFlags pos_flags =
    XR_SPACE_LOCATION_POSITION_VALID_BIT | XR_SPACE_LOCATION_POSITION_TRACKED_BIT;
static XrSpaceLocation head_pose, grip_pose;
static XrHandJointLocationEXT palm;
static XrHandTrackerEXT visible_hand;
static XrHandTrackingDataSourceEXT hand_source;
static float trigger;
static const char *sample_path = "floor-contact.json";
static XrTime located_view_time;
static XrViewStateFlags view_flags = XR_VIEW_STATE_ORIENTATION_TRACKED_BIT |
                                     XR_VIEW_STATE_ORIENTATION_VALID_BIT | XR_VIEW_STATE_POSITION_VALID_BIT;

XRAPI_ATTR XrResult XRAPI_CALL fixtureLocateViews(XrSession session, const XrViewLocateInfo *info,
    XrViewState *state, uint32_t capacity, uint32_t *count, XrView *views) {
  (void)session;
  assert(capacity == NV);
  *count = NV;
  state->viewStateFlags = view_flags;
  located_view_time = info->displayTime;
  for (int i = 0; i < NV; i++) {
    views[i].pose.orientation = (XrQuaternionf){0, 0, 0, 1};
    views[i].pose.position.x = i ? .03f : -.03f;
  }
  return XR_SUCCESS;
}

static XrResult XRAPI_CALL fixture_from_clock(XrInstance instance, const struct timespec *ts, XrTime *t) {
  (void)instance;
  *t = (XrTime)ts->tv_sec * 1000000000 + ts->tv_nsec;
  return XR_SUCCESS;
}

static void check_camera_time(void) {
  XrViewLocateInfo info = {XR_TYPE_VIEW_LOCATE_INFO, NULL, XR_VIEW_CONFIGURATION_TYPE_PRIMARY_STEREO,
                           1050000000, XR_NULL_HANDLE};
  XrView views[NV];
  assert(locate_exposure(XR_NULL_HANDLE, fixture_from_clock, XR_NULL_HANDLE, info, 1000000000, views));
  assert(located_view_time == 1000000000 && views[0].pose.position.x < views[1].pose.position.x);
  view_flags &= ~XR_VIEW_STATE_POSITION_VALID_BIT;
  assert(!locate_exposure(XR_NULL_HANDLE, fixture_from_clock, XR_NULL_HANDLE, info, 1000000000, views));
  view_flags |= XR_VIEW_STATE_POSITION_VALID_BIT;
  assert(!locate_exposure(XR_NULL_HANDLE, fixture_from_clock, XR_NULL_HANDLE, info, 1100000000, views));
  assert(!locate_exposure(XR_NULL_HANDLE, fixture_from_clock, XR_NULL_HANDLE, info, 400000000, views));
  XrPosef eye = {{0, 0, 0, 1}, {-.032f, 0, 0}}, jitter = eye;
  XrFovf fov = {-.8f, .8f, .8f, -.8f};
  jitter.orientation.w = -1;
  jitter.position.x += 1e-6f;
  assert(same_calibration(eye, jitter, fov, fov));
  jitter.position.x += .001f;
  assert(!same_calibration(eye, jitter, fov, fov));
}

XRAPI_ATTR XrResult XRAPI_CALL fixtureLocateSpace(XrSpace space, XrSpace base, XrTime time,
                                                  XrSpaceLocation *location) {
  (void)base; (void)time;
  *location = space == (XrSpace)1 ? head_pose : grip_pose;
  return XR_SUCCESS;
}

XRAPI_ATTR XrResult XRAPI_CALL fixtureActionStateFloat(XrSession session,
    const XrActionStateGetInfo *info, XrActionStateFloat *state) {
  (void)session;
  state->isActive = info->subactionPath == (XrPath)1;
  state->currentState = trigger;
  return XR_SUCCESS;
}

XRAPI_ATTR XrResult XRAPI_CALL fixtureSyncActions(XrSession session, const XrActionsSyncInfo *info) {
  (void)session; (void)info;
  return XR_SUCCESS;
}

static XrResult XRAPI_CALL fixture_joints(XrHandTrackerEXT tracker, const XrHandJointsLocateInfoEXT *info,
                                          XrHandJointLocationsEXT *locations) {
  (void)info;
  locations->isActive = tracker == visible_hand;
  XrHandTrackingDataSourceStateEXT *state = locations->next;
  assert(state->type == XR_TYPE_HAND_TRACKING_DATA_SOURCE_STATE_EXT);
  state->isActive = locations->isActive;
  state->dataSource = hand_source;
  locations->jointLocations[XR_HAND_JOINT_PALM_EXT] = palm;
  return XR_SUCCESS;
}

static XrResult XRAPI_CALL fixture_clock(XrInstance instance, XrTime time, struct timespec *ts) {
  (void)instance;
  ts->tv_sec = time / 1000000000;
  ts->tv_nsec = time % 1000000000;
  return XR_SUCCESS;
}

static enum cue_phase frame(struct floor_inputs *f, enum cue_phase mode, int ms) {
  XrVector3f marks[2];
  int seen[2] = {0};
  return floor_frame(f, XR_NULL_HANDLE, XR_NULL_HANDLE, (XrSpace)1, (XrTime)ms * 1000000,
                     mode, .06f, sample_path, marks, seen);
}

static void check_result(const char *source, int ms, float dy) {
  FILE *file = fopen(sample_path, "r");
  assert(file);
  char line[256], expected[256];
  assert(fgets(line, sizeof(line), file));
  fclose(file);
  snprintf(expected, sizeof(expected),
      "{\"source\":\"%s\",\"monotonic_ns\":%d000000,\"floor_minus_head_m\":%.6f}\n",
      source, ms, dy);
  assert(strcmp(line, expected) == 0);
  assert(!unlink(sample_path));
}

static void check_palm(int side) {
  struct floor_inputs f = {.to_clock = fixture_clock, .locate_joints = fixture_joints,
                           .hands = {(XrHandTrackerEXT)1, (XrHandTrackerEXT)2}};
  head_pose.pose.position.y = .75f;
  visible_hand = f.hands[side];
  XrSpaceLocationFlags pose_flags = pos_flags | XR_SPACE_LOCATION_ORIENTATION_TRACKED_BIT |
                                    XR_SPACE_LOCATION_ORIENTATION_VALID_BIT;
  palm = (XrHandJointLocationEXT){.locationFlags = pose_flags, .radius = .016f,
      .pose = {{.17364818f, 0, 0, .98480775f}, {0, .40f, 0}}};  // 20 degrees of pitch.
  hand_source = XR_HAND_TRACKING_DATA_SOURCE_CONTROLLER_EXT;
  assert(frame(&f, TOUCH, 60) == TOUCH);
  hand_source = XR_HAND_TRACKING_DATA_SOURCE_UNOBSTRUCTED_EXT;
  XrVector3f pad;
  int flat;
  assert(palm_contact(&f, side, 1, XR_NULL_HANDLE, &pad, &flat) && flat);
  assert(fabsf(pad.y - (.40f - .016f * cosf(.349066f))) < .00001f);
  assert(fabsf(pad.z + .016f * sinf(.349066f)) < .00001f);
  palm.pose.orientation = (XrQuaternionf){0};
  assert(!palm_contact(&f, side, 1, XR_NULL_HANDLE, &pad, &flat));
  palm.pose.orientation = (XrQuaternionf){0, 0, 0, 1};
  for (int t = 100; t <= 1200; t += 20) assert(frame(&f, TOUCH, t) == REACH);
  palm.pose.position.y = palm.radius;
  palm.pose.orientation = (XrQuaternionf){1, 0, 0, 0};  // Palm up cannot start a hold.
  for (int t = 1220; t < 2100; t += 20) assert(frame(&f, TOUCH, t) == TOUCH);
  palm.pose.orientation = (XrQuaternionf){.70710678f, 0, 0, .70710678f};
  assert(frame(&f, TOUCH, 2100) == TOUCH);  // Edge-on cannot start one either.
  palm.pose.orientation = (XrQuaternionf){0, 0, 0, 1};
  for (int t = 2120; t <= 2520; t += 20) assert(frame(&f, TOUCH, t) == HOLD);
  assert(f.hold_percent == 50);
  palm.locationFlags = pos_flags;  // One missing orientation during the hold.
  assert(frame(&f, TOUCH, 2540) == TOUCH);
  palm.locationFlags = pose_flags;
  for (int t = 2560; t < 2920; t += 20) assert(frame(&f, TOUCH, t) == HOLD);
  assert(frame(&f, TOUCH, 2920) == LIFT);
  assert(access(sample_path, F_OK) != 0);
  // Losing sight during confirmation, or lifting the other hand, cannot save a floor.
  visible_hand = f.hands[1 - side];
  palm.pose.position.y = .30f;
  assert(frame(&f, TOUCH, 2940) == REACH);
  visible_hand = f.hands[side];
  assert(frame(&f, TOUCH, 2960) == REACH);
  palm.pose.position.y = palm.radius;
  for (int t = 2980; t < 3780; t += 20) assert(frame(&f, TOUCH, t) == HOLD);
  assert(frame(&f, TOUCH, 3780) == LIFT);
  palm.pose.position.y += .10f;
  palm.pose.orientation = (XrQuaternionf){.70710678f, 0, 0, .70710678f};
  head_pose.pose.position.y = .60f; // The wearer moved while lifting.
  assert(frame(&f, TOUCH, 3800) == FLOOR_SET);
  check_result(side ? "right-palm" : "left-palm", 3800, -.60f);
}

static void check_floor(void) {
  head_pose.locationFlags = pos_flags;
  check_palm(0);
  check_palm(1);
  struct floor_inputs f = {.to_clock = fixture_clock, .sides = {1, 2}};
  // An inferred controller grip or a released trigger must never establish ground.
  grip_pose.pose.position.y = .10f;
  grip_pose.locationFlags = XR_SPACE_LOCATION_POSITION_VALID_BIT;
  trigger = 1;
  assert(frame(&f, CONTROLLER, 100) == CONTROLLER);
  grip_pose.locationFlags = pos_flags;
  trigger = 0;
  assert(frame(&f, CONTROLLER, 120) == CONTROLLER);
  trigger = 1;
  for (int t = 140; t < 940; t += 20) assert(frame(&f, CONTROLLER, t) == GRIP_HOLD);
  assert(frame(&f, CONTROLLER, 940) == FLOOR_SET);
  check_result("left-controller", 940, -.56f);
}

static void check_captions(void) {
  static uint8_t rgba[CUE_H][CUE_W][4];
  struct cue_status status = {STARTING, -1};
  for (int phase = 0; phase < CUE_COUNT; phase++) {
    FILE *state = fopen("fixture.status", "w");
    assert(state);
    fprintf(state, "%s\n0.25\n", cue_tokens[phase]);
    fclose(state);
    status = read_cue("fixture.status", status);
    assert(status.phase == (enum cue_phase)phase && status.progress == .25f);
    assert(read_cue("missing.status", status).phase == (enum cue_phase)phase);
    struct cue_bar bar = cue_bar(status.phase, status.progress, 0);
    assert(bar.first == 0 && bar.end == BAR_WIDTH / 4);
    draw_cue(rgba[0][0], phase, bar);
    assert(rgba[BAR_TOP][BAR_LEFT][0] == 230);
    assert(rgba[BAR_TOP][BAR_LEFT + BAR_WIDTH / 4][0] == 70);
    assert(rgba[0][0][3] == 0 && rgba[20][20][3] == 255);
    int glyphs = 0;
    for (int y = 0; y < BAR_TOP; y++)
      for (int x = 0; x < CUE_W; x++)
        glyphs += rgba[y][x][0] > 200;
    assert(glyphs > 150);
  }
  assert(cue_bar(RECOGNISING, -1, 0).first != cue_bar(RECOGNISING, -1, 500).first);
  assert(cue_bar(SAVED, -1, 0).first < 0);

  XrCompositionLayerQuad layer = cue_layer((XrSpace)1, (XrSwapchain)2);
  assert(layer.space == (XrSpace)1 && layer.subImage.swapchain == (XrSwapchain)2);
  assert(layer.eyeVisibility == XR_EYE_VISIBILITY_BOTH && layer.pose.position.z < 0);
  assert(layer.subImage.imageRect.extent.width == CUE_W && layer.subImage.imageRect.extent.height == CUE_H);
  assert(fabsf(layer.size.height / layer.size.width - (float)CUE_H / CUE_W) < 1e-6f);
}

static void check_stream(void) {
  char dir[] = "camera-XXXXXX";
  assert(mkdtemp(dir));
  char *absolute = realpath(dir, NULL);
  assert(absolute && !setenv("XDG_RUNTIME_DIR", absolute, 1));
  char *parent, *path;
  assert(asprintf(&parent, "%s/pimax-p3c", absolute) >= 0);
  assert(asprintf(&path, "%s/passthrough.shm", parent) >= 0);
  assert(!mkdir(parent, 0700));
  int fd = open(path, O_RDWR | O_CREAT | O_EXCL, 0600);
  assert(fd >= 0 && camera_open() < 0);
  assert(!ftruncate(fd, sizeof(struct camera_header) + 2 * CAMERA_COUNT * SENSOR_BYTES));
  assert(!chmod(dir, 0755) && camera_open() < 0);
  assert(!chmod(dir, 0700));
  struct camera_header h = {.magic = 0x50544d58, .version = 2, .width = SENSOR_W, .height = SENSOR_H,
                            .count = 2, .slot = 1, .seq = 17};
  uint8_t value = 155;
  off_t offset = sizeof(h) + CAMERA_COUNT * SENSOR_BYTES;
  assert(pwrite(fd, &h, sizeof(h), 0) == sizeof(h));
  assert(pwrite(fd, &value, 1, offset + SENSOR_BYTES + 31) == 1);
  struct camera_stream *stream = calloc(1, sizeof(*stream));
  assert(stream);
  stream->fd = -1;
  assert(camera_read(stream, &h) && stream->seq == 17 && stream->pixels[SENSOR_BYTES+31] == value);
  assert(!camera_read(stream, &h) && h.heartbeat_ms > 0);
  h.seq++;
  h.count = CAMERA_COUNT + 1;
  assert(pwrite(fd, &h, sizeof(h), 0) == sizeof(h));
  assert(!camera_read(stream, &h) && stream->seq == 17);
  close(stream->fd);
  close(fd);
  free(stream);
  assert(!unlink(path) && !rmdir(parent) && !rmdir(dir));
  free(path);
  free(parent);
  free(absolute);
}

static void check_lookup(void) {
  struct camera_header h = {.count = 2};
  for (int side = 0; side < NV; side++) {
    h.lenses[side] = (struct lens){
      .fx = 300, .fy = 300, .cx = 320, .cy = 240,
      .rotation = {1,0,0, 0,-1,0, 0,0,-1}, .centre = {side ? .04f : -.04f, 0, 0}
    };
  }
  int32_t *map = calloc(PT_OUT_W * PT_OUT_H, sizeof(*map));
  assert(map);
  int centre = PT_OUT_W * (PT_OUT_H / 2) + PT_OUT_W / 2;
  for (int side = 0; side < NV; side++) {
    XrView eye = {.pose.orientation.w = 1, .pose.position.x = h.lenses[side].centre[0],
                  .fov = {-.7f, .7f, .6f, -.6f}};
    make_lookup(map, &h, &eye);
    int sample = map[centre];
    assert(sample / SENSOR_BYTES == side);
    assert(abs((sample % SENSOR_BYTES) / SENSOR_W - 240) <= 1);
    assert(abs(sample % SENSOR_W - 320) <= 1);
    assert(map[centre - 25] < sample && map[centre - 25*PT_OUT_W] < sample);
    eye.pose.orientation = (XrQuaternionf){0,1,0,0};
    make_lookup(map, &h, &eye);
    assert(map[centre] == -1);
  }
  free(map);
}

int main(void) {
  check_stream();
  check_lookup();
  check_camera_time();
  check_floor();
  check_captions();
  return 0;
}
