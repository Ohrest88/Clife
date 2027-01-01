/* The functions that Doom calls through pointers in level 1, the most frequent ones first. The circuit then has no call that could go anywhere. */
#include "linuxdoom-1.10/doomdef.h"
void P_MobjThinker();
void T_StrobeFlash();
void T_LightFlash();
void T_VerticalDoor();
void T_PlatRaise();
void T_MoveFloor();
void A_Chase();
void A_Look();
void A_FaceTarget();
void A_Pain();
void A_Fall();
void A_Scream();
void A_XScream();
void A_Explode();
void A_PlayerScream();
void A_PosAttack();
void A_SPosAttack();
void A_SargAttack();
void A_TroopAttack();
void A_WeaponReady();
void A_Light0();
void A_ReFire();
void A_FirePistol();
void A_FireShotgun();
void A_Light1();
void A_Light2();
void A_Lower();
void A_Punch();
void A_Raise();
void A_Saw();
__attribute__((noinline)) void call_think(void *f, void *t) {
    if (f == (void*)P_MobjThinker) P_MobjThinker(t);
    else if (f == (void*)T_StrobeFlash) T_StrobeFlash(t);
    else if (f == (void*)T_LightFlash) T_LightFlash(t);
    else if (f == (void*)T_VerticalDoor) T_VerticalDoor(t);
    else if (f == (void*)T_PlatRaise) T_PlatRaise(t);
    else if (f == (void*)T_MoveFloor) T_MoveFloor(t);
}
__attribute__((noinline)) void call_act(void *f, void *m) {
    if (f == (void*)A_Chase) A_Chase(m);
    else if (f == (void*)A_Look) A_Look(m);
    else if (f == (void*)A_FaceTarget) A_FaceTarget(m);
    else if (f == (void*)A_Pain) A_Pain(m);
    else if (f == (void*)A_Fall) A_Fall(m);
    else if (f == (void*)A_Scream) A_Scream(m);
    else if (f == (void*)A_XScream) A_XScream(m);
    else if (f == (void*)A_Explode) A_Explode(m);
    else if (f == (void*)A_PlayerScream) A_PlayerScream(m);
    else if (f == (void*)A_PosAttack) A_PosAttack(m);
    else if (f == (void*)A_SPosAttack) A_SPosAttack(m);
    else if (f == (void*)A_SargAttack) A_SargAttack(m);
    else if (f == (void*)A_TroopAttack) A_TroopAttack(m);
}
__attribute__((noinline)) void call_psp(void *f, void *p, void *s) {
    if (f == (void*)A_WeaponReady) A_WeaponReady(p, s);
    else if (f == (void*)A_Light0) A_Light0(p, s);
    else if (f == (void*)A_ReFire) A_ReFire(p, s);
    else if (f == (void*)A_FirePistol) A_FirePistol(p, s);
    else if (f == (void*)A_FireShotgun) A_FireShotgun(p, s);
    else if (f == (void*)A_Light1) A_Light1(p, s);
    else if (f == (void*)A_Light2) A_Light2(p, s);
    else if (f == (void*)A_Lower) A_Lower(p, s);
    else if (f == (void*)A_Punch) A_Punch(p, s);
    else if (f == (void*)A_Raise) A_Raise(p, s);
    else if (f == (void*)A_Saw) A_Saw(p, s);
}
