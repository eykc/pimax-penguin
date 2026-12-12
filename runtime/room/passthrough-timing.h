// Ignore roundoff from expressing both eyes relative to VIEW. These tolerances
// are below one pixel; a real IPD or field-of-view change still rebuilds the LUT.
static int same_calibration(XrPosef a, XrPosef b, XrFovf fa, XrFovf fb) {
  XrQuaternionf p = a.orientation, q = b.orientation;
  float sign = p.x*q.x + p.y*q.y + p.z*q.z + p.w*q.w < 0 ? -1.0f : 1.0f;
  const float tol = .0001f;
  return fabsf(a.position.x - b.position.x) < tol && fabsf(a.position.y - b.position.y) < tol &&
         fabsf(a.position.z - b.position.z) < tol &&
         fabsf(p.x - sign*q.x) < tol && fabsf(p.y - sign*q.y) < tol &&
         fabsf(p.z - sign*q.z) < tol && fabsf(p.w - sign*q.w) < tol &&
         fabsf(fa.angleLeft - fb.angleLeft) < tol && fabsf(fa.angleRight - fb.angleRight) < tol &&
         fabsf(fa.angleUp - fb.angleUp) < tol && fabsf(fa.angleDown - fb.angleDown) < tol;
}

static int locate_exposure(XrInstance instance, PFN_xrConvertTimespecTimeToTimeKHR convert, XrSession session,
                           XrViewLocateInfo locate, uint64_t camera_ns, XrView output[NV]) {
  if (!convert || !camera_ns) return 0;
  struct timespec capture = {.tv_sec = camera_ns / 1000000000, .tv_nsec = camera_ns % 1000000000};
  XrTime time;
  if (XR_FAILED(convert(instance, &capture, &time)) || time <= 0 ||
      time > locate.displayTime || locate.displayTime - time > 500000000) return 0;
  locate.displayTime = time;
  XrViewState state = {XR_TYPE_VIEW_STATE};
  uint32_t views = 0;
  XrView poses[NV] = {{XR_TYPE_VIEW}, {XR_TYPE_VIEW}};
  const XrViewStateFlags valid = XR_VIEW_STATE_POSITION_VALID_BIT | XR_VIEW_STATE_ORIENTATION_VALID_BIT |
                                 XR_VIEW_STATE_ORIENTATION_TRACKED_BIT;
  if (XR_FAILED(xrLocateViews(session, &locate, &state, NV, &views, poses)) || views != NV ||
      (state.viewStateFlags & valid) != valid) return 0;
  memcpy(output, poses, sizeof(poses));
  return 1;
}

struct cadence {
  uint64_t start_ms, first_seq;
  unsigned rendered, fresh, uploads, rebuilds, placed;
};

static void report_cadence(struct cadence *c, uint64_t now_ms, uint64_t seq, int fresh,
                           int upload, int rebuilt, int placed, XrDuration period) {
  if (!c->start_ms || seq < c->first_seq) {
    *c = (struct cadence){.start_ms=now_ms, .first_seq=seq};
    return;
  }
  c->rendered++;
  c->fresh += fresh;
  c->uploads += upload;
  c->rebuilds += rebuilt;
  c->placed += fresh && placed;
  if (now_ms - c->start_ms < 3000) return;
  double hz = 1000.0 / (now_ms - c->start_ms);
  fprintf(stderr, "xrpassthrough: camera %.1f Hz, new images %.1f Hz, OpenXR submit %.1f Hz"
          " (predicted %.1f Hz), uploads %.1f Hz, LUT rebuilds %u, exposure poses %u/%u\n",
          (seq - c->first_seq) * hz, c->fresh * hz, c->rendered * hz,
          period > 0 ? 1e9 / period : 0, c->uploads * hz, c->rebuilds, c->placed, c->fresh);
  *c = (struct cadence){.start_ms=now_ms, .first_seq=seq};
}
