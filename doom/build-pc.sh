set -e; mkdir -p work/o; F="-m32 -std=gnu89 -O1 -w -fno-common -fwrapv -fno-strict-aliasing -DNORMALUNIX -DLINUX"
for f in linuxdoom-1.10/*.c game.c cells.c pc.c; do case $f in linuxdoom-1.10/i_*|linuxdoom-1.10/s_sound.c) ;; *) clang $F $([ $f = pc.c ] && echo "-Wno-everything" ) -include stddef.h -c $f -o work/o/$(basename $f .c).o;; esac; done
# pc.o comes last, so that a change in pc.c moves nothing that the circuit knows
clang -m32 -static -o work/doom-pc $(ls work/o/*.o | grep -v /pc.o) work/o/pc.o -lm -Wl,--section-start=.data=0x10000
