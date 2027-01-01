# compiler-v2: C programs around a big memory

This is a second, separate compiler. It uses nothing from `../compiler`. There is still no computer in it: the program becomes the circuit.
The difference is that variables and arrays live in one big memory, so most of ordinary C works.

![a maze that digs and solves itself, in Life](../docs/maze.gif)

*`examples/maze.c`: dug with a function that calls itself, solved with a list made by `malloc`. Seen with "Cells: by density".*

## Setup (Ubuntu 24.04, or Windows with WSL)

It needs LLVM 18; it was only tested with that version.

```bash
cd compiler-v2
sudo apt install clang llvm g++-multilib python3-pip python3-venv git
python3 -m venv venv && . venv/bin/activate
pip install yowasp-yosys numpy
git clone https://github.com/CakeML/game-of-life
python3 clife.py examples/maze.c --screen 31x23 -o maze.mc
```

The C++ parts are compiled on the first run, which also tests all gates, so it takes a few minutes longer. Golly is not needed.
At the end it prints the number for **Picture every**. Use the viewer from this repo; an older one can be much slower with these patterns.

## Which compiler should I use?

- **`compiler`** for small, fast programs. Everything is in registers, a clock does a lot of work at once, and a column is drawn in one go.
- **`compiler-v2`** for `malloc`, recursion, `float`, big arrays, or a lot of code. A step takes 8 clocks and calculates 4 bits per clock,
  and every dot is drawn by itself.

The same five programs, unchanged, with both. Measured on 2 cores with the same viewer:

| | gates | registers | clocks per picture | time per picture |
|---|---|---|---|---|
| Tetris, `compiler` | 1,423 | 155 | 40 | 2.9 ms |
| Tetris, `compiler-v2` | 1,950 | 984 | 12,968 | 0.23 s |
| raycaster, `compiler` | 2,294 | 176 | 512 | 46 ms |
| raycaster, `compiler-v2` | 2,261 | 982 | 107,064 | 2.5 s |
| cube, `compiler` | 3,297 | 316 | 297 | 34 ms |
| cube, `compiler-v2` | 2,429 | 1,239 | 79,936 | 2.4 s |
| fire, `compiler` | 1,643 | 248 | 520 | 40 ms |
| fire, `compiler-v2` | 2,367 | 1,284 | 227,272 | 7.5 s |
| hills, `compiler` | 1,964 | 247 | 968 | 61 ms |
| hills, `compiler-v2` | 1,604 | 950 | 385,576 | 6.9 s |

So for such small programs version 2 is 50 to 180 times slower. They were written for the first compiler, with as few bits as possible.
It is different when a program has to remember a lot: there, a changeable array of 64 bytes already takes 5,610 gates in `compiler`.

Programs that only version 2 can build:

| | uses | gates | memory | clocks per picture | time per picture |
|---|---|---|---|---|---|
| `maze.c`, 31x23 | malloc, free, recursion | 3,827 | 16 KB | 42,112 | 0.8 s |
| `ball.c`, 24x18 | float, square roots, sine | 4,835 | 4 KB | 2,301,464 | 165 s |

## Which C?

Works: whole numbers up to 64 bits, `float` and `double` (rounded as on a PC, but very slow), arrays, structs, pointers to anything, pointers to
functions, recursion, `malloc`, `calloc`, `realloc`, `free`, and small functions like `memcpy`, `strcmp`, `rand`, `sqrt`, `sin`, `cos`, `floor`.

Not there: `long double`, `fmod`, `printf` (it does nothing), files, a keyboard. `sin` and `cos` differ from the PC's in the last digits.

A program can have several C files: `clife.py main.c other.c ...`.

For numbers with 16 bits after the point there are `fixmul(a, b)` and `fixdiv(a, b)`, much faster than `float`.

For the screen (`lib/clife.h`, included by itself):

```c
void pixel(unsigned x, unsigned y, unsigned shade);    /* one dot, 0 black to 3 white; up to 124 x 63 dots */
void frame(void);                                       /* the picture is finished; waits, so that all pictures take the same time */
void screen2(unsigned x, unsigned lo, unsigned hi);     /* a whole column, as in ../compiler */
```

## Options

| | |
|---|---|
| `--memory 64K` | size of the memory, 4K to 4M, a power of two. Without it: as small as possible, and larger if `malloc` runs out in the test |
| `--stack 8K` | room for functions that call themselves. Without it: 2K, and larger if the test needs it |
| `--steps N` | steps (of 8 clocks) per picture. Without it: 15% more than the slowest picture in the test |
| `--pictures N` | how many pictures are compared with the PC before anything is built (6) |
| `--registers N` | how many variables stay out of the memory (8). More is faster, but the circuit gets larger |
| `--start FILE` | begin with a memory that was filled on the PC, see below |
| `--check-only` | only the test |
| `--gates DIR` | the folder with the gates (`game-of-life/gates`) |

The test only sees the first pictures. If your program gets slower or needs more memory later, test more pictures or choose the sizes yourself.

## A start that was prepared on the PC

Some programs first have to read files or build tables. That can happen on the PC, and the circuit starts from the memory as it was right after that.
`--start FILE` needs three files:

- `FILE`: the memory from address 0 on. The first part, at least about 8 KB, has to be free for the compiler.
- `FILE.names`: where every variable and function is, as `nm -S` writes it.
- `FILE.pictures`: the pictures that the circuit has to draw, for the test: `P place shade` for a dot (place = 128 * row + column) and `F` at the end of a picture.

Variables that never change after that become fixed numbers in the circuit. [`../doom`](../doom) shows how it is done.

## Large circuits

Above 12,000 gates the wiring gets its own way of working: the gates are placed close together, a first rough wiring shows where it is crowded, the
gates there are moved apart, and then the real wiring begins. This can take hours. What is finished stays in the work folder, so the same command goes on
after a break.

## How it was tested

- Before a pattern is written, the circuit is simulated, and everything it draws is compared with the same program on the PC.
- The arithmetic of `float`, `double` and 64-bit numbers: millions of random numbers against the PC's processor.
- Hundreds of random C programs through the whole compiler (`tests/fuzz.py`). This found three bugs, which are fixed.
- In Life itself, dot by dot: the five programs above, 120 pictures of the maze, 3 of the ball, and memories of 64 KB, 256 KB and 1 MB.

This is testing, not a proof.

## The files

| | |
|---|---|
| `clife.py` | the command |
| `lib/` | the C library: `malloc`, `float` and so on |
| `src/front.py`, `lower.py` | C to simple instructions, and what is in the memory at the start |
| `src/ir.py`, `functions.py`, `steps.py` | instructions to steps, and steps to logic and registers |
| `src/start.py` | a memory that was filled on the PC |
| `src/sim.py`, `gsim.cpp` | gates, and the test against the PC |
| `src/layout.py`, `place.py`, `spread.py`, `pnr.cpp` | places and wires for everything |
| `src/bigmem.py`, `loopmem.py`, `screen.py` | the memory and the screen |
| `src/celllib.py`, `lifetiles.py`, `tileplace.py` | the gates as cells |
| `src/mcwrite.cpp` | writes the `.mc` file |
