# dm/android unit tests that need no device: make -C dm/android/tests (clang or gcc; build output in build/, not committed)
B = build
CC ?= cc
.DEFAULT_GOAL := run
run: $(B)/t_movie_zc $(B)/t_movie_av1 $(B)/t_ubo_extent $(B)/t_cpu_storage $(B)/t_native_packets $(B)/t_cmd_artifacts
	$(B)/t_movie_zc
	$(B)/t_movie_av1
	$(B)/t_ubo_extent
	$(B)/t_cpu_storage
	$(B)/t_native_packets
	$(B)/t_cmd_artifacts
$(B)/t_movie_zc: t_movie_zc.c ../movie_zc.c ../movie_zc.h | $(B)
	$(CC) -O1 -g -Wall -Werror -fsanitize=address,undefined -o $@ t_movie_zc.c ../movie_zc.c -lpthread
$(B)/t_movie_av1: t_movie_av1.c ../movie_av1.c ../movie_av1.h ../../host/hle_movie_av1.h | $(B)
	$(CC) -O1 -g -Wall -Werror -fsanitize=address,undefined -I../../host -o $@ t_movie_av1.c ../movie_av1.c
$(B)/t_ubo_extent: t_ubo_extent.c ../gfx_vk_ubo_extent.c ../gfx_vk_ubo_extent.h | $(B)
	$(CC) -O1 -g -Wall -Werror -fsanitize=address,undefined -o $@ t_ubo_extent.c ../gfx_vk_ubo_extent.c
$(B)/t_cpu_storage: t_cpu_storage.c ../gfx_vk_cpu_storage.c ../gfx_vk_cpu_storage.h | $(B)
	$(CC) -O1 -g -Wall -Werror -fsanitize=address,undefined -DVCS_TEST -o $@ t_cpu_storage.c ../gfx_vk_cpu_storage.c -lpthread
$(B)/t_native_packets: t_native_packets.c ../gfx_vk_native.h | $(B)
	$(CC) -O1 -g -Wall -Werror -fsanitize=address,undefined -o $@ t_native_packets.c
$(B)/t_cmd_artifacts: t_cmd_artifacts.c ../../gfx/nvn/nvn_cmd_artifact.c ../../gfx/nvn/nvn_cmd_artifact.h ../../gfx/nvn/nvn_cmd_frontend.inc | $(B)
	$(CC) -std=gnu11 -O1 -g -Wall -Werror -Wno-unused-function -fsanitize=address,undefined -I../../gfx/nvn/include -o $@ t_cmd_artifacts.c ../../gfx/nvn/nvn_cmd_artifact.c -lpthread
$(B):
	mkdir -p $(B)
clean:
	rm -rf $(B)
.PHONY: run clean
