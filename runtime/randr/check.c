// SPDX-License-Identifier: BSL-1.0
// Drive the real compositor target against Xvfb with controlled RandR replies.
#include "main/comp_window.h"
#include <X11/Xlib.h>
#include <xcb/randr.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { DECOY = 10, HEADSET, SAFE_MODE = 21, NATIVE_MODE };
static int probes;
static bool corrupt_edid;
static RROutput selected_output;

xcb_randr_get_screen_resources_cookie_t
xcb_randr_get_screen_resources(xcb_connection_t *c, xcb_window_t window)
{
	return (xcb_randr_get_screen_resources_cookie_t){++probes};
}

xcb_randr_get_screen_resources_reply_t *
xcb_randr_get_screen_resources_reply(xcb_connection_t *c, xcb_randr_get_screen_resources_cookie_t cookie,
                                    xcb_generic_error_t **error)
{
	struct {
		xcb_randr_get_screen_resources_reply_t reply;
		xcb_randr_output_t outputs[2];
		xcb_randr_mode_info_t modes[2];
	} *res = calloc(1, sizeof(*res));
	res->reply.num_outputs = res->reply.num_modes = 2;
	res->outputs[0] = DECOY;
	res->outputs[1] = HEADSET;
	res->modes[0] = (xcb_randr_mode_info_t){
	    .id = SAFE_MODE, .width = 640, .height = 480, .dot_clock = 25175000, .htotal = 800, .vtotal = 525};
	res->modes[1] = (xcb_randr_mode_info_t){
	    .id = NATIVE_MODE, .width = 7104, .height = 3840, .dot_clock = 2527200000U, .htotal = 7200, .vtotal = 3900};
	return &res->reply;
}

xcb_randr_get_output_info_cookie_t
xcb_randr_get_output_info(xcb_connection_t *c, xcb_randr_output_t output, xcb_timestamp_t timestamp)
{
	return (xcb_randr_get_output_info_cookie_t){output};
}

xcb_randr_get_output_info_reply_t *
xcb_randr_get_output_info_reply(xcb_connection_t *c, xcb_randr_get_output_info_cookie_t cookie,
                                xcb_generic_error_t **error)
{
	// The unrelated output always has both modes. The K11 starts with 640x480 on the same connector.
	xcb_randr_get_output_info_reply_t *res = calloc(1, sizeof(*res) + 2 * sizeof(xcb_randr_mode_t) + 8);
	res->connection = XCB_RANDR_CONNECTION_DISCONNECTED;
	res->num_modes = cookie.sequence == DECOY || probes >= 3 ? 2 : 1;
	res->name_len = 4;
	xcb_randr_mode_t *modes = xcb_randr_get_output_info_modes(res);
	modes[0] = SAFE_MODE;
	if (res->num_modes > 1) {
		modes[1] = NATIVE_MODE;
	}
	memcpy(xcb_randr_get_output_info_name(res), cookie.sequence == DECOY ? "DP-0" : "DP-1", 4);
	return res;
}

xcb_randr_get_output_property_cookie_t
xcb_randr_get_output_property(xcb_connection_t *c, xcb_randr_output_t output, xcb_atom_t property, xcb_atom_t type,
                              uint32_t offset, uint32_t length, uint8_t del, uint8_t pending)
{
	return (xcb_randr_get_output_property_cookie_t){2 * output + (type == XCB_ATOM_INTEGER)};
}

xcb_randr_get_output_property_reply_t *
xcb_randr_get_output_property_reply(xcb_connection_t *c, xcb_randr_get_output_property_cookie_t cookie,
                                    xcb_generic_error_t **error)
{
	xcb_randr_get_output_property_reply_t *res = calloc(1, sizeof(*res) + 128);
	res->type = XCB_ATOM_INTEGER;
	uint8_t *data = xcb_randr_get_output_property_data(res);
	if (cookie.sequence % 2 == 0) {
		res->format = 32;
		res->num_items = 1;
		data[0] = 1;
	} else {
		res->format = 8;
		res->num_items = 128;
		const uint8_t edid[] = {0, 255, 255, 255, 255, 255, 255, 0, 0x42, 0xd2, 0x19, 0x10};
		memcpy(data, edid, sizeof(edid));
		if (cookie.sequence / 2 == DECOY) {
			data[10] = 0x20;
		}
		for (int i = 0; i < 127; ++i) {
			data[127] -= data[i];
		}
		data[127] += corrupt_edid;
	}
	return res;
}

static VKAPI_ATTR VkResult VKAPI_CALL
record_output(VkPhysicalDevice device, Display *display, RROutput output, VkDisplayKHR *result)
{
	selected_output = output;
	*result = VK_NULL_HANDLE; // Stop before Vulkan acquisition.
	return VK_SUCCESS;
}

static bool
check_case(const char *name, bool bad_edid, RROutput expected_output)
{
	struct xrt_hmd_parts hmd = {0};
	hmd.screens[0].w_pixels = 7104;
	hmd.screens[0].h_pixels = 3840;
	hmd.screens[0].nominal_frame_interval_ns = 1000000000 / 90;
	struct xrt_device xdev = {.name = XRT_DEVICE_PIMAX, .hmd = &hmd};
	snprintf(xdev.str, sizeof(xdev.str), "%s", name);
	struct comp_compositor compositor = {.xdev = &xdev};
	compositor.base.vk.vkGetRandROutputDisplayEXT = record_output;
	compositor.settings.display = -1;
	struct comp_target *target = comp_window_direct_randr_create(&compositor);
	corrupt_edid = bad_edid;
	selected_output = 0;
	probes = 0;
	bool found = target->init_pre_vulkan(target);
	VkExtent2D extent = ((struct comp_target_swapchain *)target)->override.extent;
	if (found) {
		target->init_post_vulkan(target, extent.width, extent.height);
	}
	target->destroy(target);
	fprintf(stderr, "%s checksum_ok=%d probes=%d output=%lu extent=%ux%u\n",
	        name, !bad_edid, probes, selected_output, extent.width, extent.height);
	if (expected_output == 0) {
		return !found && selected_output == 0 && probes >= 3;
	}
	bool generic = expected_output == DECOY;
	return found && selected_output == expected_output && probes == (generic ? 1 : 3) &&
	       extent.width == (generic ? 640 : 7104) && extent.height == (generic ? 480 : 3840);
}

int
main(void)
{
	Display *display = XOpenDisplay(NULL);
	if (!display) {
		return 1;
	}
	XInternAtom(display, "non-desktop", False);
	XInternAtom(display, "EDID", False);
	bool ok = check_case("Pimax Dream Air SE", false, DECOY) &&
	          check_case("Pimax Dream Air", false, HEADSET) &&
	          check_case("Pimax Dream Air", true, 0);
	XCloseDisplay(display);
	return ok ? 0 : 1;
}
