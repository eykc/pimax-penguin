// SPDX-License-Identifier: BSL-1.0
#pragma once

#include "os/os_threading.h"

#include <cstdint>
#include <mutex>
#include <optional>
#include <utility>

namespace xrt::tracking::constellation {

// Each camera owns one pending sample per worker. Report a drop only when a
// newer observation actually replaced pending work on a running worker.
template <class Sample>
bool
publish_latest(os_thread_helper &worker, std::optional<Sample> &pending, const Sample &sample)
{
	os_thread_helper_lock(&worker);
	bool replaced = false;
	if (os_thread_helper_is_running_locked(&worker)) {
		replaced = pending.has_value();
		pending = sample;
		os_thread_helper_signal_locked(&worker);
	}
	os_thread_helper_unlock(&worker);
	return replaced;
}

template <class Sample>
std::optional<Sample>
take_latest(os_thread_helper &worker, std::optional<Sample> &pending)
{
	std::optional<Sample> next;
	os_thread_helper_lock(&worker);
	while (os_thread_helper_is_running_locked(&worker) && !pending) {
		os_thread_helper_wait_locked(&worker);
	}
	if (os_thread_helper_is_running_locked(&worker)) {
		next = std::exchange(pending, std::nullopt);
	}
	os_thread_helper_unlock(&worker);
	return next;
}

enum class CameraQueue { Fast, Slow };

struct SampleDrops
{
	uint64_t fast = 0;
	uint64_t slow = 0;
};

// One set of counts for all cameras in a tracker. Return the snapshot so the
// caller can print it after releasing both the queue lock and this mutex.
class CameraDropSummary
{
public:
	SampleDrops
	record(CameraQueue queue, int64_t now_ns)
	{
		constexpr int64_t interval_ns = 10'000'000'000;
		std::lock_guard lock(mutex);
		if (queue == CameraQueue::Fast) {
			++pending.fast;
		} else {
			++pending.slow;
		}
		if (next_report_ns == 0) {
			next_report_ns = now_ns + interval_ns;
		}
		if (now_ns < next_report_ns) {
			return {};
		}
		next_report_ns = now_ns + interval_ns;
		return std::exchange(pending, SampleDrops{});
	}

	SampleDrops
	flush()
	{
		std::lock_guard lock(mutex);
		return std::exchange(pending, SampleDrops{});
	}

private:
	std::mutex mutex;
	SampleDrops pending;
	int64_t next_report_ns = 0;
};

} // namespace xrt::tracking::constellation
