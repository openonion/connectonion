# Verified, and dead

*2026-12-26*

An agent can write a program for a circuit board. Putting it on the board means knowing a port, a tool and an address. `co esp32 flash firmware.bin` was meant to need only the port.

So where on the chip does the file go? We guessed address 0 and tried it on Espressif's simulator of the ESP32, with their own example program, `hello_world`. The maker's tool, `esptool`, wrote 160,016 bytes and answered:

```
Hash of data verified.
```

The simulated chip started, printed one line, and went no further:

```
invalid header: 0x62616c69
```

Those four bytes are the letters `ilab`. The chip looks for its bootloader at `0x1000`, and what lay there now was the middle of the word "available", from a message inside the program. The hash only says that the bytes arrived.

The same example also comes as one file with bootloader, partition table and app together. That one does belong at 0, and the app alone belongs at `0x10000`. Both kinds are called `something.bin`. They differ inside, so `co esp32 flash` reads the file and picks the address.

Then we changed one byte in the header, so that the app claimed to be for an ESP32-C3, a different processor. `esptool` wrote it to the ESP32 and verified that too. It has a check for this, which it runs when you name the chip. `co` now takes the chip from the file and names it, and the answer became:

```
This chip is ESP32, not ESP32-C3.
```

`co arduino` builds a sketch, flashes it, and reads the board for a fixed number of seconds, so an agent never waits on a silent port.

Both commands are experimental. If a board stays dark after a flash, write to aaron@openonion.ai with the preview it printed.
