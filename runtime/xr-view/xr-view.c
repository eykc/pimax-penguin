// Minimal OpenXR client for opaque stereo displays and CPU-generated textures.
#define _POSIX_C_SOURCE 200809L
#include "xr-view.h"
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Presentation errors can occur after the runtime has woken the headset.
// Let the runtime shut down its devices even on a fatal Vulkan or OpenXR error.
static XrInstance live_instance;
static void close_on_exit(void)
{
    XrInstance instance = live_instance;
    live_instance = XR_NULL_HANDLE;
    if (instance != XR_NULL_HANDLE) xrDestroyInstance(instance);
}

static void fail(const char *message)
{
    fprintf(stderr, "OpenXR viewer: %s\n", message);
    close_on_exit();
    exit(EXIT_FAILURE);
}

void view_check(XrResult result, const char *operation)
{
    if (XR_FAILED(result)) {
        fprintf(stderr, "%s failed (OpenXR %d)\n", operation, result);
        close_on_exit();
        exit(EXIT_FAILURE);
    }
}

static void vk_check(VkResult result, const char *operation)
{
    if (result != VK_SUCCESS) {
        fprintf(stderr, "%s failed (Vulkan %d)\n", operation, result);
        close_on_exit();
        exit(EXIT_FAILURE);
    }
}

#define XR_CALL(expr) view_check((expr), #expr)
#define VK_CALL(expr) vk_check((expr), #expr)
#define XR_PROC(instance, name) PFN_##name name; \
    XR_CALL(xrGetInstanceProcAddr(instance, #name, (PFN_xrVoidFunction *)&name))

static void *array(size_t count, size_t size)
{
    void *p = calloc(count, size);
    if (!p) fail("allocation failed");
    return p;
}

static volatile sig_atomic_t stopping;
static void stop(int unused) { (void)unused; stopping = 1; }

static void open_device(struct xr_view *v, XrGraphicsBindingVulkan2KHR *binding)
{
    XR_PROC(v->instance, xrGetVulkanGraphicsRequirements2KHR);
    XR_PROC(v->instance, xrCreateVulkanInstanceKHR);
    XR_PROC(v->instance, xrGetVulkanGraphicsDevice2KHR);
    XR_PROC(v->instance, xrCreateVulkanDeviceKHR);

    XrGraphicsRequirementsVulkan2KHR limits = {XR_TYPE_GRAPHICS_REQUIREMENTS_VULKAN2_KHR};
    XR_CALL(xrGetVulkanGraphicsRequirements2KHR(v->instance, v->system, &limits));
    XrVersion version = limits.minApiVersionSupported;
    VkApplicationInfo app = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .apiVersion = VK_MAKE_API_VERSION(0, XR_VERSION_MAJOR(version), XR_VERSION_MINOR(version), 0),
    };
    VkInstanceCreateInfo create = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app};
    XrVulkanInstanceCreateInfoKHR vk_instance = {
        .type = XR_TYPE_VULKAN_INSTANCE_CREATE_INFO_KHR, .systemId = v->system,
        .pfnGetInstanceProcAddr = vkGetInstanceProcAddr, .vulkanCreateInfo = &create,
    };
    VkResult result;
    XR_CALL(xrCreateVulkanInstanceKHR(v->instance, &vk_instance, &v->vk, &result));
    vk_check(result, "create Vulkan instance");
    XrVulkanGraphicsDeviceGetInfoKHR select = {
        .type = XR_TYPE_VULKAN_GRAPHICS_DEVICE_GET_INFO_KHR, .systemId = v->system,
        .vulkanInstance = v->vk,
    };
    XR_CALL(xrGetVulkanGraphicsDevice2KHR(v->instance, &select, &v->gpu));

    uint32_t count = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(v->gpu, &count, NULL);
    VkQueueFamilyProperties *families = array(count, sizeof(*families));
    vkGetPhysicalDeviceQueueFamilyProperties(v->gpu, &count, families);
    uint32_t family = 0;
    while (family < count && !(families[family].queueFlags & VK_QUEUE_GRAPHICS_BIT)) ++family;
    free(families);
    if (family == count) fail("graphics queue missing");
    float priority = 1.0f;
    VkDeviceQueueCreateInfo queue = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = family,
        .queueCount = 1, .pQueuePriorities = &priority,
    };
    VkDeviceCreateInfo device = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .queueCreateInfoCount = 1, .pQueueCreateInfos = &queue,
    };
    XrVulkanDeviceCreateInfoKHR vk_device = {
        .type = XR_TYPE_VULKAN_DEVICE_CREATE_INFO_KHR, .systemId = v->system, .vulkanPhysicalDevice = v->gpu,
        .pfnGetInstanceProcAddr = vkGetInstanceProcAddr, .vulkanCreateInfo = &device,
    };
    XR_CALL(xrCreateVulkanDeviceKHR(v->instance, &vk_device, &v->device, &result));
    vk_check(result, "create Vulkan device");
    vkGetDeviceQueue(v->device, family, 0, &v->queue);
    *binding = (XrGraphicsBindingVulkan2KHR){
        .type = XR_TYPE_GRAPHICS_BINDING_VULKAN2_KHR, .instance = v->vk, .physicalDevice = v->gpu,
        .device = v->device, .queueFamilyIndex = family,
    };
    VkCommandPoolCreateInfo pool = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .queueFamilyIndex = family, .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
    };
    VK_CALL(vkCreateCommandPool(v->device, &pool, NULL, &v->pool));
    VkCommandBufferAllocateInfo allocate = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool = v->pool,
        .commandBufferCount = 1, .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
    };
    VK_CALL(vkAllocateCommandBuffers(v->device, &allocate, &v->commands));
    VkFenceCreateInfo fence = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    VK_CALL(vkCreateFence(v->device, &fence, NULL, &v->uploaded));
}

static XrSpace reference_space(XrSession session, XrReferenceSpaceType type)
{
    XrReferenceSpaceCreateInfo space = {
        .type = XR_TYPE_REFERENCE_SPACE_CREATE_INFO, .referenceSpaceType = type,
        .poseInReferenceSpace.orientation.w = 1,
    };
    XrSpace result;
    XR_CALL(xrCreateReferenceSpace(session, &space, &result));
    return result;
}

static VkFormat pixel_format(XrSession session)
{
    uint32_t count = 0;
    XR_CALL(xrEnumerateSwapchainFormats(session, 0, &count, NULL));
    int64_t *formats = array(count, sizeof(*formats));
    XR_CALL(xrEnumerateSwapchainFormats(session, count, &count, formats));
    const VkFormat candidates[] = {VK_FORMAT_R8G8B8A8_SRGB, VK_FORMAT_B8G8R8A8_SRGB,
                                   VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_B8G8R8A8_UNORM};
    for (size_t i = 0; i < sizeof(candidates)/sizeof(*candidates); i++) {
        for (uint32_t j = 0; j < count; j++) {
            if (formats[j] == candidates[i]) {
                free(formats);
                return candidates[i];
            }
        }
    }
    fail("no 8-bit RGBA/BGRA swapchain format");
    return VK_FORMAT_UNDEFINED;
}

void view_open(struct xr_view *v, const char *app, const char *const *extensions, uint32_t count)
{
    *v = (struct xr_view){0};
    stopping = 0;
    struct sigaction action = {.sa_handler = stop};
    sigemptyset(&action.sa_mask);
    sigaction(SIGTERM, &action, NULL);
    sigaction(SIGINT, &action, NULL);
    const char **names = array((size_t)count + 1, sizeof(*names));
    names[0] = XR_KHR_VULKAN_ENABLE2_EXTENSION_NAME;
    for (uint32_t i = 0; i < count; ++i) names[i + 1] = extensions[i];
    XrInstanceCreateInfo create = {
        .type = XR_TYPE_INSTANCE_CREATE_INFO,
        .applicationInfo.apiVersion = XR_MAKE_VERSION(1, 0, 0),
        .enabledExtensionCount = count + 1, .enabledExtensionNames = names,
    };
    snprintf(create.applicationInfo.applicationName, XR_MAX_APPLICATION_NAME_SIZE, "%s", app);
    XR_CALL(xrCreateInstance(&create, &v->instance));
    live_instance = v->instance;
    free(names);
    XrSystemGetInfo hmd = {.type = XR_TYPE_SYSTEM_GET_INFO, .formFactor = XR_FORM_FACTOR_HEAD_MOUNTED_DISPLAY};
    XR_CALL(xrGetSystem(v->instance, &hmd, &v->system));
    XrGraphicsBindingVulkan2KHR binding;
    open_device(v, &binding);
    XrSessionCreateInfoOverlayEXTX overlay = {.type = XR_TYPE_SESSION_CREATE_INFO_OVERLAY_EXTX,
                                            .sessionLayersPlacement = 1};
    for (uint32_t i = 0; i < count; i++)
        if (!strcmp(extensions[i], XR_EXTX_OVERLAY_EXTENSION_NAME)) binding.next = &overlay;
    XrSessionCreateInfo session = {.type = XR_TYPE_SESSION_CREATE_INFO, .next = &binding, .systemId = v->system};
    XR_CALL(xrCreateSession(v->instance, &session, &v->session));
    v->local = reference_space(v->session, XR_REFERENCE_SPACE_TYPE_LOCAL);
    v->view = reference_space(v->session, XR_REFERENCE_SPACE_TYPE_VIEW);
    v->format = pixel_format(v->session);
    // Register after loading the runtime and graphics driver: their own exit
    // handlers must still be intact when this client releases the headset.
    if (atexit(close_on_exit)) fail("cannot register runtime cleanup");
}

bool view_frame(struct xr_view *v, XrFrameState *frame)
{
    while (!stopping) {
        XrEventDataBuffer event = {XR_TYPE_EVENT_DATA_BUFFER};
        XrResult result;
        while ((result = xrPollEvent(v->instance, &event)) == XR_SUCCESS) {
            if (event.type == XR_TYPE_EVENT_DATA_INSTANCE_LOSS_PENDING) return false;
            if (event.type == XR_TYPE_EVENT_DATA_SESSION_STATE_CHANGED) {
                v->state = ((XrEventDataSessionStateChanged *)&event)->state;
                if (v->state == XR_SESSION_STATE_READY) {
                    XrSessionBeginInfo begin = {XR_TYPE_SESSION_BEGIN_INFO, NULL, XR_VIEW_CONFIGURATION_TYPE_PRIMARY_STEREO};
                    XR_CALL(xrBeginSession(v->session, &begin));
                    v->running = true;
                } else if (v->state == XR_SESSION_STATE_STOPPING) {
                    XR_CALL(xrEndSession(v->session));
                    v->running = false;
                } else if (v->state == XR_SESSION_STATE_EXITING || v->state == XR_SESSION_STATE_LOSS_PENDING) {
                    return false;
                }
            }
            event = (XrEventDataBuffer){XR_TYPE_EVENT_DATA_BUFFER};
        }
        view_check(result, "xrPollEvent");
        if (!v->running) {
            nanosleep(&(struct timespec){.tv_nsec = 10000000}, NULL);
            continue;
        }
        XrFrameWaitInfo wait = {XR_TYPE_FRAME_WAIT_INFO};
        *frame = (XrFrameState){XR_TYPE_FRAME_STATE};
        XR_CALL(xrWaitFrame(v->session, &wait, frame));
        XrFrameBeginInfo begin = {XR_TYPE_FRAME_BEGIN_INFO};
        XR_CALL(xrBeginFrame(v->session, &begin));
        return true;
    }
    return false;
}

void view_submit(struct xr_view *v, const XrFrameState *frame,
                 const XrCompositionLayerBaseHeader *const *layers, uint32_t count)
{
    XrFrameEndInfo end = {
        .type = XR_TYPE_FRAME_END_INFO, .displayTime = frame->predictedDisplayTime,
        .environmentBlendMode = XR_ENVIRONMENT_BLEND_MODE_OPAQUE,
        .layerCount = frame->shouldRender ? count : 0, .layers = layers,
    };
    XR_CALL(xrEndFrame(v->session, &end));
}

void texture_create(struct xr_view *v, struct xr_texture *t, uint32_t width, uint32_t height)
{
    *t = (struct xr_texture){.width = width, .height = height};
    XrSwapchainCreateInfo swap = {
        .type = XR_TYPE_SWAPCHAIN_CREATE_INFO, .format = v->format, .sampleCount = 1,
        .width = width, .height = height, .faceCount = 1, .arraySize = 1, .mipCount = 1,
        .usageFlags = XR_SWAPCHAIN_USAGE_TRANSFER_DST_BIT | XR_SWAPCHAIN_USAGE_COLOR_ATTACHMENT_BIT,
    };
    XR_CALL(xrCreateSwapchain(v->session, &swap, &t->swapchain));
    uint32_t count;
    XR_CALL(xrEnumerateSwapchainImages(t->swapchain, 0, &count, NULL));
    t->images = array(count, sizeof(*t->images));
    for (uint32_t i = 0; i < count; i++) t->images[i].type = XR_TYPE_SWAPCHAIN_IMAGE_VULKAN2_KHR;
    XR_CALL(xrEnumerateSwapchainImages(t->swapchain, count, &count, (XrSwapchainImageBaseHeader *)t->images));
    VkBufferCreateInfo buffer = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .size = (VkDeviceSize)width * height * 4, .usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
    };
    VK_CALL(vkCreateBuffer(v->device, &buffer, NULL, &t->buffer));
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(v->device, t->buffer, &req);
    VkPhysicalDeviceMemoryProperties memory;
    vkGetPhysicalDeviceMemoryProperties(v->gpu, &memory);
    const VkMemoryPropertyFlags writable = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    uint32_t i = 0;
    while (i < memory.memoryTypeCount &&
           (!(req.memoryTypeBits & (1u << i)) || (memory.memoryTypes[i].propertyFlags & writable) != writable)) ++i;
    if (i == memory.memoryTypeCount) fail("no coherent staging buffer memory");
    VkMemoryAllocateInfo alloc = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                                  .allocationSize = req.size, .memoryTypeIndex = i};
    VK_CALL(vkAllocateMemory(v->device, &alloc, NULL, &t->memory));
    VK_CALL(vkBindBufferMemory(v->device, t->buffer, t->memory, 0));
    void *mapped;
    VK_CALL(vkMapMemory(v->device, t->memory, 0, buffer.size, 0, &mapped));
    t->mapped = mapped;
}

void texture_upload(struct xr_view *v, struct xr_texture *t, const uint8_t *rgba)
{
    size_t bytes = (size_t)t->width * t->height * 4;
    if (v->format == VK_FORMAT_B8G8R8A8_SRGB || v->format == VK_FORMAT_B8G8R8A8_UNORM) {
        for (size_t i = 0; i < bytes; i += 4) {
            t->mapped[i] = rgba[i+2];
            t->mapped[i+1] = rgba[i+1];
            t->mapped[i+2] = rgba[i];
            t->mapped[i+3] = rgba[i+3];
        }
    } else memcpy(t->mapped, rgba, bytes);
    uint32_t index;
    XrSwapchainImageAcquireInfo acquire = {XR_TYPE_SWAPCHAIN_IMAGE_ACQUIRE_INFO};
    XR_CALL(xrAcquireSwapchainImage(t->swapchain, &acquire, &index));
    XrSwapchainImageWaitInfo wait = {XR_TYPE_SWAPCHAIN_IMAGE_WAIT_INFO, NULL, XR_INFINITE_DURATION};
    XR_CALL(xrWaitSwapchainImage(t->swapchain, &wait));

    VkCommandBuffer cmd = v->commands;
    VK_CALL(vkResetCommandBuffer(cmd, 0));
    VkCommandBufferBeginInfo begin = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
                                      .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    VK_CALL(vkBeginCommandBuffer(cmd, &begin));
    VkImageMemoryBarrier barrier = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, .image = t->images[index].image,
        .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED, .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
        .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1},
        .oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, .newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
        .dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT,
    };
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                         0, 0, NULL, 0, NULL, 1, &barrier);
    VkBufferImageCopy copy = {.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
                              .imageExtent = {t->width, t->height, 1}};
    vkCmdCopyBufferToImage(cmd, t->buffer, barrier.image, barrier.newLayout, 1, &copy);
    barrier.oldLayout = barrier.newLayout;
    barrier.newLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
    barrier.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    barrier.dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_READ_BIT | VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
                         0, 0, NULL, 0, NULL, 1, &barrier);
    VK_CALL(vkEndCommandBuffer(cmd));
    VkSubmitInfo submit = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &cmd};
    VK_CALL(vkQueueSubmit(v->queue, 1, &submit, v->uploaded));
    VK_CALL(vkWaitForFences(v->device, 1, &v->uploaded, VK_TRUE, UINT64_MAX));
    VK_CALL(vkResetFences(v->device, 1, &v->uploaded));
    XrSwapchainImageReleaseInfo release = {XR_TYPE_SWAPCHAIN_IMAGE_RELEASE_INFO};
    XR_CALL(xrReleaseSwapchainImage(t->swapchain, &release));
}

void texture_close(struct xr_view *v, struct xr_texture *t)
{
    vkUnmapMemory(v->device, t->memory);
    vkDestroyBuffer(v->device, t->buffer, NULL);
    vkFreeMemory(v->device, t->memory, NULL);
    free(t->images);
    xrDestroySwapchain(t->swapchain);
}

void view_close(struct xr_view *v)
{
    xrDestroySpace(v->view);
    xrDestroySpace(v->local);
    xrDestroySession(v->session);
    vkDestroyFence(v->device, v->uploaded, NULL);
    vkDestroyCommandPool(v->device, v->pool, NULL);
    vkDestroyDevice(v->device, NULL);
    vkDestroyInstance(v->vk, NULL);
    close_on_exit();
}
