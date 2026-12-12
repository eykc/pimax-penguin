# Third-party notices

Penguin's MIT license covers its original code. The following notices
apply to the upstream excerpts in its patches.

| Upstream work | Attribution and license |
| --- | --- |
| Monado compositor, drivers, bindings, and SteamVR support | Collabora, Ltd. (2019–2026), NVIDIA CORPORATION (2025–2026), Simon Zeni (2022), UltraDev (2026), and contributors. The P3C crate inherits BSL-1.0 from the pinned Rust workspace. [License](licenses/BSL-1.0.txt) · [Pinned source](https://gitlab.freedesktop.org/DByte308/monado-p-3-c-extended/-/tree/646158779e4708332a5a206beeabe16f0954c07e) |
| OpenXR stereo sample | Copyright (c) 2017–2025 The Khronos Group Inc. Penguin modifies the sample's rendering and command-line options. [Apache License 2.0](licenses/Apache-2.0.txt) · [Original sample](https://github.com/KhronosGroup/OpenXR-SDK-Source/tree/release-1.1.54/src/tests/hello_xr) |
| P3C room mapper | The omarchyvr authors, DByte308, and contributors. Penguin modifies the tracking data exchange and guided setup. Upstream offers MIT or Apache-2.0. The excerpts here use Apache-2.0. [License](licenses/Apache-2.0.txt) · [Upstream notice](https://github.com/DByte308/p3cExtended/tree/b20c3295b8d7f03504cebcf2771332ec76b2225f/roommap#license) |
| Linux DRM display identification | Luc Verhaegen, Intel Corporation, Red Hat, Inc., and Dennis Munsie. Penguin adds the Dream Air EDID quirk. [Original notice and grant](licenses/drm-edid.txt) |

The Nix build also fetches the protocol crate, optical and controller
data, Basalt, and the Mercury hand-tracking models. The optional
tracking replay fetches a HOT3D fixture. A build pin identifies the
input. Redistribution of a binary cache, model, or dataset requires
checking that input's terms separately.
