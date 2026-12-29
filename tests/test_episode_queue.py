# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from beepcorn.episode_queue import EpisodeQueue


@pytest.mark.parametrize("limit", [1, 2])
@pytest.mark.parametrize("autoplay", [True, False])
@pytest.mark.parametrize("manual", [True, False])
def test_post_play_matrix(limit, autoplay, manual):
    queue = EpisodeQueue(limit).start()
    assert queue.remaining == limit - 1
    with pytest.raises(ValueError):
        queue.start()
    queue = queue.finish("stopped" if manual else "completed")
    if limit == 2 and not manual:
        assert not queue.closed
        queue = queue.start().finish("completed")
    assert queue.closed
    if autoplay:
        with pytest.raises(ValueError):
            queue.start()


@pytest.mark.parametrize("limit", [-1, 0, True, 1.5])
def test_invalid_grant(limit):
    with pytest.raises(ValueError):
        EpisodeQueue(limit).start()


def test_disconnect_cannot_authorise_next():
    with pytest.raises(ValueError):
        EpisodeQueue(2).start().finish("unknown").start()
