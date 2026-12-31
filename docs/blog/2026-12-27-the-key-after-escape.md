# The key after Escape

*2026-12-27*

Press Escape in the TUI and nothing happens. Type an `x` and Escape finally works. Where did the `x` go?

The terminal sends one byte, `ESC`, for Escape. For the up arrow it can send `ESC[A`. After the first byte the reader still has to find out which key you pressed. It used to wait as long as it took for another byte. When the `x` came along, the reader ruled out an arrow, returned `esc` and threw the `x` away.

On Unix we now give each next byte up to 50 milliseconds. Python can pick up all three bytes of the arrow in one read, leaving the terminal empty. So we look in Python’s buffer first and only then ask `select` to wait. If the sequence stops halfway through, we put everything after `ESC` back in order for the next reads. A complete sequence we have no name for is different. Delete sends `ESC[3~`, and putting that back would type a `3`, which picks the third option in a menu. We drop those bytes and return `esc`.

There was a second place to lose a key. We call `tty.setraw` to read without waiting for Enter. Its default, `TCSAFLUSH`, discards input still waiting at the terminal. We queued an `x` in a Linux pseudoterminal and switched to raw mode. The `x` disappeared. With `TCSANOW` it stayed.

In the same kind of terminal, the old reader was still waiting a second after Escape. We sent `x`, then `y`, and got `esc`, then `y`. In one run with the new reader, `esc` came back in 51 milliseconds. The next key we sent was `x` and the next key we got was `x`.
