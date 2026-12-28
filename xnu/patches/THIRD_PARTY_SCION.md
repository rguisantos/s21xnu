# Code taken from the Scion Project (scion-kernel)

`0259-s21-mfc-scion-headers.sh` holds unchanged copies of six headers from
https://github.com/Scion-Project/scion-kernel, `drivers/media/mfc/`, commit
`00d42ed413d2683aa591f801abf581af106f48d6`. Each file says `SPDX-License-Identifier: MIT-0`. Used with
Romário's yes of 2026-12-28.

| file | what it is |
|------|------------|
| hakios.mfc_session.h | one decode session with the MFC firmware: open, header, buffers, frames, close |
| hakios.mfc_stream.h | reader of the H.264 and HEVC parameter sets, buffer sizes |
| hakios.mfc_check.h | checks on what the firmware reports |
| hakios.mfc_selftest.h | the self-test: access unit offsets and each frame's CRC-32 |
| hakios.exynos_mfc_test.h | the H.264 test stream (a final newline was added) |
| hakios.mfc_hevc_test.h | the HEVC test stream |

They were written for the Galaxy S9 (Exynos 9810). What drives them on the Exynos 2100 (`0260-s21-mfc.sh`) is ours.

`userland/s21mfc/` holds, from the same commit and under the same licence:

| file | from | changed |
|------|------|---------|
| hakios.mfc_nal.h | `drivers/media/mfc/` | no |
| mfc27_frames.h | `tools/ios27/video/` | no |
| s21_mfc_decoder.c | `tools/ios27/video/mfc27.c` | yes; its first lines say what |

MIT No Attribution

Copyright (c) 2025-2026 Scion Project contributors

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is furnished to do
so.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
