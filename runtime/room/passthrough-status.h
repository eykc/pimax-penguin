// The status file carries a phase token and optionally a measured fraction on line two.
#include "cue-atlas.h"

struct cue_status {
  enum cue_phase phase;
  float progress; // Negative when the operation has no measured progress.
};

static struct cue_status read_cue(const char *path, struct cue_status previous) {
  FILE *file = fopen(path, "r");
  if (!file) return previous;
  char token[32];
  if (fgets(token, sizeof(token), file)) {
    token[strcspn(token, "\r\n")] = '\0';
    for (int i = 0; i < CUE_COUNT; i++) {
      if (strcmp(token, cue_tokens[i]) != 0) continue;
      float value = -1;
      if (fscanf(file, "%f", &value) != 1 || !isfinite(value) || value < 0 || value > 1)
        value = -1;
      previous = (struct cue_status){(enum cue_phase)i, value};
      break;
    }
  }
  fclose(file);
  return previous;
}

enum { BAR_WIDTH = 200, BAR_LEFT = (CUE_W - BAR_WIDTH) / 2, BAR_TOP = CUE_H - 14 };
struct cue_bar { int first, end; }; // Pixel interval within the progress track.

static struct cue_bar cue_bar(enum cue_phase phase, float progress, uint64_t ms) {
  if (progress >= 0)
    return (struct cue_bar){0, lroundf(progress * BAR_WIDTH)};
  if (phase == RECOGNISING || phase == SAVING || phase == MAPPING || phase == ALIGNING || phase == MOVE) {
    // A travelling segment indicates activity while waiting for a measurement.
    const int span = BAR_WIDTH - 40;
    int step = (int)((ms % 2000) * 2 * span / 2000);
    int first = step < span ? step : 2 * span - step;
    return (struct cue_bar){first, first + 40};
  }
  return (struct cue_bar){-1, -1};
}

static void draw_cue(uint8_t *rgba, enum cue_phase phase, struct cue_bar bar) {
  for (int y = 0; y < CUE_H; y++) {
    for (int x = 0; x < CUE_W; x++) {
      int p = y * CUE_W + x;
      uint8_t g = cues[phase][p];
      int offset = x - BAR_LEFT;
      if (bar.first >= 0 && y >= BAR_TOP && y < BAR_TOP + 4 && offset >= 0 && offset < BAR_WIDTH)
        g = offset >= bar.first && offset < bar.end ? 230 : 70;
      rgba[4*p] = rgba[4*p + 1] = rgba[4*p + 2] = g;
      rgba[4*p + 3] = g ? 255 : 0;
    }
  }
}

static XrCompositionLayerQuad cue_layer(XrSpace view, XrSwapchain swapchain) {
  const float width = 1.12f;
  return (XrCompositionLayerQuad){
    .type = XR_TYPE_COMPOSITION_LAYER_QUAD,
    .layerFlags = XR_COMPOSITION_LAYER_BLEND_TEXTURE_SOURCE_ALPHA_BIT,
    .space = view,
    .eyeVisibility = XR_EYE_VISIBILITY_BOTH,
    .subImage = {swapchain, {{0, 0}, {CUE_W, CUE_H}}, 0},
    .pose = {{0, 0, 0, 1}, {0, -0.40f, -1.60f}},
    .size = {width, width * CUE_H / CUE_W},
  };
}
