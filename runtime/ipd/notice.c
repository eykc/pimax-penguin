// Draw the confirmed physical IPD as a short-lived OpenXR overlay.
#define _POSIX_C_SOURCE 200809L
#include "xr-view.h"
#include <cairo.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

enum { WIDTH = 256, HEIGHT = 56, CAPTION_SIZE = 32 };

static bool format_caption(const char *value, char caption[CAPTION_SIZE])
{
    char *end;
    double mm = strtod(value, &end);
    if (end == value || *end || !isfinite(mm) || mm < 57.85 || mm > 72.15)
        return false;
    int tenths = (int)lround(mm * 10);
    if (tenths % 10)
        snprintf(caption, CAPTION_SIZE, "%d.%d mm IPD set", tenths / 10, tenths % 10);
    else
        snprintf(caption, CAPTION_SIZE, "%d mm IPD set", tenths / 10);
    return true;
}

static bool draw_caption(const char *caption, uint8_t rgba[HEIGHT * WIDTH * 4])
{
    cairo_surface_t *image = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, WIDTH, HEIGHT);
    cairo_t *cr = cairo_create(image);
    cairo_select_font_face(cr, "sans-serif", CAIRO_FONT_SLANT_NORMAL, CAIRO_FONT_WEIGHT_NORMAL);
    cairo_set_font_size(cr, 28);
    cairo_text_extents_t ink;
    cairo_text_extents(cr, caption, &ink);
    cairo_move_to(cr, (WIDTH - ink.width) / 2 - ink.x_bearing,
                      (HEIGHT - ink.height) / 2 - ink.y_bearing);
    cairo_text_path(cr, caption);
    cairo_set_source_rgba(cr, 0, 0, 0, 0.7);
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
    cairo_set_line_width(cr, 2.5);
    cairo_stroke_preserve(cr);
    cairo_set_source_rgba(cr, 1, 1, 1, 0.9);
    cairo_fill(cr);
    cairo_surface_flush(image);
    bool ok = cairo_status(cr) == CAIRO_STATUS_SUCCESS &&
              cairo_surface_status(image) == CAIRO_STATUS_SUCCESS;
    if (ok) {
        const uint8_t *data = cairo_image_surface_get_data(image);
        int stride = cairo_image_surface_get_stride(image);
        for (int y = 0; y < HEIGHT; y++) {
            const uint32_t *row = (const uint32_t *)(data + y * stride);
            for (int x = 0; x < WIDTH; x++) {
                uint8_t *pixel = rgba + 4 * (y * WIDTH + x);
                // Cairo supplies premultiplied grayscale in native-endian ARGB32.
                pixel[0] = pixel[1] = pixel[2] = row[x] & 255;
                pixel[3] = row[x] >> 24;
            }
        }
    }
    cairo_destroy(cr);
    cairo_surface_destroy(image);
    return ok;
}

int main(int argc, char **argv)
{
    const char *usage = "Usage: pimax-ipd-notice READBACK_MM";
    if (argc == 2 && !strcmp(argv[1], "--help")) {
        puts(usage);
        return 0;
    }
    char caption[CAPTION_SIZE];
    if (argc != 2 || !format_caption(argv[1], caption)) {
        fprintf(stderr, "%s\n", usage);
        return 2;
    }

    // Bound runtime startup, frame waits and teardown, even if the compositor stalls.
    signal(SIGALRM, SIG_DFL);
    alarm(6);
    uint8_t rgba[HEIGHT * WIDTH * 4];
    if (!draw_caption(caption, rgba)) return 1;
    const char *extensions[] = {XR_EXTX_OVERLAY_EXTENSION_NAME};
    struct xr_view view;
    view_open(&view, "Pimax IPD notice", extensions, 1);
    struct xr_texture texture;
    texture_create(&view, &texture, WIDTH, HEIGHT);
    const float width = 0.26f;
    XrCompositionLayerQuad quad = {
        .type = XR_TYPE_COMPOSITION_LAYER_QUAD,
        .layerFlags = XR_COMPOSITION_LAYER_BLEND_TEXTURE_SOURCE_ALPHA_BIT,
        .space = view.view, .eyeVisibility = XR_EYE_VISIBILITY_BOTH,
        .subImage = {texture.swapchain, {{0, 0}, {WIDTH, HEIGHT}}, 0},
        .pose = {{0, 0, 0, 1}, {0, -0.23f, -1.5f}},
        .size = {width, width * HEIGHT / WIDTH},
    };
    const XrCompositionLayerBaseHeader *layer = (const XrCompositionLayerBaseHeader *)&quad;
    XrFrameState frame;
    XrTime first = 0;
    while (view_frame(&view, &frame)) {
        if (first && frame.predictedDisplayTime - first >= 1500000000) {
            view_submit(&view, &frame, NULL, 0);
            break;
        }
        if (!first && frame.shouldRender) {
            texture_upload(&view, &texture, rgba);
            first = frame.predictedDisplayTime;
        }
        view_submit(&view, &frame, &layer, frame.shouldRender ? 1 : 0);
    }
    texture_close(&view, &texture);
    view_close(&view);
    return first ? 0 : 1;
}
