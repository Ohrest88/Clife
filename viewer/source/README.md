# life-multicore

A Game of Life viewer that runs gol_engines' parallel HashLife on all your CPU cores and shows the pattern live in your browser.

## Build and run (Fedora)

    sudo dnf install cargo gcc
    cargo build --release
    ./target/release/life-multicore pattern.mc

For one file that runs on any 64-bit Linux without installing anything (needs `glibc-static` and a C++ compiler to build):

    RUSTFLAGS="-C target-feature=+crt-static" cargo build --release --target x86_64-unknown-linux-gnu

Your browser opens by itself. The program stops a few seconds after you close the page (or press Ctrl+C in the terminal).
If there is a recording that you have not saved, it waits ten minutes, so you can open the address again.

## Options

    --cores N       CPU cores to use (default: all physical cores)
    --memory GB     memory limit (default: half of what is free)
    --port N        fixed port (default: any free one)
    --no-browser    only print the address
    --stay          keep running when the page is closed
    --no-tiles      always use gol_engines, also for circuits (to compare)
    --only-hashlife calculate circuits with HashLife only, without the shortcut for long steps (to compare)

## Circuits made of 150 x 150 tiles

HashLife is fast when it meets the same block of cells again. It normally cuts the field into squares of 8, 16, 32 ...
cells, and 150 x 150 tiles never line up with those, so the same tile looks new nearly everywhere. When a pattern is built
from such tiles (counted from the origin, as c2life does), the viewer switches by itself to src/tiles.rs, which cuts the
field into blocks of 75 x 75 cells and steps of 30 generations. The rules and the results are the same, cell for cell; all other
patterns still run on gol_engines. Measured on 2 cores with 5 GB, a 40 x 30 raycaster, first three pictures:

    gol_engines   97 s, 94 s, 25 s
    tiles.rs      14 s, 2.5 s, 2.3 s

## Long steps: only what changes (src/signals.rs)

In a circuit, most wires do nothing most of the time. What is in a tile depends only on the ships that came in during the
last few ticks, so it only has to be looked at again when a wire that leads into it changes. For steps of 7,680
generations or more the viewer uses that:

1. When a file is opened, it looks for the 15 known tiles (in all four rotations), follows the wires between them, and treats every
   screen pixel as one piece. What it found, filled in again, must give exactly the same cells as the file. If it does not,
   or if anything is unknown, HashLife does all the work as before.
2. During a step it only passes on changes: which wire changed, and when that arrives at the next gate.
3. At the end of the step it fills in all cells. What a tile looks like is worked out with the rules of Life from the ships
   that came in, once for every case, and remembered. Screen pixels are calculated with HashLife, also once for every case.
4. A gate that is an AND of a clock and something that is off cannot do anything, so it does not hear of the clock until the other
   input comes on. In a large circuit most registers rest most of the time; this saves more than nine tenths of the work there.
5. Long loops that store bits (the memories made by version 2 of Clife) are kept as a list of bits, and straight wires as one piece
   each instead of tile by tile.

What each tile does and how long it takes (src/tiles.bin.gz) was measured in Life with random inputs. That is a test, not a
proof. Whole fields were compared with HashLife, cell for cell; `--only-hashlife` turns this off, so you can check it yourself.
Shorter steps still use HashLife.

In this mode - and + go through 1, 15, 30, 60, 120 ... generations.

## Picture every N generations

Type a number such as 491520, or a product such as 9 * 491520, and the viewer only draws when the generation is a
multiple of it. The step size is then chosen for you (large steps that fit the number), and
- and + disappear. Leave the box empty to draw after every step and choose the step yourself, as before.

## Recording

**Record** keeps every picture that is drawn while it is on. Save them as a GIF or MP4 at the chosen speed; no other
program is needed. The first picture sets the size.

## Views

- **Any alive = lit** (default): a dot is lit if any cell under it is alive. The same rule everywhere.
- **Squint: blur the grid away**: every point shows the average of the cells around it, like looking at a screen from
  across the room. Use it when a pattern draws a picture with big pixels. The same blur and the same black level apply to
  the whole field. **Measure grid** finds how far apart things repeat in the part you are looking at and uses that as the
  blur, so gaps and frames average out; you can also type the size. **Black** sets how bright a spot must be to show.
- **By density**: brighter where more of the cells under a dot are alive.
- **Screen: measured greys**: only for .mc files with a comment that says where the pattern's own screen is. The viewer
  counts the live cells inside each big pixel and shows that share as grey, without frames or gaps. It knows nothing else
  about the pattern. The comment is `#C screen X Y DX DY COLUMNS ROWS SIZE FULL`: the first square's top-left cell, the
  distance between squares, their number and size in cells, and how many live cells count as white.
  A 1 at the end means that the screen is made of ordinary tiles, not of glider guns.

## Good to know

- Opens .mc, .mc.gz and .rle. Only standard Life (B3/S23), which is all gol_engines runs.
- The program listens on 127.0.0.1 only, and the address contains a random key.
- Changing the speed throws away HashLife's stored results, so it is slow for a moment again.

## Licence

GPL-3.0. The gol_engines folder is a copy of https://github.com/das67333/gol_engines (commit df4f0ab)
by Suleiman Kazimov. Changes: src/quadtree/view.rs and hashtable/region.rs were added (all nodes in one
memory region), tasks fetch memory ahead (Prepared in parallel_executors/common.rs), the node hash was replaced, small hooks were added in hashlife.rs, mod.rs and
lib.rs, and the command-line tool, benchmarks and tests were left out.
The tiles in src/tiles.bin.gz are the ones the compiler uses; see its licence note.
Recording uses the gif crate (MIT/Apache-2.0) and OpenH264 by Cisco (BSD-2-Clause).
