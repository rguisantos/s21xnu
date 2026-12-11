# Agente: implantar a App Store no s21xnu

## Objetivo
Portar a pilha de loja do ios-redfin (sapd + libmescal + wrappers) para o s21xnu
em Galaxy S21 Ultra (iOS 16.7.16, XNU xnu-8796) e validar E2E.

## Pré-requisitos do ambiente
- Repositório `rguisantos/s21xnu` clonado e buildável no GitHub Actions (`macos-14`).
- Repositório `rguisantos/S21-baremetal` com `tools/s21-root-fixes.py` funcional.
- Acesso root ao S21 via ADB ou SSH.
- iPhone real com iOS 16.7.16 (para extrair hwid) OU hwid válido de outro projeto.
- 4 assets macOS: CoreFP, CoreFP.icxs, CommerceCore, CommerceKit.
- Conta Apple ID de teste.

## Estrutura esperada
```
s21xnu/
├── .github/workflows/userland.yml    (novo — consta no kit)
├── store/                             (novo diretório)
│   ├── libmescal.m
│   ├── accountsd-wrap-mescal.c
│   ├── appstored-wrap-mescal.c
│   ├── sapd-wrap.c
│   ├── openapp-env.m
│   ├── openapp-env.ent
│   ├── sapd-ent.plist
│   └── unicorn-ios.patch
├── boot/
│   └── org.s21xnu.sapd.plist
├── tools/
│   ├── patch-hwid.py
│   ├── patch-seek.py
│   ├── s21-store-stage.sh
│   └── s21-store-stage.py
└── ...
```

## Fase 1 — Build (GitHub Actions)
1. Copie o conteúdo do kit para a raiz do `s21xnu`.
2. Commit + push para disparar `.github/workflows/userland.yml`.
3. Acompanhe em `Actions`. Objetivo: 3 jobs verdes (`build-store-mescal`, `build-sapd-ios`, `bundle-store`).
4. Baixe o artefato `s21xnu-store-kit` — contém `bundle/store/` e `bundle/boot/`.

**Critério de sucesso da Fase 1:**
- `sapd-ios` existe, tem ~5–15 MB, `codesign -d` mostra `dynamic-codesigning`.
- `libmescal.dylib` existe, ~200 KB.
- `sapd-wrap`, `accountsd-wrap-mescal`, `appstored-wrap-mescal` existem, ~10 KB cada.

**Pitfall:** se `patch-hwid.py` ou `patch-seek.py` falharem com "target block not found",
o SHA pinado do OneiOS não bate. Verifique `db6f53a2b25aa56e9be4c324885f64a3c51335ec`
no step "Verify patch targets" do workflow.

## Fase 2 — Deploy (no S21, com root)
1. Prepare os assets fora do git:
   ```bash
   mkdir -p ~/s21-build/work/sapd/out/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2
   cp CommerceCore CommerceKit CoreFP CoreFP.icxs ~/s21-build/.../apple-assets-v2/
   cp hwid.hex ~/s21-build/assets/
   ```
2. Rode o stage:
   ```bash
   TRANSPORT=adb S21_HWID_FILE=~/s21-build/assets/hwid.hex \
     ./tools/s21-store-stage.sh ./bundle/store
   ```
   Ou via SSH: `TRANSPORT=ssh S21_HOST=192.168.x.x ...`
3. Se preferir stage offline (rootfs montado), use:
   ```bash
   S21_HWID_FILE=~/s21-build/assets/hwid.hex \
     ./tools/s21-store-stage.py /mnt/s21rootfs ./bundle
   ```

**Critério de sucesso da Fase 2:**
- `healthz` responde OK.
- `sign` retorna ≥ 400 bytes (assinatura fake OK).
- `/var/local/sapd/` tem todos os arquivos, `.real` backups existem.

**Pitfall 1 — SweetAMFI não propaga `dynamic-codesigning`:**
Se `/var/local/scratch/sapd.err.log` tiver `protect Unicorn translation buffer: Operation not permitted`,
o `sapd` não consegue JIT. Ação: estender `bsd/kern/sweet_amfi.c` para propagar
entitlements do `cs_blob` ao `task` em `execve` de binários ad-hoc. Rebuild do kernel.

**Pitfall 2 — hwid ausente:** o `sign` retorna bytes mas o Apple ID falha no login.
Verifique `/var/local/sapd/sapd.out.log` por `using custom hardware_id`.

**Pitfall 3 — launchd.plist em formato inesperado:** o `s21-store-stage.py` detecta
dict vs list. Se falhar, cole o formato real e ajuste o `register_launchdaemon()`.

## Fase 3 — Validação E2E (S21)
Na ordem:
1. `ps -A | grep sapd-ios` → vivo, sem restart a cada 10s.
2. `tail -50 /var/local/scratch/sapd.err.log` → sem `Killed: 9`.
3. Abrir App Store → `bag.xml` carrega.
4. Login Apple ID → tokens GrandSlam salvos em `/var/local/sapd/sapd-home/`.
5. Baixar app grátis pequeno → log `rewrote STDRDL buyProduct -> volumeStoreDownloadProduct`.
6. Forçar app com `MinimumOSVersion > 16.7.16` → log `resolved compatible`.
7. Watcher + `rename()` atômico → app abre.

**Se o login falhar com `-25293`:**
- Verifique se `/var/local/scratch/sapd/no_kc_downgrade` existe (o stage cria).
- Se SweetKeyStore já cobre Keychain, o flag deve estar presente.
- Se o flag não existir, remova e teste — SweetKeyStore vs libmescal hooks.

## Fase 4 — Rollback
```bash
# Wrappers
mv /System/Library/Frameworks/Accounts.framework/accountsd.real \
   /System/Library/Frameworks/Accounts.framework/accountsd
mv /System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored.real \
   /System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored
# Daemon
pkill -f sapd-ios
# Plist (editar manualmente ou reverter backup)
```

## Restrições
- Nunca comite os 4 assets macOS nem `hwid.hex` (adicionar a `.gitignore`).
- Nunca sobrescrever `DYLD_INSERT_LIBRARIES` sem concatenar (patch 0197 depende).
- Sempre usar `rename()` atômico para binários (evita `cs_invalid_page`).

## Entregáveis
- [ ] Workflow verde, artefatos baixados.
- [ ] Stage rodado, `healthz`/`readyz`/`sign` OK.
- [ ] App Store abre, login funciona, download funciona.
- [ ] App baixado executa após re-assinatura.
