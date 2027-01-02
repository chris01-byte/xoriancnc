"""Die Frage an eine Karte, gegen eine Gegenstelle, die antwortet wie im Quelltext des Treibers."""

from __future__ import annotations

import socket
import threading
from collections.abc import Callable, Iterator

import pytest

from core.card_detection import QUESTION, ask_for_name


class _Card:
    """Beantwortet jedes Paket mit dem, was der Test vorgibt."""

    def __init__(self) -> None:
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        self.asked: list[bytes] = []
        self.answers: Callable[[int], bytes | None] = lambda _number: None
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                question, sender = self.socket.recvfrom(64)
            except OSError:
                return
            self.asked.append(question)
            answer = self.answers(len(self.asked))
            if answer is not None:
                self.socket.sendto(answer, sender)


@pytest.fixture
def card() -> Iterator[_Card]:
    card = _Card()
    yield card
    card.socket.close()


def test_asks_like_the_driver_and_reads_the_name(card: _Card) -> None:
    """``CMD_READ_BOARD_INFO_ADDR16_INCR(8)`` an Adresse 0. SAFETY: Bit 15 hieße schreiben."""
    card.answers = lambda _number: b"7I76E-16".ljust(16, b"\0")

    assert ask_for_name("127.0.0.1", card.port, 1.0) == "7I76E-16"

    assert card.asked == [QUESTION]
    assert QUESTION == b"\x88\x5d\x00\x00"
    command = int.from_bytes(QUESTION[:2], "little")
    assert command & 0x8000 == 0
    assert command == 0x4000 | 0x1C00 | 0x0080 | 0x0100 | 8


def test_a_lost_packet_is_asked_for_again(card: _Card) -> None:
    card.answers = lambda number: b"7I95T".ljust(16, b"\0") if number == 2 else None
    assert ask_for_name("127.0.0.1", card.port, 0.1) == "7I95T"
    assert len(card.asked) == 2


@pytest.mark.parametrize("answer", [None, b"", b"7I95", b"\xff" * 16, b"\0" * 16, b"A\n".ljust(16)])
def test_whatever_is_no_name_counts_as_no_card(card: _Card, answer: bytes | None) -> None:
    card.answers = lambda _number: answer
    assert ask_for_name("127.0.0.1", card.port, 0.05) is None


def test_nobody_at_the_address_is_no_card() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    assert ask_for_name("127.0.0.1", port, 0.05) is None
