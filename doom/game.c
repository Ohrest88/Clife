/* What the circuit does, for ever: take the next key presses out of the memory, play the game, draw the picture.
   The same code runs on the PC (pc.c), to know which pictures are right. */
#include "linuxdoom-1.10/doomstat.h"
#include "linuxdoom-1.10/r_main.h"
#include "linuxdoom-1.10/p_local.h"
#include "linuxdoom-1.10/v_video.h"
#include "shades.h"
#include "game.h"
ticcmd_t moves[MOVES]; int movepos;                       /* the stored key presses: 35 of them are one second of the game */
#ifdef CLIFE
/* what belongs to other parts of Doom. The circuit has no sound, no network, no map and only one level */
extern void **lumpcache;
void *W_CacheLumpNum(int l, int t) { return lumpcache[l]; }
void NetUpdate(void) {} void I_Tactile(int a, int b, int c) {} void G_ExitLevel(void) {} void G_SecretExitLevel(void) {} void G_PlayerReborn(int p) {}
void AM_Stop(void) {} void Z_Free(void *p) {}
#endif
void game_step(void)
{
    int *a = (int*)&players[0].cmd, *b = (int*)&moves[movepos];
    a[0] = b[0]; a[1] = b[1]; if (movepos < MOVES-1) movepos++;
    P_Ticker();
}
static void show(void)
{
    byte *p = screens[0]; int x, y;
    for (y = 0; y < 50; y++, p += ROW-80) for (x = 0; x < 80; x++) pixel(x, y, shades[*p++]);
}
void picture(void) { int i; for (i = 0; i < 4; i++) game_step(); R_RenderPlayerView(&players[0]); show(); frame(); }
#ifdef CLIFE
int main(void) { for (;;) picture(); }
#endif
