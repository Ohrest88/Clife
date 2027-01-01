# Doom level 1 in the Game of Life

![Doom in Life](../docs/doom-in-life-annotated-10fps.gif)

This is id Software's own C code of Doom, the game part and the drawing part, turned into one circuit in Conway's Game of Life by
[`compiler-v2`](../compiler-v2). There is no processor in it. No instructions are fetched and no program sits in memory: the circuit *is* the program.

It plays by itself. The key presses are stored in the memory. The circuit takes the next ones, works out the game (walking, monsters,
shots, doors, lifts, items), draws the view, and starts again, for ever.

|  |  |
|---|---|
| level | the first one of [Freedoom](https://freedoom.github.io/), a free game made for Doom's engine |
| screen | 80 x 50 dots, 4 steps of brightness. The steps are areas with more or fewer beams of ships in them, so they show in every Life program |
| circuit | 55,711 gates, 10,757 registers of one bit, 7,393 steps |
| memory | 4 MB, in 32 loops of 1,048,576 bits each. The whole level is in there |
| size | about 1.7 x 1.5 million cells for the circuit, and as much again for the screen. At the start, a queue of ships 32 million cells long waits on the left; it fills the memory |
| one clock | 15,728,640 generations |
| one picture | 4 game steps and one drawing, always in 4,194,304 clocks = 65,970,697,666,560 generations |

The GIF shows an earlier pattern of the same game, with 53,067 gates. It was built with the predecessor of `compiler-v2`, which could only do Doom.
The C code of the game and the pictures are the same.

## Run it

You need the Linux viewer from this repo in its newest version, and a computer with 8 GB of memory. From the root of the repo:

    viewer/life-multicore --memory 5 patterns/doom-level1.mc.gz

Type `4194304 * 15728640` in the box "Picture every ... generations", press Enter, and choose "Cells: by density". Every picture that you see then is a
finished one: the circuit waits after drawing until a counter comes round, so all pictures take the same number of generations.
One picture takes about 7 minutes on two cores. The viewer needs about 2.5 GB.

## Build it yourself

You need what [`compiler-v2`](../compiler-v2) needs, and `freedoom1.wad`, version 0.13.0, from [Freedoom](https://github.com/freedoom/freedoom/releases).

    mkdir work
    cp path/to/freedoom1.wad work/
    bash build.sh

It takes about 2 hours on two cores of a small cloud computer, needs 8 GB of memory and 5 GB on the disk, and prints the number for "Picture every" at the end.
Most of the time goes into finding places for the gates. `bash build.sh --check-only` stops after the test in the simulator.

What it does:

1. **Doom starts on the PC** (`pc.c`). It loads level 1, puts everything that the circuit will need into the first 4 MB of the memory, and writes
   them to a file. Then it plays on for a few pictures and writes them down too.
2. **The compiler turns the C code into gates** (`game.c` has the endless loop), with the 4 MB as the memory at the start.
3. **The gates are simulated,** and every dot of their pictures is compared with the ones from the PC.
4. **Places and wires,** and the `.mc` file.

## The files

| | |
|---|---|
| `changes.diff` | every change to id's files, old and new lines |
| `linuxdoom-1.10/` | id's files with these changes |
| `game.c`, `game.h` | the endless loop: key presses, 4 game steps, one picture |
| `calls.c` | the functions that Doom calls through pointers in level 1 |
| `cells.c`, `cells.h` | a fixed pool for monsters, shots and moving walls |
| `shades.h` | which of the 4 steps of brightness each of Freedoom's 256 colours gets |
| `moves.bin` | the stored key presses: 2,048 game steps, almost a minute |
| `pc.c`, `build-pc.sh` | the part that runs on the PC |

## Is it really Doom?

- The C code is [id's release from 1997](https://github.com/id-Software/DOOM), of which about 150 lines were changed. Most of the changes have to do with
  memory: monsters and shots come from a fixed pool instead of Doom's own memory manager, and the tables fit a view of 80 dots.
- What is not in the circuit: sound, menus, the status bar, saving, and everything that level 1 never uses (other monsters and weapons, for example).
  Reading the level from the file happens before, on the PC.
- The same C code runs on a PC as the reference. In the simulator for gates, the first 8 pictures and 6 later ones, with fights and doors, are exactly the
  same as on the PC. In Life itself the first 3 pictures were compared, dot by dot: no difference. This is testing, not a proof.

## Licences

- The Doom code and what was added to it here are under the GNU General Public License, version 2 (`LICENSE.TXT`). The pattern is made from that code, so it
  is under the same licence. Everything it is made from is in this folder and in `../compiler-v2`.
- The level, the graphics and the monsters are from Freedoom, which has its own licence (`FREEDOOM-COPYING.txt`; the authors are in `FREEDOOM-CREDITS.txt`).
- The gates have the credits named in the main README of this repo.
- DOOM is a trademark of id Software. This project has nothing to do with id Software, and neither has Freedoom.
