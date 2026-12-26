# The board without a ground

*2026-12-26*

A KiCad circuit board is a text file, so an agent can edit one: move a part, add a track, run the checks, try again. `co pcb` was going to be a thin layer over KiCad's own command, which checks a board and exports the files a factory needs.

Most boards have a ground area, copper poured over every free spot. In the file it is stored twice: once as an outline, and once as the finished shape with a gap around everything it must not touch. KiCad's editor works out the second from the first. A text edit does not.

We took [a small USB to serial board](https://github.com/jiegec/HT42B534USB2UART) and removed the finished shapes. The outline was still there. KiCad's export command wrote the Gerber files, said "Plotted", and ended with success. The front copper file was 7 KB. With the ground poured again it was 52 KB. KiCad's check counts 14 missing connections on that first board, but the export never mentions them, and a factory makes what it is sent.

KiCad 10 has an option for this in both places: `--refill-zones` for the check and `--check-zones` for the export. `co pcb` always passes them. KiCad 9 has neither, so `co pcb` refuses KiCad 9 and says why.

The other lesson was length. One of KiCad's demo boards has 242 errors, and 183 of them are the same rule about hole sizes. `check` counts each rule and shows its first five errors, with the part and the place. `--all` prints the rest.

```bash
co pcb check board.kicad_pro
co pcb pack board.kicad_pro --for jlcpcb
```

`co pcb` is experimental. If a factory refuses the zip, write to aaron@openonion.ai with the command and what the site said.
