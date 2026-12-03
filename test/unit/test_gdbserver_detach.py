# pyOCD debugger
# Copyright (c) 2026 Solarboaters
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pyocd.core.target import Target
from pyocd.gdbserver.gdbserver import GDBServer


@pytest.fixture
def detached_server():
    # Exercise the production detach handler without opening a probe or socket.
    server = object.__new__(GDBServer)
    server.session = SimpleNamespace(options={}, log_tracebacks=False)
    server.target = Mock()
    server.target.get_state.return_value = Target.State.HALTED
    server.target.resume.side_effect = lambda: setattr(
        server.target.get_state, "return_value", Target.State.RUNNING)
    server.client_sessions_lock = threading.Lock()
    client = SimpleNamespace(is_attached_to_target=True, is_socket_connected=False)
    server.client_sessions = [client]
    server._semihosting_client = client
    server.thread_provider = object()
    server.did_init_thread_providers = True
    server.first_run_after_reset_or_flash = False
    server.is_target_running = False
    server.trace_flush = Mock()
    server.trace_capture = Mock()
    server.persist = False
    server.shutdown_event = threading.Event()
    return server, client


@pytest.mark.parametrize("socket_connected", [False, True])
def test_last_client_detach_preserves_halt_when_resume_disabled(detached_server, socket_connected):
    server, client = detached_server
    server.session.options["resume_on_disconnect"] = False
    client.is_socket_connected = socket_connected

    server.notify_client_detached(client)

    server.target.resume.assert_not_called()
    server.trace_capture.assert_not_called()
    assert not client.is_attached_to_target
    assert server._semihosting_client is None
    assert server.thread_provider is None
    assert not server.did_init_thread_providers
    assert server.first_run_after_reset_or_flash
    assert server.shutdown_event.is_set() == (not socket_connected)
    assert (client in server.client_sessions) == socket_connected


@pytest.mark.parametrize("option", [None, True])
def test_last_client_detach_resumes_by_default_or_when_enabled(detached_server, option):
    server, client = detached_server
    if option is not None:
        server.session.options["resume_on_disconnect"] = option

    server.notify_client_detached(client)

    server.target.resume.assert_called_once_with()
    server.trace_capture.assert_called_once_with()
    assert server.is_target_running
    assert server.shutdown_event.is_set()


@pytest.mark.parametrize("option", [False, True])
def test_detach_leaves_target_alone_while_another_client_is_attached(detached_server, option):
    server, client = detached_server
    server.session.options["resume_on_disconnect"] = option
    other = SimpleNamespace(is_attached_to_target=True, is_socket_connected=True)
    server.client_sessions.append(other)
    provider = server.thread_provider

    server.notify_client_detached(client)

    server.target.resume.assert_not_called()
    assert server.client_sessions == [other]
    assert server.thread_provider is provider
    assert not server.shutdown_event.is_set()


def test_detach_does_not_resume_an_already_running_target(detached_server):
    server, client = detached_server
    server.target.get_state.return_value = Target.State.RUNNING

    server.notify_client_detached(client)

    server.target.resume.assert_not_called()
    server.trace_capture.assert_not_called()
    assert server.is_target_running
