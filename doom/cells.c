#include "cells.h"
cell_t cellpool[CELLS]; cell_t*cell_free,*cell_top; void I_Error(char*,...);
void*Cell_New(int size,int tag,void*user){cell_t*p=cell_free;if(p)cell_free=p->next;else p=cell_top++;return p;}
void Cell_Free(void*v){cell_t*p=v;p->next=cell_free;cell_free=p;}
void Cell_Reset(void){cell_free=0;cell_top=cellpool;}
void NoSound(void*a,int b){} void NoStop(void*a){}
