#!/data/data/com.termux/files/usr/bin/bash
# bash preparar.sh 1        etapa 1: só olhar (a mesma imagem que o app S21 Kits instala)
# bash preparar.sh 2|3|4    etapas seguintes; usam o calliope_sram.bin deste aparelho
# bash preparar.sh 4 topo   etapa 4 no alto-falante de cima
# bash preparar.sh volta    kit 126, para voltar
# Só copia a imagem para /cache/s21xnu; a BOOT só é gravada depois, por "s21-troca.sh teste".
set -eu
cd "$(dirname "$0")"
sha256sum -c SHA256SUMS
trap 'rm -f base.img kernel.sweet calliope_sram.bin pronto.img' EXIT
rm -f base.img kernel.sweet calliope_sram.bin pronto.img
case "${1:-}" in
  1) gzip -dc som1-boot.img.gz > pronto.img ;;
  volta) gzip -dc kit126-boot.img.gz > pronto.img ;;
  2|3|4)
    command -v python3 >/dev/null && command -v openssl >/dev/null || { echo "Falta: pkg install python openssl" >&2; exit 1; }
    args="s21snd=$1"
    case "${2:-}" in "") ;; topo) args="$args s21sndamp=2" ;; *) echo "uso: bash preparar.sh $1 [topo]" >&2; exit 1 ;; esac
    su -c 'cat /vendor/firmware/calliope_sram.bin' > calliope_sram.bin
    [ -s calliope_sram.bin ] || { echo "PAREI: não achei /vendor/firmware/calliope_sram.bin" >&2; exit 1; }
    gzip -dc som1-boot.img.gz > base.img
    gzip -dc kernel.sweet.gz > kernel.sweet
    python3 swap_kernel.py base.img kernel.sweet pronto.img --args "$args" --calliope calliope_sram.bin ;;
  *) echo "uso: bash preparar.sh 1|2|3|4|volta" >&2; exit 1 ;;
esac
quer="$(sha256sum pronto.img)"
su -c "sh /cache/s21xnu/s21-troca.sh prepara '$PWD/pronto.img'"
agora="$(su -c 'sha256sum /cache/s21xnu/xnu-boot.img')"
[ "${agora%% *}" = "${quer%% *}" ] || { echo "ERRO: a cópia em /cache não confere; não use 'teste'." >&2; exit 1; }
su -c 'sh /cache/s21xnu/s21-troca.sh estado'
echo "Pronto. Para gravar e reiniciar no iOS: su -c 'sh /cache/s21xnu/s21-troca.sh teste'"
