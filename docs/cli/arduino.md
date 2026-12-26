# co arduino and co esp32

Build a program for a circuit board, put it on the board, and read what the board prints.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co arduino boards                                          # what is plugged in, and on which port
co arduino build ./blink --board arduino:avr:uno           # its size, or the compiler's errors with their lines
co arduino flash ./blink --port /dev/ttyACM0               # builds it and prints a preview
co arduino flash ./blink --port /dev/ttyACM0 --yes         # replaces the program on the board
co arduino read --port /dev/ttyACM0 --seconds 10           # what the board prints; always stops
co esp32 info --port /dev/ttyUSB0                          # chip, MAC address, flash size
co esp32 flash firmware.bin --port /dev/ttyUSB0 --yes      # a finished file, such as one from ESP-IDF or a release page
```

## Setup

`co arduino` runs Arduino's own command line, and each kind of board needs its package once:

```bash
brew install arduino-cli                 # or https://docs.arduino.cc/arduino-cli/installation
arduino-cli core install arduino:avr     # Uno, Nano, Mega
arduino-cli core install esp32:esp32 --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
```

`co esp32` runs Espressif's `esptool`, version 5 or later: `pip install esptool`. Neither needs an account.

## Which board is it?

Arduino's own boards say what they are. Many others, most ESP32 boards included, only show a general USB-to-serial chip. `co arduino boards` then shows their port with `"board": null`, and `build` and `flash` need `--board`. Find the full name with `arduino-cli board listall nano`. The same goes for a port that fits several boards; `name` then holds the candidates.

## What flash does

It replaces the program on the board, and the new one starts at once. If a motor or a heater is wired to the board, the program can switch it on. `co` keeps no copy of the old program. The preview says this and names the board and the port. If you name another board than the one the port reports, it shows both. It is for the agent to judge: go on with `--yes`, or ask its user first.

`co arduino flash` builds the sketch first, so a sketch that does not compile never reaches the board.

`co esp32 flash` reads two things from the file before it writes:

- **Where it goes.** A whole image (bootloader, partition table and app in one file) goes to address `0x0`. An app alone goes to `0x10000`, where ESP-IDF and Arduino put it by default. For anything else, or a board with its own layout, give `--at`.
- **Which chip it is for.** `esptool` then refuses to write it to another chip.

## What read does

It prints the text from the board for `--seconds` (10 by default, 600 at most) and stops. Opening the port restarts the program on most boards, so the text begins at the start of the program. `--baud` must be the number in the sketch's `Serial.begin()`. ESP32 boards often use 115200. `read` works for ESP32 boards too, and it needs `arduino-cli`.

## When something fails

- **A port that is not there:** the answer lists the ports that are.
- **esptool cannot connect:** hold the board's BOOT button while the command starts.
- **Linux, permission denied:** add yourself to the `dialout` group and sign in again.

Not included: installing board packages, libraries, sending text to the board, and flashing over Wi-Fi.

Sources: [arduino-cli](https://docs.arduino.cc/arduino-cli/integration-options), [esptool](https://docs.espressif.com/projects/esptool/en/latest/esp32/esptool/basic-commands.html), [ESP-IDF image format](https://docs.espressif.com/projects/esptool/en/latest/esp32/advanced-topics/firmware-image-format.html). Issue #4247.
