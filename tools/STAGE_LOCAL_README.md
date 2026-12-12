# Stage Local (Termux + root)

Script para rodar o deploy **diretamente no device** via Termux com root (KernelSU/Magisk), sem ADB.

## Pré-requisitos no device

- Termux instalado (`pkg install termux-api curl python3`)
- Root via **KernelSU** ou **Magisk** com Termux autorizado
- `su` funcional (teste: `su -c "id"` → deve mostrar `uid=0`)
- Binários do kit em `./bundle/` (extrair `s21xnu-store-kit.zip`)

## Preparar assets (fora do git, no device)

```bash
# 1. hwid.hex (opcional - sem ele, login Apple ID falha)
mkdir -p ~/s21-build/assets
cp /path/to/hwid.hex ~/s21-build/assets/

# 2. 4 assets macOS (CoreFP, CoreFP.icxs, CommerceCore, CommerceKit)
mkdir -p ~/s21-build/work/sapd/out/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2
cp /path/to/{CommerceCore,CommerceKit,CoreFP,CoreFP.icxs} \
   ~/s21-build/work/sapd/out/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2/
```

## Executar

```bash
cd /data/data/com.termux/files/home  # ou onde extraiu o bundle

# Com hwid (login funciona)
S21_HWID_FILE=~/s21-build/assets/hwid.hex \
  ./tools/s21-store-stage-local.sh ./bundle

# SEM hwid (teste parcial - App Store abre, download funciona, login falha)
./tools/s21-store-stage-local.sh ./bundle
```

## O que o script faz

1. Cria diretórios `/var/local/sapd/...`
2. Copia `sapd-ios`, `sapd-wrap`, `libmescal.dylib`
3. Copia assets macOS + `hwid.hex` (se existir)
4. Substitui `accountsd` e `appstored` por wrappers (backup em `.real`)
5. Cria flag `no_kc_downgrade` (SweetKeyStore)
5. Registra `org.s21xnu.sapd.plist` no `launchd.plist`
6. Inicia `sapd-ios serve` em background
7. Testa `healthz`, `readyz`, `sign` via `curl` local

## Verificação pós-stage

```bash
# Daemon vivo
su -c 'ps -A | grep sapd-ios'

# Logs
su -c 'tail -50 /var/local/scratch/sapd.err.log'

# Health checks
curl -fsS http://127.0.0.1:8099/healthz
curl -fsS http://127.0.0.1:8099/readyz
printf 'test' | curl -fsS -X POST --data-binary @- http://127.0.0.1:8099/sign | wc -c
# Esperado: >= 400 bytes

# App Store
open com.apple.AppStore  # ou openapp-env com.apple.AppStore
```

## Rollback

```bash
# Restaurar wrappers originais
su -c 'mv /System/Library/Frameworks/Accounts.framework/accountsd.real /System/Library/Frameworks/Accounts.framework/accountsd'
su -c 'mv /System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored.real /System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored'

# Matar daemon
su -c 'pkill -f sapd-ios'

# Remover plist do launchd (editar /System/Library/xpc/launchd.plist manualmente)
```