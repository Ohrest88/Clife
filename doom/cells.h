/* the pool for things and moving parts of the level, the same on the PC and in the circuit */
#define CELL 160
#define CELLS 448
typedef union cell{union cell*next;char b[CELL];}cell_t;
