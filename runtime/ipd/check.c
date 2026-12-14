// Run the notice against a short series of compositor frames without a headset.
#define main notice_main
#include "notice.c"
#undef main
#include <assert.h>

static int uploads, frames, closed;

void view_open(struct xr_view *v, const char *app, const char *const *ext, uint32_t count)
{
    (void)app;
    assert(count == 1 && !strcmp(ext[0], XR_EXTX_OVERLAY_EXTENSION_NAME));
    *v = (struct xr_view){.view = (XrSpace)1};
}

void texture_create(struct xr_view *v, struct xr_texture *t, uint32_t w, uint32_t h)
{
    (void)v;
    assert(w == WIDTH && h == HEIGHT);
    *t = (struct xr_texture){.swapchain = (XrSwapchain)2};
}

void texture_upload(struct xr_view *v, struct xr_texture *t, const uint8_t *rgba)
{
    (void)v;
    (void)t;
    assert(frames == 2 && ++uploads == 1);
    int visible = 0;
    for (int i = 0; i < WIDTH * HEIGHT; i++, rgba += 4) {
        assert(rgba[0] == rgba[1] && rgba[1] == rgba[2] && rgba[2] <= rgba[3]);
        if (rgba[3]) {
            int x = i % WIDTH, y = i / WIDTH;
            assert(x > 1 && x < WIDTH - 2 && y > 1 && y < HEIGHT - 2);
            visible++;
        }
    }
    assert(visible > 100 && visible < WIDTH * HEIGHT / 2);
}

bool view_frame(struct xr_view *v, XrFrameState *f)
{
    (void)v;
    frames++;
    assert(frames <= 5);
    *f = (XrFrameState){.shouldRender = frames > 1,
                        .predictedDisplayTime = frames * (XrTime)500000000};
    return true;
}

void view_submit(struct xr_view *v, const XrFrameState *f,
                 const XrCompositionLayerBaseHeader *const *layers, uint32_t count)
{
    (void)f;
    if (frames == 1 || frames == 5) {
        assert(count == 0);
        return;
    }
    assert(uploads == 1 && count == 1 && layers[0]->type == XR_TYPE_COMPOSITION_LAYER_QUAD);
    const XrCompositionLayerQuad *quad = (const XrCompositionLayerQuad *)layers[0];
    assert(quad->space == v->view && quad->subImage.swapchain == (XrSwapchain)2);
    assert(quad->eyeVisibility == XR_EYE_VISIBILITY_BOTH && quad->pose.position.y < 0);
    assert(quad->layerFlags == XR_COMPOSITION_LAYER_BLEND_TEXTURE_SOURCE_ALPHA_BIT);
}

void texture_close(struct xr_view *v, struct xr_texture *t) { (void)v; (void)t; closed++; }
void view_close(struct xr_view *v) { (void)v; closed++; }

int main(void)
{
    char caption[CAPTION_SIZE];
    assert(format_caption("57.89", caption) && !strcmp(caption, "57.9 mm IPD set"));
    assert(format_caption("58.0", caption) && !strcmp(caption, "58 mm IPD set"));
    assert(format_caption("64.28", caption) && !strcmp(caption, "64.3 mm IPD set"));
    assert(format_caption("72", caption) && !strcmp(caption, "72 mm IPD set"));
    const char *invalid[] = {"", "64 mm", "nan", "inf", "57.5", "72.5"};
    for (size_t i = 0; i < sizeof(invalid) / sizeof(invalid[0]); i++)
        assert(!format_caption(invalid[i], caption));
    char *args[] = {"pimax-ipd-notice", "64.3", NULL};
    assert(notice_main(2, args) == 0);
    assert(uploads == 1 && frames == 5 && closed == 2);
    return 0;
}
