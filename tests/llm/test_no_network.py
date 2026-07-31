"""Verify the autouse network guard for ``tests/llm`` actually bites.

If this file passes, every other test in this directory is provably offline: the
guard is autouse and function scoped, so it is installed for all of them.
"""

from __future__ import annotations

import asyncio
import socket

import pytest

from tests.llm.conftest import NETWORK_FORBIDDEN_MESSAGE


class TestNetworkGuard:
    """The guard must block every stdlib socket entry point."""

    def test_create_connection_is_blocked(self) -> None:
        """socket.create_connection must raise AssertionError, not connect."""
        with pytest.raises(AssertionError, match=NETWORK_FORBIDDEN_MESSAGE):
            socket.create_connection(("127.0.0.1", 9))

    def test_socket_connect_is_blocked(self) -> None:
        """socket.socket.connect must raise AssertionError."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with pytest.raises(AssertionError, match=NETWORK_FORBIDDEN_MESSAGE):
                sock.connect(("127.0.0.1", 9))
        finally:
            sock.close()

    def test_socket_connect_ex_is_blocked(self) -> None:
        """socket.socket.connect_ex must raise AssertionError."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with pytest.raises(AssertionError, match=NETWORK_FORBIDDEN_MESSAGE):
                sock.connect_ex(("127.0.0.1", 9))
        finally:
            sock.close()


class TestGuardDoesNotBreakLocalWork:
    """The guard must not interfere with in-process asyncio or plain objects."""

    def test_asyncio_run_still_works(self) -> None:
        """A no-op coroutine still runs under the guard."""

        async def _noop() -> str:
            await asyncio.sleep(0)
            return "done"

        assert asyncio.run(_noop()) == "done"

    def test_socket_objects_can_still_be_created(self) -> None:
        """Creating a socket is allowed; only connecting is blocked."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            assert sock.family == socket.AF_INET
        finally:
            sock.close()
