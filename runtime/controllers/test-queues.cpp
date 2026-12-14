// SPDX-License-Identifier: BSL-1.0
#include "queues.hpp"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <future>
#include <thread>
#include <vector>

using namespace xrt::tracking::constellation;

static void
require(bool ok, const char *detail)
{
	if (!ok) {
		std::fprintf(stderr, "%s\n", detail);
		std::exit(1);
	}
}

struct QueueFixture
{
	os_thread_helper worker{};
	std::optional<int> slot;
	std::promise<void> processing_first;
	std::promise<void> finish_first;
	std::promise<int> processed_next;
};

static void *
consume(void *data)
{
	auto &f = *static_cast<QueueFixture *>(data);
	require(take_latest(f.worker, f.slot) == 1, "first sample lost");
	f.processing_first.set_value();
	f.finish_first.get_future().wait();
	if (auto next = take_latest(f.worker, f.slot)) {
		f.processed_next.set_value(*next);
	}
	require(!take_latest(f.worker, f.slot), "consumed a sample on shutdown");
	return nullptr;
}

static void
check_queue(bool overload)
{
	using namespace std::chrono_literals;
	QueueFixture f;
	require(os_thread_helper_init(&f.worker) == 0, "worker init failed");
	require(os_thread_helper_start(&f.worker, consume, &f) == 0, "worker start failed");
	require(!publish_latest(f.worker, f.slot, 1), "first sample counted as a drop");
	require(f.processing_first.get_future().wait_for(3s) == std::future_status::ready, "first sample was not consumed");
	require(!publish_latest(f.worker, f.slot, 2), "second sample counted as a drop");
	if (overload) {
		require(publish_latest(f.worker, f.slot, 3), "overwritten sample was not counted");
	}
	f.finish_first.set_value();
	auto next = f.processed_next.get_future();
	require(next.wait_for(3s) == std::future_status::ready, "busy worker slept over its pending sample");
	require(next.get() == (overload ? 3 : 2), "worker failed to take the newest pending sample");
	os_thread_helper_stop_and_wait(&f.worker);
	require(!publish_latest(f.worker, f.slot, 4) && !f.slot, "work queued on a stopped worker");
	os_thread_helper_destroy(&f.worker);
}

static void
check_counts(SampleDrops actual, uint64_t fast, uint64_t slow)
{
	require(actual.fast == fast && actual.slow == slow, "unexpected aggregate queue drop counts");
}

static void
check_summary()
{
	CameraDropSummary drops;
	constexpr int64_t second = 1'000'000'000;
	check_counts(drops.flush(), 0, 0);
	check_counts(drops.record(CameraQueue::Fast, 0), 0, 0);
	std::vector<std::thread> cameras;
	for (int i = 0; i < 4; ++i) {
		cameras.emplace_back([&] {
			for (int n = 0; n < 200; ++n) {
				check_counts(drops.record(CameraQueue::Fast, second), 0, 0);
				check_counts(drops.record(CameraQueue::Slow, second), 0, 0);
			}
		});
	}
	for (auto &camera : cameras) {
		camera.join();
	}
	check_counts(drops.record(CameraQueue::Slow, 10 * second - 1), 0, 0);
	check_counts(drops.record(CameraQueue::Slow, 10 * second), 801, 802);
	check_counts(drops.record(CameraQueue::Fast, 10 * second), 0, 0);
	check_counts(drops.record(CameraQueue::Fast, 20 * second), 2, 0);
	check_counts(drops.record(CameraQueue::Slow, 20 * second + 1), 0, 0);
	check_counts(drops.flush(), 0, 1);
	check_counts(drops.flush(), 0, 0);
}

int
main()
{
	check_queue(false);
	check_queue(true);
	check_summary();
	std::puts("Camera queue wakeup, replacement, shutdown and drop summaries passed.");
}
