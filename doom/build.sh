# build.sh : Doom level 1 -> doom-level1.mc. Needs freedoom1.wad (version 0.13.0) in the folder work, and what ../compiler-v2 needs
set -e; cd "$(dirname "$0")"; bash build-pc.sh; cd work
./doom-pc start.bin ../moves.bin ${PICTURES:-8} 2>&1 | tail -1; nm -S doom-pc > start.bin.names; cd ..
S="m_fixed m_bbox tables r_main r_bsp r_segs r_plane r_things r_draw r_data r_sky p_ceilng p_doors p_enemy p_floor p_inter p_lights p_map p_maputl p_mobj p_plats p_pspr p_sight p_spec p_switch p_telept p_tick p_user m_random d_items"
python3 ../compiler-v2/clife.py game.c cells.c calls.c $(for f in $S; do echo linuxdoom-1.10/$f.c; done) -DNORMALUNIX -DLINUX -DS_StartSound=NoSound -DS_StopSound=NoStop \
  --screen 80x50 --start work/start.bin --registers 30 --steps 524288 --pictures ${PICTURES:-8} --work work -o work/doom-level1.mc "$@"
