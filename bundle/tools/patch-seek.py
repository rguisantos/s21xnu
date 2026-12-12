#!/usr/bin/env python3
# patch-seek.py — s21xnu version.
# Adds open_file_at() to xar.rs and switches assets.rs to use it.
import os, sys
DEFAULT = os.path.expanduser("~/s21-build/work/sapd/OneiOS-sapd")
src = os.environ.get("SAPD_SRC") or (sys.argv[1] if len(sys.argv) > 1 else DEFAULT)

def patch(path, old, new, sentinel):
    s = open(path).read()
    if sentinel in s:
        print(f"  already patched: {path}"); return
    assert old in s, f"{path}: expected block not found"
    open(path, "w").write(s.replace(old, new, 1))
    print(f"  patched {path}")

p_xar = os.path.join(src, "tools/sapd/src/xar.rs")
old_x = (
    "    pub fn open_file(&mut self, file: &XarFile) -> io::Result<impl Read + '_> {\n"
    "        // XAR heap offsets are used as-is relative to the heap start.\n"
    "        let abs = self.heap_start + file.offset;\n"
    "        self.source.seek(SeekFrom::Start(abs))?;\n"
    "        Ok(self.source.by_ref().take(file.length))\n"
    "    }"
)
new_x = old_x + (
    "\n\n    pub fn open_file_at(&mut self, file: &XarFile, skip: u64) -> io::Result<impl Read + '_> {\n"
    "        let abs = self.heap_start + file.offset + skip;\n"
    "        self.source.seek(SeekFrom::Start(abs))?;\n"
    "        Ok(self.source.by_ref().take(file.length.saturating_sub(skip)))\n"
    "    }"
)
patch(p_xar, old_x, new_x, "pub fn open_file_at")

p_ass = os.path.join(src, "tools/sapd/src/assets.rs")
# Actual file has: first line at col 0, blank line, then 2 comment lines indented by 4 spaces
old_a = (
    'let mut raw = xar.open_file(&payload).context("open update payload")?;\n\n'
    '    // The filesystem stream starts mid-payload; the reference prepends the\n'
    '    // bzip2 magic that the stream at that offset lacks.\n'
    '    let mut seeker = PayloadSeek::new(&mut raw);\n'
    '    seeker.skip(PAYLOAD_BZ_OFFSET)?;'
)
# Replacement: use open_file_at, keep same indentation style (first line col 0)
new_a = (
    'let mut raw = xar.open_file_at(&payload, PAYLOAD_BZ_OFFSET).context("open update payload")?;\n\n'
    '    // The filesystem stream starts mid-payload; the reference prepends the\n'
    '    // bzip2 magic that the stream at that offset lacks.\n'
    '    let seeker = PayloadSeek::new(&mut raw);'
)
patch(p_ass, old_a, new_a, "open_file_at")