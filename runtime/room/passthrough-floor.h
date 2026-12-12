// A room setup session measures physical contact in gravity-aligned LOCAL space.
// Report floor minus head at one XR time. The mapper supplies the raw SLAM head
// at that time, so neither the OpenXR local origin nor a previous floor is reused.
#include <inttypes.h>

enum { HOLD_MS = 800, TRACK_GAP_MS = 180 };

struct contact {
  uint64_t last_ms, since_ms;
  float highest_y, sum, level;
  XrVector3f start;
  unsigned count;
  int ready;
};

struct floor_inputs {
  XrInstance instance;
  PFN_xrConvertTimeToTimespecTimeKHR to_clock;
  PFN_xrLocateHandJointsEXT locate_joints;
  PFN_xrDestroyHandTrackerEXT destroy_hand;
  XrHandTrackerEXT hands[2];
  XrActionSet set;
  XrAction trigger;
  XrPath sides[2];
  XrSpace grips[2];
  struct contact contacts[2];
  unsigned hold_percent;
  int written;
};

static int tracked(XrSpaceLocationFlags flags) {
  const XrSpaceLocationFlags required =
      XR_SPACE_LOCATION_POSITION_VALID_BIT | XR_SPACE_LOCATION_POSITION_TRACKED_BIT;
  return (flags & required) == required;
}

static int finite_point(XrVector3f p) {
  return isfinite(p.x) && isfinite(p.y) && isfinite(p.z);
}

static XrPath floor_path(XrInstance instance, const char *name) {
  XrPath path;
  CK(xrStringToPath(instance, name, &path));
  return path;
}

static void init_floor(struct floor_inputs *f, XrInstance instance, XrSystemId system_id, XrSession session,
                       int controller) {
  f->instance = instance;
  CK(xrGetInstanceProcAddr(instance, "xrConvertTimeToTimespecTimeKHR",
                           (PFN_xrVoidFunction *)&f->to_clock));
  if (!controller) {
    XrSystemHandTrackingPropertiesEXT ht = {XR_TYPE_SYSTEM_HAND_TRACKING_PROPERTIES_EXT};
    XrSystemProperties properties = {XR_TYPE_SYSTEM_PROPERTIES, &ht};
    CK(xrGetSystemProperties(instance, system_id, &properties));
    if (!ht.supportsHandTracking) {
      fprintf(stderr, "xrpassthrough: optical hand tracking is unavailable for floor setup\n");
      exit(1);
    }
    PFN_xrCreateHandTrackerEXT xrCreateHandTrackerEXT;
    CK(xrGetInstanceProcAddr(instance, "xrCreateHandTrackerEXT",
                             (PFN_xrVoidFunction *)&xrCreateHandTrackerEXT));
    CK(xrGetInstanceProcAddr(instance, "xrLocateHandJointsEXT",
                             (PFN_xrVoidFunction *)&f->locate_joints));
    CK(xrGetInstanceProcAddr(instance, "xrDestroyHandTrackerEXT",
                             (PFN_xrVoidFunction *)&f->destroy_hand));
    XrHandTrackingDataSourceEXT optical = XR_HAND_TRACKING_DATA_SOURCE_UNOBSTRUCTED_EXT;
    XrHandTrackingDataSourceInfoEXT source = {XR_TYPE_HAND_TRACKING_DATA_SOURCE_INFO_EXT,
                                              NULL, 1, &optical};
    for (int i = 0; i < 2; i++) {
      XrHandTrackerCreateInfoEXT ci = {XR_TYPE_HAND_TRACKER_CREATE_INFO_EXT, &source,
          i ? XR_HAND_RIGHT_EXT : XR_HAND_LEFT_EXT, XR_HAND_JOINT_SET_DEFAULT_EXT};
      CK(xrCreateHandTrackerEXT(session, &ci, &f->hands[i]));
    }
    return;
  }

  f->sides[0] = floor_path(instance, "/user/hand/left");
  f->sides[1] = floor_path(instance, "/user/hand/right");
  XrActionSetCreateInfo si = {XR_TYPE_ACTION_SET_CREATE_INFO, NULL, "floor", "Room floor", 0};
  CK(xrCreateActionSet(instance, &si, &f->set));
  XrAction grip;
  XrActionCreateInfo pose = {XR_TYPE_ACTION_CREATE_INFO, NULL, "grip",
      XR_ACTION_TYPE_POSE_INPUT, 2, f->sides, "Grip"};
  XrActionCreateInfo trigger = {XR_TYPE_ACTION_CREATE_INFO, NULL, "trigger",
      XR_ACTION_TYPE_FLOAT_INPUT, 2, f->sides, "Confirm contact"};
  CK(xrCreateAction(f->set, &pose, &grip));
  CK(xrCreateAction(f->set, &trigger, &f->trigger));
  XrActionSuggestedBinding bindings[] = {
      {grip, floor_path(instance, "/user/hand/left/input/grip/pose")},
      {grip, floor_path(instance, "/user/hand/right/input/grip/pose")},
      {f->trigger, floor_path(instance, "/user/hand/left/input/trigger/value")},
      {f->trigger, floor_path(instance, "/user/hand/right/input/trigger/value")}};
  XrInteractionProfileSuggestedBinding suggested = {XR_TYPE_INTERACTION_PROFILE_SUGGESTED_BINDING,
      NULL, floor_path(instance, "/interaction_profiles/oculus/touch_controller"), 4, bindings};
  CK(xrSuggestInteractionProfileBindings(instance, &suggested));
  XrSessionActionSetsAttachInfo attach = {XR_TYPE_SESSION_ACTION_SETS_ATTACH_INFO, NULL, 1, &f->set};
  CK(xrAttachSessionActionSets(session, &attach));
  for (int i = 0; i < 2; i++) {
    XrActionSpaceCreateInfo ci = {XR_TYPE_ACTION_SPACE_CREATE_INFO, NULL, grip, f->sides[i],
        {{0, 0, 0, 1}, {0, 0, 0}}};
    CK(xrCreateActionSpace(session, &ci, &f->grips[i]));
  }
}

static void close_floor(struct floor_inputs *f) {
  for (int i = 0; i < 2; i++) {
    if (f->hands[i]) f->destroy_hand(f->hands[i]);
    if (f->grips[i]) xrDestroySpace(f->grips[i]);
  }
  if (f->set) xrDestroyActionSet(f->set);
}

// Returns the prompt for this side. A bare hand must descend, settle, then lift.
// A controller uses its trigger as the deliberate confirmation.
static enum cue_phase sample_contact(struct contact *c, uint64_t ms, XrVector3f point,
                                     int controller, int flat, float *result) {
  if (!c->last_ms || ms <= c->last_ms || ms - c->last_ms > TRACK_GAP_MS) {
    *c = (struct contact){.highest_y = point.y};
  }
  c->last_ms = ms;
  c->highest_y = fmaxf(c->highest_y, point.y);
  if (c->ready) {
    if (point.y >= c->level + .08f) {
      *result = c->level;
      return FLOOR_SET;
    }
    if (point.y >= c->level - .025f) return LIFT;
    c->ready = 0; // The wearer moved lower before lifting.
    c->since_ms = 0;
  }
  if (!flat) {
    c->since_ms = 0;
    return TOUCH;
  }
  if (!controller && c->highest_y - point.y < .12f) {
    c->since_ms = 0;
    return REACH;
  }
  if (!c->since_ms || fabsf(point.y - c->start.y) > .015f ||
      hypotf(point.x - c->start.x, point.z - c->start.z) > .035f) {
    c->since_ms = ms;
    c->start = point;
    c->sum = 0;
    c->count = 0;
  }
  c->sum += point.y;
  c->count++;
  if (ms - c->since_ms < HOLD_MS || c->count < 8) return controller ? GRIP_HOLD : HOLD;
  c->level = c->sum / c->count;
  if (controller) {
    *result = c->level;
    return FLOOR_SET;
  }
  c->ready = 1;
  return LIFT;
}

static int palm_contact(struct floor_inputs *f, int side, XrTime time,
                        XrSpace local, XrVector3f *point, int *flat) {
  XrHandJointsLocateInfoEXT li = {XR_TYPE_HAND_JOINTS_LOCATE_INFO_EXT, NULL, local, time};
  XrHandJointLocationEXT joints[XR_HAND_JOINT_COUNT_EXT] = {0};
  XrHandTrackingDataSourceStateEXT source = {XR_TYPE_HAND_TRACKING_DATA_SOURCE_STATE_EXT};
  XrHandJointLocationsEXT locations = {XR_TYPE_HAND_JOINT_LOCATIONS_EXT, &source, XR_FALSE,
                                       XR_HAND_JOINT_COUNT_EXT, joints};
  if (XR_FAILED(f->locate_joints(f->hands[side], &li, &locations)) || !locations.isActive ||
      !source.isActive || source.dataSource != XR_HAND_TRACKING_DATA_SOURCE_UNOBSTRUCTED_EXT) return 0;
  XrHandJointLocationEXT palm = joints[XR_HAND_JOINT_PALM_EXT];
  const XrSpaceLocationFlags orientation =
      XR_SPACE_LOCATION_ORIENTATION_VALID_BIT | XR_SPACE_LOCATION_ORIENTATION_TRACKED_BIT;
  if (!tracked(palm.locationFlags) || (palm.locationFlags & orientation) != orientation ||
      !finite_point(palm.pose.position) || !(palm.radius > 0 && palm.radius < .05f)) return 0;

  // OpenXR palm +Y points out of the back of either hand. Mercury models the
  // joint at the middle metacarpal with a radius of half the palm thickness.
  XrQuaternionf q = palm.pose.orientation;
  if (!(fabsf(q.x * q.x + q.y * q.y + q.z * q.z + q.w * q.w - 1) < .01f)) return 0;
  float back[3];
  quat_rotate(q, (float[]){0, 1, 0}, back);
  *flat = back[1] >= .90f;  // Within 26 degrees of palm-down.
  *point = (XrVector3f){palm.pose.position.x - back[0] * palm.radius,
                        palm.pose.position.y - back[1] * palm.radius,
                        palm.pose.position.z - back[2] * palm.radius};
  return 1;
}

static int controller_contact(struct floor_inputs *f, int side, XrSession session,
                              XrTime time, XrSpace local, float grip_height, XrVector3f *point) {
  XrActionStateGetInfo gi = {XR_TYPE_ACTION_STATE_GET_INFO, NULL, f->trigger, f->sides[side]};
  XrActionStateFloat state = {XR_TYPE_ACTION_STATE_FLOAT};
  XrSpaceLocation loc = {XR_TYPE_SPACE_LOCATION};
  if (XR_FAILED(xrGetActionStateFloat(session, &gi, &state)) ||
      !state.isActive || !(state.currentState >= .65f) ||
      XR_FAILED(xrLocateSpace(f->grips[side], local, time, &loc)) ||
      !tracked(loc.locationFlags) || !finite_point(loc.pose.position)) return 0;
  *point = loc.pose.position;
  point->y -= grip_height;
  return 1;
}

static void write_contact(const char *path, int controller, int side, int64_t ns, float dy) {
  char *tmp;
  if (asprintf(&tmp, "%s.tmp", path) < 0) exit(1);
  FILE *file = fopen(tmp, "w");
  if (!file || fprintf(file,
        "{\"source\":\"%s-%s\",\"monotonic_ns\":%" PRId64 ",\"floor_minus_head_m\":%.6f}\n",
        side ? "right" : "left", controller ? "controller" : "palm", ns, dy) < 0 ||
      fclose(file) != 0 || rename(tmp, path) != 0) {
    perror("xrpassthrough: could not publish floor measurement");
    exit(1);
  }
  free(tmp);
}

static enum cue_phase floor_frame(struct floor_inputs *f, XrSession session, XrSpace local,
                                  XrSpace view, XrTime t, enum cue_phase phase, float grip_height,
                                  const char *path, XrVector3f marks[2], int seen[2]) {
  f->hold_percent = 0;
  if (f->written) return FLOOR_SET;
  int controller = phase == CONTROLLER;
  XrSpaceLocation head = {XR_TYPE_SPACE_LOCATION};
  struct timespec ts;
  if (XR_FAILED(xrLocateSpace(view, local, t, &head)) || !tracked(head.locationFlags) ||
      !finite_point(head.pose.position) || XR_FAILED(f->to_clock(f->instance, t, &ts))) {
    memset(f->contacts, 0, sizeof(f->contacts));
    return phase;
  }
  if (controller) {
    XrActiveActionSet active = {f->set, XR_NULL_PATH};
    XrActionsSyncInfo sync = {XR_TYPE_ACTIONS_SYNC_INFO, NULL, 1, &active};
    if (xrSyncActions(session, &sync) != XR_SUCCESS) {
      memset(f->contacts, 0, sizeof(f->contacts));
      return phase;
    }
  }
  int64_t ns = (int64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
  uint64_t ms = ns / 1000000;
  enum cue_phase hint = phase;
  for (int i = 0; i < 2; i++) {
    struct contact *c = &f->contacts[i];
    int flat = 1;
    seen[i] = controller ? controller_contact(f, i, session, t, local, grip_height, &marks[i])
                         : palm_contact(f, i, t, local, &marks[i], &flat);
    if (!seen[i]) {
      // A missed camera frame during descent or hold can recover at the same
      // point. Once asked to lift, keep sight of the hand until it confirms.
      if (controller || c->ready || ms - c->last_ms > TRACK_GAP_MS) *c = (struct contact){0};
      continue;
    }
    if (marks[i].y > head.pose.position.y - .10f) {
      *c = (struct contact){0};
      continue;
    }
    float floor_y = 0;
    enum cue_phase side_hint = sample_contact(c, ms, marks[i], controller, flat, &floor_y);
    if (side_hint == HOLD || side_hint == GRIP_HOLD) {
      unsigned percent = fminf(100, (ms - c->since_ms) * 100.f / HOLD_MS);
      if (percent > f->hold_percent) f->hold_percent = percent;
    }
    if (side_hint == FLOOR_SET) {
      write_contact(path, controller, i, ns, floor_y - head.pose.position.y);
      f->written = 1;
      return FLOOR_SET;
    }
    // The atlas orders each mode's prompts by progress.
    if (side_hint > hint) hint = side_hint;
  }
  return hint;
}

// An open ring marks the measured contact surface.
static void draw_contact(uint8_t *rgba, XrPosef eye, XrFovf fov, XrVector3f p) {
  XrQuaternionf q = eye.orientation;
  float delta[] = {p.x - eye.position.x, p.y - eye.position.y, p.z - eye.position.z}, ray[3];
  quat_rotate((XrQuaternionf){-q.x, -q.y, -q.z, q.w}, delta, ray);
  if (ray[2] >= -.02f) return;
  float l = tanf(fov.angleLeft), r = tanf(fov.angleRight);
  float u = tanf(fov.angleUp), d = tanf(fov.angleDown);
  if (!(r > l && u > d)) return;
  int cx = lroundf(PT_OUT_W * (-ray[0] / ray[2] - l) / (r - l));
  int cy = lroundf(PT_OUT_H * (u + ray[1] / ray[2]) / (u - d));
  for (int dy = -7; dy <= 7; dy++) {
    for (int dx = -7; dx <= 7; dx++) {
      int x = cx + dx, y = cy + dy, rr = dx * dx + dy * dy;
      if (x < 0 || x >= PT_OUT_W || y < 0 || y >= PT_OUT_H || rr < 16 || rr > 49) continue;
      uint8_t *pixel = rgba + 4 * (y * PT_OUT_W + x);
      pixel[0] = pixel[1] = pixel[2] = rr >= 25 && rr <= 36 ? 255 : 20;
      pixel[3] = 255;
    }
  }
}
