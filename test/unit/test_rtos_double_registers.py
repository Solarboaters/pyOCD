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

from unittest.mock import Mock

import pytest

from pyocd.core.target import Target
from pyocd.coresight.core_ids import CoreArchitecture
from pyocd.coresight.cortex_m_core_registers import index_for_reg
from pyocd.debug.context import DebugContext
from pyocd.gdbserver.context_facade import GDBDebugContextFacade
from pyocd.rtos.argon import ArgonThreadContext
from pyocd.rtos.freertos import FreeRTOSThreadContext
from pyocd.rtos.rtx5 import RTXThreadContext
from pyocd.rtos.threadx import ThreadXThreadContext


@pytest.mark.parametrize('context_type,offsets,return_offset', [
    (ArgonThreadContext, ArgonThreadContext.FPU_EXTENDED_REGISTER_OFFSETS, None),
    (FreeRTOSThreadContext, FreeRTOSThreadContext.FPU_EXTENDED_REGISTER_OFFSETS, 32),
    (RTXThreadContext, RTXThreadContext.FPU_REGISTER_OFFSETS, None),
    (ThreadXThreadContext, ThreadXThreadContext.FPU_REGISTER_OFFSETS, 0),
])
@pytest.mark.parametrize('names', [True, False])
def test_doubles_come_from_suspended_thread_stack(mockcore, context_type, offsets, return_offset, names):
    mockcore.supported_security_states = [Target.SecurityState.NONSECURE]
    mockcore.architecture = CoreArchitecture.ARMv7M
    mockcore.architecture_version = (7, 0)
    mockcore.extensions = []
    mockcore.session = Mock(options={})
    sp = 0x20000000
    thread = Mock(is_current=False, has_extended_frame=True)
    thread.get_stack_pointer.return_value = sp
    thread.get_stack_frame.return_value = 0xffffffed
    # Give every saved S register a distinct pattern; live D registers deliberately differ.
    for n in range(32):
        mockcore.write32(sp + offsets[index_for_reg(f's{n}')], 0xa0000000 + n)
    if return_offset is not None:
        mockcore.write32(sp + return_offset, 0xffffffed)
    mockcore.write32(sp + offsets[4], 0x1234)
    context = context_type(DebugContext(mockcore), thread)
    regs = ['d0', 'r4', 'd8', 's17', 'd15', 'd0']
    if not names:
        regs = [index_for_reg(r) for r in regs]
    assert context.read_core_registers_raw(regs) == [
        0xa0000001a0000000, 0x1234, 0xa0000011a0000010, 0xa0000011,
        0xa000001fa000001e, 0xa0000001a0000000,
    ]
    assert GDBDebugContextFacade(context).get_register(48) == b'000000a0010000a0'


@pytest.mark.parametrize('context_type', [ArgonThreadContext, FreeRTOSThreadContext,
                                        RTXThreadContext, ThreadXThreadContext])
def test_live_registers_and_empty_requests(mockcore, context_type):
    mockcore.supported_security_states = [Target.SecurityState.NONSECURE]
    mockcore.architecture = CoreArchitecture.ARMv7M
    mockcore.architecture_version = (7, 0)
    mockcore.extensions = []
    mockcore.session = Mock(options={})
    parent = DebugContext(mockcore)
    thread = Mock(is_current=True)
    context = context_type(parent, thread)
    # MockCore does not alias D and S registers, so provide both representations.
    parent.write_core_register_raw('d0', 0x1234567887654321)
    parent.write_core_register_raw('s0', 0x87654321)
    parent.write_core_register_raw('s1', 0x12345678)
    parent.write_core_register_raw('r4', 0x7654)
    assert context.read_core_registers_raw(['d0', 'r4']) == [0x1234567887654321, 0x7654]
    assert context.read_core_registers_raw([]) == []


@pytest.mark.parametrize('context_type', [ArgonThreadContext, FreeRTOSThreadContext,
                                        RTXThreadContext, ThreadXThreadContext])
def test_interrupted_thread_combines_stacked_and_live_float_registers(mockcore, context_type):
    mockcore.supported_security_states = [Target.SecurityState.NONSECURE]
    mockcore.architecture = CoreArchitecture.ARMv7M
    mockcore.architecture_version = (7, 0)
    mockcore.extensions = []
    mockcore.session = Mock(options={})
    mockcore.is_vector_catch = lambda: True
    parent = DebugContext(mockcore)
    sp = 0x20000200
    parent.write_core_register_raw('ipsr', 3)
    parent.write_core_register_raw('psp', sp)
    parent.write_core_register_raw('lr', 0xffffffed)
    for n in range(16):
        # Hardware saves S0-S15 after the eight core registers in an extended frame.
        mockcore.write32(sp + 32 + 4 * n, 0xa0000000 + n)
        parent.write_core_register_raw(f's{16+n}', 0xb0000000 + n)
    context = context_type(parent, Mock(is_current=True))
    assert context.read_core_registers_raw(['d0', 'd8', 'd15']) == [
        0xa0000001a0000000, 0xb0000001b0000000, 0xb000000fb000000e,
    ]
