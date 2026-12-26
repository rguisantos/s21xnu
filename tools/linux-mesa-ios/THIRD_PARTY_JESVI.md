# Taken from Jesvi-iOS in patch_mesa_ios.py (Kit 124)

Source: https://github.com/jesvi-eulah/Jesvi-iOS, `tools/mesa/`, its MIT part (full text in `air/LICENSE.jesvi-ios`,
Copyright (c) 2025-2026 the HakiOS authors). Read through the copies in https://github.com/cooblg/scion-kernel (branch
`note9`, commit 3d4efd0). Mesa's own licence applies to the patched files.

| here (`patch_mesa_ios.py`) | original | changed |
|---|---|---|
| `pan_bo.c`: idle BOs kept 30 s within 64 MiB | `panfrost-retain.patch` | written for Mesa 26.2.4; no counters; the newest BO is never let go, whatever its size (the original could free the BO that `panfrost_bo_cache_put()` still had to name) |
| `pan_disk_cache.c`: the disk shader cache keyed by `LC_UUID` | `panfrost-disk-cache-darwin.patch` | written for Mesa 26.2.4; one directory, `$HOME/Library/Caches/s21-gl-cache`; boot-arg `s21glcache=0` |
