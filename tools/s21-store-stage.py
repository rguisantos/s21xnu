#!/usr/bin/env python3
"""s21-store-stage.py — instala o módulo store/ no rootfs do s21xnu.

Uso: ./s21-store-stage.py <ROOTFS> <ARTIFACT_DIR>
Detecta automaticamente o formato de /System/Library/xpc/launchd.plist
(dict ou list) e insere o daemon corretamente.
"""
import os, sys, shutil, plistlib
PLIST_ID="org.s21xnu.sapd"; LAUNCHD="/System/Library/xpc/launchd.plist"
STAGE="/private/var/local/sapd"; SCRATCH="/private/var/local/scratch/sapd"
def log(m): print(f"[stage] {m}", flush=True)
def die(m): print(f"[stage] FATAL: {m}", file=sys.stderr); sys.exit(1)
def ensure(p,m=0o755): os.makedirs(p,exist_ok=True); os.chmod(p,m)
def install(src,dst,mode=0o755):
    tmp=dst+".st-new"; shutil.copy2(src,tmp); os.chmod(tmp,mode)
    os.replace(tmp,dst); log(f"installed {dst}")
def move_real(b):
    r=b+".real"
    if os.path.lexists(r): log(f"already backed: {r}"); return
    if not os.path.exists(b): die(f"not found: {b}")
    os.rename(b,r); log(f"moved {b} -> {r}")
def register(rootfs, entry):
    tgt=os.path.join(rootfs,LAUNCHD.lstrip("/"))
    data=plistlib.load(open(tgt,"rb")); pl=plistlib.load(open(entry,"rb"))
    lbl=pl.get("Label",PLIST_ID)
    kind="dict" if isinstance(data,dict) else ("list" if isinstance(data,list) else "?")
    log(f"launchd.plist format: {kind}")
    if kind=="dict":
        if lbl in data: log(f"{lbl} present"); return
        data[lbl]=pl
    elif kind=="list":
        if any(isinstance(e,dict) and e.get("Label")==lbl for e in data):
            log(f"{lbl} present"); return
        data.append(pl)
    else: die(f"unsupported type: {type(data).__name__}")
    plistlib.dump(data, open(tgt,"wb")); log(f"registered {lbl}")
def main():
    if len(sys.argv)!=3: die("usage: s21-store-stage.py <ROOTFS> <ARTIFACT_DIR>")
    rootfs,art=sys.argv[1],sys.argv[2]
    R=lambda p: os.path.join(rootfs,p.lstrip("/"))
    for d in (STAGE,SCRATCH,f"{STAGE}/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2"):
        ensure(R(d))
    install(f"{art}/sapd-ios",        R(f"{STAGE}/sapd-ios.real"))
    install(f"{art}/sapd-wrap",       R(f"{STAGE}/sapd-ios"))
    install(f"{art}/libmescal.dylib", R(f"{STAGE}/libmescal.dylib"))
    acc=R("/System/Library/Frameworks/Accounts.framework/accountsd")
    app=R("/System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored")
    move_real(acc); install(f"{art}/accountsd-wrap-mescal",acc)
    move_real(app); install(f"{art}/appstored-wrap-mescal",app)
    register(rootfs,f"{art}/boot/org.s21xnu.sapd.plist")
    hwid=os.environ.get("S21_HWID_FILE")
    if hwid and os.path.isfile(hwid): install(hwid,R(f"{STAGE}/hwid.hex"),0o644)
    else: log("WARN: S21_HWID_FILE não setado")
    log("done")
if __name__=="__main__": main()
