/* clife.h - what a program in the Game of Life can use besides ordinary C */
#ifndef CLIFE_H
#define CLIFE_H
typedef unsigned int size_t;
#ifndef NULL
#define NULL ((void*)0)
#endif
void pixel(unsigned x, unsigned y, unsigned shade);           /* one dot of the screen; shade 0 (black) to 3 (white) */
void frame(void);                                             /* the picture is finished: wait until the next one is due */
void screen2(unsigned x, unsigned lo, unsigned hi);           /* a whole column at once, as in ../compiler: shade = 2*hi + lo */
void tick(void);                                              /* does nothing */
void out(unsigned v);                                         /* a number for the test on the PC; no effect in Life */
void *malloc(size_t n); void *calloc(size_t n, size_t m); void *realloc(void *p, size_t n); void free(void *p);
void *memset(void *d, int c, size_t n); void *memcpy(void *d, const void *s, size_t n); void *memmove(void *d, const void *s, size_t n); int memcmp(const void *a, const void *b, size_t n);
size_t strlen(const char *s); int strcmp(const char *a, const char *b); int strncmp(const char *a, const char *b, size_t n); char *strcpy(char *d, const char *s); char *strcat(char *d, const char *s); char *strchr(const char *s, int c);
int fixmul(int a, int b);                                      /* numbers with 16 bits after the point: a * b, much faster than float */
int fixdiv(int a, int b);                                      /* the same: a / b */
int abs(int x); int rand(void); void srand(unsigned s);
float sqrtf(float x), floorf(float x), ceilf(float x), fabsf(float x), sinf(float x), cosf(float x); double sqrt(double x), floor(double x), ceil(double x), fabs(double x), sin(double x), cos(double x);
#endif
