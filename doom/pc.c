/* The part that runs on the PC, once. It starts Doom, loads level 1, puts everything that the circuit will need into the first 4 MB
   of the memory, and writes them to a file. Then it goes on playing, and writes down the pictures that the circuit has to draw.

       ./doom-pc start.bin moves.bin 8          (freedoom1.wad has to be in the same folder; 8: number of pictures.
                                                 One more number: play so many pictures first, to test later parts of the game)

   All variables of the program are in these 4 MB, because it is linked like that (build.sh). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <sys/mman.h>
#include "linuxdoom-1.10/doomdef.h"
#include "linuxdoom-1.10/doomstat.h"
#include "linuxdoom-1.10/d_net.h"
#include "linuxdoom-1.10/i_system.h"
#include "linuxdoom-1.10/v_video.h"
#include "linuxdoom-1.10/r_local.h"
#include "linuxdoom-1.10/p_local.h"
#include "linuxdoom-1.10/r_data.h"
#include "linuxdoom-1.10/r_sky.h"
#include "linuxdoom-1.10/w_wad.h"
#include "linuxdoom-1.10/z_zone.h"
#include "linuxdoom-1.10/info.h"
#include "linuxdoom-1.10/d_items.h"
#include "linuxdoom-1.10/sounds.h"
#include "linuxdoom-1.10/m_argv.h"
#include "game.h"
#define TOP 0x400000                                       /* 4 MB */
/* ---------------- the memory of the circuit ---------------- */
extern char _end[]; static char *next; extern void **lumpcache; extern int numlumps; extern lumpinfo_t *lumpinfo; static int playing;
int Kept(void *p) { return (unsigned)p < TOP; }
void *Keep(int n)
{
    if (!next) { next = (char*)(((unsigned)_end + 4095) & ~4095); if (mmap(next, TOP - (unsigned)next, 3, MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED, -1, 0) == MAP_FAILED) I_Error("no memory at %p", next); }
    char *p = next; next += (n + 3) & ~3; if ((unsigned)next > TOP) I_Error("4 MB are not enough"); return p;
}
/* Doom asks for memory: the level and all tables are kept. Pieces of the WAD file are not: only few of them are needed, see everything() */
void *Keep_Block(int size, int tag, void *user)
{
    if (playing) I_Error("the game asks for memory");
    if (tag == PU_LEVEL || tag == PU_LEVSPEC) return Keep(size);
    if (lumpcache && (void**)user >= lumpcache && (void**)user < lumpcache + numlumps) return 0;
    return Keep(size);
}
/* ---------------- everything that level 1 can show ---------------- */
typedef struct { boolean istexture; int picnum, basepic, numpics, speed; } anim_t; extern anim_t anims[], *lastanim; extern int switchlist[], numswitches, numtextures, numflats, firstspritelump, firstflat;
extern short **texturecolumnlump; extern byte **texturecomposite; extern int *texturewidthmask; void R_GenerateComposite(int);
static char T[2000], F[2000], L[20000], S[NUMSTATES];      /* textures, floors, pieces of the WAD file, states of things */
static int KINDS[] = {MT_BARREL,MT_BLOOD,MT_CLIP,MT_MISC0,MT_MISC10,MT_MISC11,MT_MISC13,MT_MISC17,MT_MISC18,MT_MISC2,MT_MISC20,MT_MISC22,MT_MISC23,MT_MISC26,MT_MISC3,MT_MISC31,MT_MISC4,MT_MISC40,MT_MISC47,MT_MISC48,MT_MISC57,MT_MISC62,MT_MISC63,MT_MISC64,MT_MISC66,MT_MISC67,MT_MISC68,MT_MISC69,MT_MISC71,MT_MISC75,MT_MISC76,MT_POSSESSED,MT_PUFF,MT_SERGEANT,MT_SHOTGUN,MT_SHOTGUY,MT_TROOP,MT_TROOPSHOT};
static void state(int s) { while (s > 0 && s < NUMSTATES && !S[s]) { S[s] = 1; s = states[s].nextstate; } }
static int moving(sector_t *s) { int i; if (s->tag) return 1; for (i = 0; i < s->linecount; i++) { line_t *l = s->lines[i]; if ((l->special == 1 || l->special == 26 || l->special == 117) && l->backsector == s) return 1; } return 0; }
static void everything(void)
{
    int i, k, x, t, n = 0; anim_t *a;
    for (i = 0; i < numlines; i++) for (k = 0; k < 2; k++) {
        line_t *l = &lines[i]; if (l->sidenum[k] < 0) continue;
        side_t *d = &sides[l->sidenum[k]]; sector_t *p = k ? l->backsector : l->frontsector, *q = k ? l->frontsector : l->backsector; T[d->midtexture] = 1; if (!q) continue;
        if ((q->ceilingheight < p->ceilingheight || moving(p) || moving(q)) && !(p->ceilingpic == skyflatnum && q->ceilingpic == skyflatnum)) T[d->toptexture] = 1;
        if (q->floorheight > p->floorheight || moving(p) || moving(q)) T[d->bottomtexture] = 1; }
    for (i = 0; i < numsectors; i++) { F[sectors[i].floorpic] = 1; F[sectors[i].ceilingpic] = 1; for (k = 0; k < sectors[i].linecount; k++) { x = sectors[i].lines[k]->special; if (x == 23 || x == 62 || x == 88) F[sectors[i].floorpic] = 1; } }
    F[skyflatnum] = 0;
    for (i = 0; i < numswitches*2; i++) if (T[switchlist[i]]) T[switchlist[i^1]] = 1;
    for (a = anims; a < lastanim; a++) { char *q = a->istexture ? T : F; x = 0; for (i = 0; i < a->numpics; i++) x |= q[a->basepic+i]; if (x) for (i = 0; i < a->numpics; i++) q[a->basepic+i] = 1; }
    T[0] = 0; T[skytexture] = 1;
    for (t = 0; t < numtextures; t++) if (T[t]) { int c = 0; for (x = 0; x <= texturewidthmask[t]; x++) { int l = texturecolumnlump[t][x]; if (l > 0) L[l] = 1; else c = 1; } if (c && !texturecomposite[t]) R_GenerateComposite(t); }
    for (i = 0; i < numflats; i++) if (F[i]) L[firstflat+i] = 1;
    for (i = 0; i < sizeof KINDS/4; i++) { mobjinfo_t *m = &mobjinfo[KINDS[i]]; state(m->spawnstate); state(m->seestate); state(m->painstate); state(m->meleestate); state(m->missilestate); state(m->deathstate); state(m->xdeathstate); }
    state(S_BLOOD1); state(S_BLOOD2); state(S_BLOOD3); state(S_PUFF1); state(S_PUFF3); state(S_GIBS); state(S_PLAY); state(S_PLAY_RUN1); state(S_PLAY_ATK1); state(S_PLAY_PAIN); state(S_PLAY_DIE1); state(S_PLAY_XDIE1);
    int W[] = {wp_fist, wp_pistol, wp_shotgun, wp_chainsaw}; for (i = 0; i < 4; i++) { weaponinfo_t *w = &weaponinfo[W[i]]; state(w->upstate); state(w->downstate); state(w->readystate); state(w->atkstate); state(w->flashstate); }
    for (i = 1; i < NUMSTATES; i++) if (!S[i]) states[i].action.acv = 0;                        /* so that the compiler sees which functions are never called */
    for (i = 1; i < NUMSTATES; i++) if (S[i]) { spriteframe_t *f = &sprites[states[i].sprite].spriteframes[states[i].frame & FF_FRAMEMASK]; for (k = 0; k < (f->rotate ? 8 : 1); k++) L[firstspritelump+f->lump[k]] = 1; }
    for (i = 0; i < numlumps; i++) if (L[i] && !Kept(lumpcache[i]) || L[i] && !lumpcache[i]) { void *p = Keep(W_LumpLength(i)); W_ReadLump(i, p); lumpcache[i] = p; n++; }
    for (i = 0; i < numlumps; i++) if (!Kept(lumpcache[i])) lumpcache[i] = 0;
    fprintf(stderr, "%d textures, floors and sprites; the memory is used up to %.2f of 4 MB\n", n, (unsigned)next / 1048576.);
}
/* ---------------- the pictures that the circuit has to draw ---------------- */
static FILE *film; void pixel(unsigned x, unsigned y, unsigned s) { fprintf(film, "P %u %u\n", y << 7 | x, s); } void frame(void) { fputs("F\n", film); }
void hook(void)
{
    FILE *f; char name[300]; int n = atoi(myargv[3]); if (gamestate != GS_LEVEL || leveltime) return;
    R_ExecuteSetViewSize(); game_step(); game_step(); everything(); memset(screens[0], 0, SCREENWIDTH*SCREENHEIGHT); if (sizeof(mobj_t) > 160) I_Error("cells are too small");
    playing = 1; film = fopen("/dev/null", "w"); { int k = atoi(myargv[4]); while (k--) picture(); } fclose(film);
    f = fopen(myargv[1], "wb"); { static char zero[0x10000]; fwrite(zero, 1, 0x10000, f); } fwrite((char*)0x10000, 1, ((unsigned)_end + 4095 & ~4095) - 0x10000, f); fwrite((char*)((unsigned)_end + 4095 & ~4095), 1, TOP - ((unsigned)_end + 4095 & ~4095), f); fclose(f);
    sprintf(name, "%s.pictures", myargv[1]); film = fopen(name, "w"); while (n--) picture(); fclose(film); exit(0);
}
/* ---------------- the parts of Doom that talk to the machine ---------------- */
char *sndserver_filename = ""; int mb_used = 24; static ticcmd_t cmd; extern boolean singletics;
void I_StartFrame(void) { hook(); } ticcmd_t *I_BaseTiccmd(void) { memset(&cmd, 0, sizeof cmd); return &cmd; }
void I_InitGraphics(void) {} void I_ShutdownGraphics(void) {} void I_StartTic(void) {} void I_UpdateNoBlit(void) {} void I_SetPalette(byte *p) {} void I_FinishUpdate(void) {} void I_WaitVBL(int c) {} void I_BeginRead(void) {} void I_EndRead(void) {}
void I_ReadScreen(byte *s) { memcpy(s, screens[0], SCREENWIDTH*SCREENHEIGHT); } void I_Tactile(int a, int b, int c) {}
int I_GetHeapSize(void) { return mb_used << 20; } byte *I_ZoneBase(int *s) { *s = mb_used << 20; return mmap(0, *s, 3, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0); } int I_GetTime(void) { static int t; return t++; } void I_Init(void) {} void I_Quit(void) { exit(0); }
byte *I_AllocLow(int n) { return Keep(n); }
void I_Error(char *e, ...) { va_list a; va_start(a, e); vfprintf(stderr, e, a); fprintf(stderr, "\n"); exit(1); }
void S_Init(int a, int b) {} void S_Start(void) {} void S_StartSound(void *a, int b) {} void S_StartSoundAtVolume(void *a, int b, int c) {} void S_StopSound(void *a) {} void S_StartMusic(int a) {} void S_ChangeMusic(int a, int b) {} void S_StopMusic(void) {} void S_PauseSound(void) {} void S_ResumeSound(void) {} void S_UpdateSounds(void *a) {} void S_SetMusicVolume(int a) {} void S_SetSfxVolume(int a) {}
int snd_SfxVolume, snd_MusicVolume, numChannels; void I_SetChannels(void) {} int I_GetSfxLumpNum(sfxinfo_t *s) { return 0; } void I_InitMusic(void) {} void I_SubmitSound(void) {} void I_UpdateSound(void) {}
void I_NetCmd(void) {} void I_InitNetwork(void) { doomcom = calloc(1, sizeof *doomcom); doomcom->ticdup = 1; doomcom->id = DOOMCOM_ID; doomcom->numplayers = doomcom->numnodes = 1; netgame = false; }
void D_DoomMain(void);
int main(int c, char **v)
{
    static char *a[9]; int i; FILE *f; if (c < 4 || !(f = fopen(v[2], "rb"))) { fprintf(stderr, "doom-pc start.bin moves.bin pictures\n"); return 1; }
    fread(moves, sizeof(ticcmd_t), MOVES, f); fclose(f); for (i = 0; i < 4; i++) a[i] = v[i]; a[4] = c > 4 ? v[4] : "0"; a[5] = "-warp"; a[6] = "1"; a[7] = "1"; myargc = 8; myargv = a; setenv("VW", "80", 1); setenv("VH", "50", 1); setenv("DOOMWADDIR", ".", 1); setenv("HOME", ".", 0); singletics = true; D_DoomMain(); return 0;
}
