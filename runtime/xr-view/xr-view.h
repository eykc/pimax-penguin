#ifndef PIMAX_XR_VIEW_H
#define PIMAX_XR_VIEW_H

#include <stdbool.h>
#include <time.h>
#include <vulkan/vulkan.h>
#define XR_USE_GRAPHICS_API_VULKAN
#define XR_USE_TIMESPEC
#include <openxr/openxr.h>
#include <openxr/openxr_platform.h>

struct xr_view {
    XrInstance instance;
    XrSystemId system;
    XrSession session;
    XrSpace local, view;
    XrSessionState state;
    bool running;
    VkInstance vk;
    VkPhysicalDevice gpu;
    VkDevice device;
    VkQueue queue;
    VkCommandPool pool;
    VkCommandBuffer commands;
    VkFence uploaded;
    VkFormat format;
};

struct xr_texture {
    XrSwapchain swapchain;
    uint32_t width, height;
    XrSwapchainImageVulkan2KHR *images;
    VkBuffer buffer;
    VkDeviceMemory memory;
    uint8_t *mapped;
};

void view_check(XrResult result, const char *operation);
void view_open(struct xr_view *v, const char *app,
               const char *const *extensions, uint32_t count);
bool view_frame(struct xr_view *v, XrFrameState *frame);
void view_submit(struct xr_view *v, const XrFrameState *frame,
                 const XrCompositionLayerBaseHeader *const *layers, uint32_t count);
void texture_create(struct xr_view *v, struct xr_texture *t, uint32_t width, uint32_t height);
void texture_upload(struct xr_view *v, struct xr_texture *t, const uint8_t *rgba);
void texture_close(struct xr_view *v, struct xr_texture *t);
void view_close(struct xr_view *v);
#endif
