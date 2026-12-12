// Native wire layout published by Monado's P3C camera driver (passthrough v2).
// One slot holds four 640x480 monochrome images. The writer fills the inactive
// slot and publishes its timestamp, slot number, and sequence in that order.
enum { SENSOR_W = 640, SENSOR_H = 480, SENSOR_BYTES = SENSOR_W * SENSOR_H,
       CAMERA_COUNT = 4, PT_OUT_W = 640, PT_OUT_H = 480, NV = 2 };

struct lens {
    float fx, fy, cx, cy, radial[4], rotation[9], centre[3];
};
struct camera_header {
    uint32_t magic, version, width, height;
    uint64_t seq, heartbeat_ms, capture_ns;
    uint32_t slot, count;
    struct lens lenses[CAMERA_COUNT];
};
_Static_assert(sizeof(struct camera_header) == 368 && offsetof(struct camera_header, heartbeat_ms) == 24,
               "unexpected passthrough wire layout");

struct camera_stream {
    int fd;
    uint64_t heartbeat, seq;
    uint8_t pixels[CAMERA_COUNT * SENSOR_BYTES];
};

// The producer uses Unix time for its heartbeat and monotonic time for frames.
static uint64_t clock_ms(clockid_t clock)
{
    struct timespec now;
    if (clock_gettime(clock, &now)) { perror("clock_gettime"); exit(1); }
    return (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static int runtime_directory(void)
{
    const char *runtime = getenv("XDG_RUNTIME_DIR");
    if (!runtime || runtime[0] != '/') return -1;
    int dir = open(runtime, O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_RDONLY);
    if (dir < 0) return -1;
    struct stat st;
    if (!fstat(dir, &st) && st.st_uid == geteuid() && (st.st_mode & 07777) == 0700) return dir;
    close(dir);
    return -1;
}

static int camera_open(void)
{
    int dir = runtime_directory();
    if (dir < 0) return -1;
    struct stat st;
    int parent = openat(dir, "pimax-p3c", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    close(dir);
    if (parent < 0) return -1;
    int fd = openat(parent, "passthrough.shm", O_RDWR | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
    close(parent);
    if (fd >= 0 && (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_uid != geteuid() ||
                    st.st_size != (off_t)(sizeof(struct camera_header) + 2 * CAMERA_COUNT * SENSOR_BYTES))) {
        close(fd);
        return -1;
    }
    return fd;
}

static bool camera_read(struct camera_stream *stream, struct camera_header *h)
{
    if (stream->fd < 0) stream->fd = camera_open();
    if (stream->fd < 0) return false;
    uint64_t now = clock_ms(CLOCK_REALTIME);
    if (now < stream->heartbeat || now - stream->heartbeat >= 500) {
        if (pwrite(stream->fd, &now, sizeof(now), offsetof(struct camera_header, heartbeat_ms)) != sizeof(now))
            return false;
        stream->heartbeat = now;
    }
    if (pread(stream->fd, h, sizeof(*h), 0) != sizeof(*h) || h->magic != 0x50544d58 ||
        h->version != 2 || h->width != SENSOR_W || h->height != SENSOR_H ||
        h->count == 0 || h->count > CAMERA_COUNT || h->slot > 1 || !h->seq || h->seq == stream->seq)
        return false;
    size_t bytes = h->count * SENSOR_BYTES;
    off_t offset = sizeof(*h) + h->slot * CAMERA_COUNT * SENSOR_BYTES;
    uint64_t seq;
    if (pread(stream->fd, stream->pixels, bytes, offset) != (ssize_t)bytes ||
        pread(stream->fd, &seq, sizeof(seq), offsetof(struct camera_header, seq)) != sizeof(seq) ||
        seq != h->seq) return false;
    stream->seq = seq;
    return true;
}

static void quat_rotate(XrQuaternionf q, const float p[3], float out[3])
{
    float tx = 2 * (q.y*p[2] - q.z*p[1]);
    float ty = 2 * (q.z*p[0] - q.x*p[2]);
    float tz = 2 * (q.x*p[1] - q.y*p[0]);
    out[0] = p[0] + q.w*tx + q.y*tz - q.z*ty;
    out[1] = p[1] + q.w*ty + q.z*tx - q.x*tz;
    out[2] = p[2] + q.w*tz + q.x*ty - q.y*tx;
}

// Map an eye ray into a tracking camera using its Kannala–Brandt calibration.
// Prefer the camera on the same side; overlapping cameras fill its blind spots.
static float lens_sample(const struct lens *lens, const float p[3], float eye_x, int *index)
{
    float v[3], ray[3] = {0};
    for (int a = 0; a < 3; a++) v[a] = p[a] - lens->centre[a];
    for (int row = 0; row < 3; row++)
        for (int col = 0; col < 3; col++) ray[row] += lens->rotation[3*row+col] * v[col];
    if (!(ray[2] > 0)) return -1;
    float r = hypotf(ray[0], ray[1]), angle = atan2f(r, ray[2]), a2 = angle * angle;
    const float *k = lens->radial;
    float distorted = angle * (1 + a2 * (k[0] + a2 * (k[1] + a2 * (k[2] + a2*k[3]))));
    float scale = r > 1e-7f ? distorted / r : 0;
    float x = lens->cx + lens->fx * scale * ray[0], y = lens->cy + lens->fy * scale * ray[1];
    if (!(x >= 0 && x < SENSOR_W - 0.5f && y >= 0 && y < SENSOR_H - 0.5f)) return -1;
    *index = (int)lroundf(y) * SENSOR_W + (int)lroundf(x);
    return (float)M_PI - angle - 2.f * fabsf(eye_x - lens->centre[0]);
}

static void make_lookup(int32_t *lookup, const struct camera_header *h, const XrView *eye)
{
    float left = tanf(eye->fov.angleLeft), right = tanf(eye->fov.angleRight);
    float top = tanf(eye->fov.angleUp), bottom = tanf(eye->fov.angleDown);
    for (int y = 0; y < PT_OUT_H; y++) {
        float py = top + (bottom - top) * (y + .5f) / PT_OUT_H;
        for (int x = 0; x < PT_OUT_W; x++) {
            float px = left + (right - left) * (x + .5f) / PT_OUT_W;
            float point[3];
            quat_rotate(eye->pose.orientation, (float[]){px, py, -1}, point);
            // Approximate parallax at one metre in front of the eye.
            point[0] += eye->pose.position.x;
            point[1] += eye->pose.position.y;
            point[2] += eye->pose.position.z;
            float best = -1;
            int32_t sample = -1;
            for (uint32_t i = 0; i < h->count; i++) {
                int index = -1;
                float score = lens_sample(&h->lenses[i], point, eye->pose.position.x, &index);
                if (score > best) { best = score; sample = (int)i * SENSOR_BYTES + index; }
            }
            lookup[y * PT_OUT_W + x] = sample;
        }
    }
}

static void render_camera(uint8_t *rgba, const int32_t *lookup, const uint8_t *pixels)
{
    for (int i = 0; i < PT_OUT_W * PT_OUT_H; i++) {
        int sample = lookup[i];
        uint8_t gray = sample < 0 ? 0 : pixels[sample];
        rgba[4*i] = rgba[4*i+1] = rgba[4*i+2] = gray;
        rgba[4*i+3] = 255;
    }
}
